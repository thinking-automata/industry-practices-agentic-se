"""2.20.0: the AI course-setup assistant (syllabus -> review page), rubric drafts, thread summaries and EN<->BN drafts.
The gateway is stubbed: these tests check the LMS side (drafts only, review first, restricted data, the course AI switch)."""
import io
import zipfile

import pytest
from sqlalchemy import select

from conftest import make_user
from app import aisetup
from app.assist import gateway as G, schemas
from app.models import Announcement, AuditLog, Course, Post, Task, Thread, User

SYLLABUS = ('CSE-4105 Software Project Management. Week 1: Introduction to project management. Week 2: Scope and charter. '
            'Week 3: Work breakdown structure. Assessment: assignments 40%, mid-term 20%, final 40%. CO1 Define scope. CO2 Schedule a project. ') * 3
DRAFT = {'weeks': [{'week': 1, 'title': 'Introduction to project management'}, {'week': 2, 'title': 'Scope and charter'},
                   {'week': 3, 'title': 'Work breakdown structure', 'deliverable': 'A1'}],
         'outcomes': [{'code': 'CO1', 'text': 'Define scope', 'assessed': 'A1'}, {'code': 'CO2', 'text': 'Schedule a project'}],
         'copo': [{'co': 'CO1', 'po': 'PO11', 'level': 3}, {'co': 'CO2', 'po': 'PO2', 'level': 2}],
         'assessment': [{'key': 'assignments', 'label': 'Assignments', 'weight': 40}, {'key': 'midterm', 'label': 'Mid-term', 'weight': 20},
                        {'key': 'final', 'label': 'Final', 'weight': 40}],
         'assignments': [{'key': 'A1', 'title': 'A1 Charter', 'week': 2, 'points': 10, 'work': 'Individual', 'description': 'One page.'}],
         'rubrics': [{'assignment': 'A1', 'criterion': 'Scope', 'levels': [{'label': 'Good', 'points': 4, 'desc': 'Clear'}, {'label': 'Weak', 'points': 1, 'desc': 'Vague'}]}],
         'about': {'description': 'How software projects are run.'}}


@pytest.fixture
def stub(monkeypatch):
    calls = []

    def run(db, user, feature, course_id, role, context, **kw):
        calls.append((feature, kw.get('restricted'), kw.get('language'), context))
        data = {'setup': DRAFT, 'rubric_draft': {'criteria': [{'name': 'Clarity', 'cos': ['CO1'], 'levels': [{'label': 'Clear', 'points': 4, 'desc': 'x'},
                                                                                                         {'label': 'Unclear', 'points': 0, 'desc': 'y'}]}]},
                'thread_sum': {'headline': 'Two questions about deadlines', 'points': ['A student asked about A1', 'The teacher answered']},
                'translate': {'title': 'স্বাগতম', 'body': 'CSE-4105-এ স্বাগতম।'}}[feature]
        return {'ok': True, 'data': data, 'model': 'stub:free'}
    monkeypatch.setattr(G, 'run', run)
    return calls


def _teacher(db, login):
    make_user(db, 'teach', role='faculty')
    t = login('teach')
    t.get('/teacher')
    return t


def _docx(text):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        z.writestr('word/document.xml', '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
                   + ''.join(f'<w:p><w:r><w:t>{x}</w:t></w:r></w:p>' for x in text.split('. ')) + '</w:body></w:document>')
    return buf.getvalue()


def test_text_from_word_pdf_and_text_files():
    assert 'Work breakdown structure' in aisetup.extract_text('s.docx', _docx(SYLLABUS))
    from fpdf import FPDF
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font('Helvetica', size=10)
    pdf.multi_cell(0, 5, SYLLABUS)
    assert 'Work breakdown' in aisetup.extract_text('s.pdf', bytes(pdf.output()))
    with pytest.raises(aisetup.Unreadable):
        aisetup.extract_text('s.exe', b'MZ' * 200)
    with pytest.raises(aisetup.Unreadable):
        aisetup.extract_text('s.txt', b'too short')


def test_syllabus_becomes_a_draft_on_the_review_page_and_nothing_is_applied(db, login, stub):
    t = _teacher(db, login)
    assert 'Course setup from a syllabus' in t.get('/teacher/course/ai-setup').text
    before = db.query(Task).filter_by(course_id=1).count()
    r = t.post('/teacher/course/ai-setup', files={'file': ('syllabus.docx', _docx(SYLLABUS), 'application/octet-stream')})
    assert r.headers['location'].startswith('/teacher/course/ai-setup/')          # a background job (inline in tests)
    r = t.get(r.headers['location'])                                    # the job is done: it opens the review page
    assert 'Review:' in r.text
    page = t.get('/teacher/course/import').text
    assert 'AI draft from syllabus.docx' in page and 'Assignments: 1 new' in page and 'Outcomes: 2 course outcomes' in page
    assert db.query(Task).filter_by(course_id=1).count() == before              # nothing applied before the review
    assert stub[0][0] == 'setup' and 'Work breakdown' in stub[0][3]['syllabus']
    t.post('/teacher/course/import/apply', {})
    db.expire_all()
    assert db.query(Task).filter_by(course_id=1, title='A1 Charter').one().rubric_data['criteria'][0]['name'] == 'Scope'
    assert db.scalar(select(AuditLog).where(AuditLog.action == 'ai_course_setup_draft'))


def test_without_a_connected_ai_the_teacher_is_told(db, login):
    t = _teacher(db, login)
    r = t.post('/teacher/course/ai-setup', files={'file': ('syllabus.txt', SYLLABUS.encode(), 'text/plain')}, follow_redirects=True)
    assert 'No personal AI provider is connected' in r.text
    assert not (db.get(Course, 1).settings or {}).get('import_pending')


def test_rubric_draft_prefills_the_editor_and_saves_nothing(db, login, stub):
    t = _teacher(db, login)
    task = Task(course_id=1, title='Essay', max_points=10, description='Write about agile.')
    db.add(task)
    db.commit()
    page = t.post(f'/teacher/task/{task.id}/rubric/ai').text
    assert 'Draft written by AI' in page and 'value="Clarity"' in page
    db.refresh(task)
    assert task.rubric_data is None


def test_thread_summary_is_a_draft_and_student_posts_are_restricted(db, login, stub):
    stu = make_user(db, 'stu')
    th = Thread(course_id=1, author_id=stu.id, title='When is A1 due?')
    db.add(th)
    db.flush()
    db.add(Post(thread_id=th.id, author_id=stu.id, body='When is A1 due?'))
    db.commit()
    t = _teacher(db, login)
    assert 'Summarise this thread (AI draft)' in t.get(f'/discussions/{th.id}').text
    page = t.post(f'/discussions/{th.id}/ai-summary').text
    assert 'Two questions about deadlines' in page and 'Draft written by AI' in page
    feature, restricted, _, ctx = stub[-1]
    assert feature == 'thread_sum' and restricted is True and all(p['by'] in ('a student', 'the teacher') for p in ctx['posts'])
    assert 'Stu' not in str(ctx)                                    # no names go to the provider


def test_translate_an_announcement_into_a_postable_draft(db, login, stub):
    t = _teacher(db, login)
    a = Announcement(course_id=1, title='Welcome', body='Welcome to CSE-4105.')
    db.add(a)
    db.commit()
    page = t.post(f'/teacher/announcements/{a.id}/translate').text
    assert 'CSE-4105-এ স্বাগতম' in page and 'Post as a new announcement' in page
    assert stub[-1][2] == 'bn' and db.query(Announcement).count() == 1    # nothing posted


def test_validation_of_drafts():
    assert schemas.validate('setup', {'weeks': []}, {})[0] is None
    clean, _ = schemas.validate('rubric_draft', {'criteria': [{'name': 'A', 'levels': [{'label': 'x', 'points': 1}]},
                                                             {'name': 'B', 'cos': ['co2', 'bad'], 'levels': [{'points': 1}, {'points': 3}]}]}, {})
    assert [c['name'] for c in clean['criteria']] == ['B'] and clean['criteria'][0]['cos'] == ['CO2']
    assert clean['criteria'][0]['levels'][0]['points'] == 3
    assert schemas.validate('translate', {'body': '<script>x</script>'}, {})[0] is None


def test_p1_journey_and_sample_syllabus(db, login):
    from app.demo import guide as GD, newcourse as NC
    title, steps = GD.JOURNEYS['p1']
    assert len(steps) == 11 and [s[2].split(' · ')[0] for s in steps] == [f'P{i}' for i in range(1, 12)]
    assert 'Work breakdown structure' in aisetup.extract_text('s.docx', NC.syllabus_docx())
    from app import ctx
    from app.demo import service as D
    with ctx.using(1):
        D.build(db, 'w06')
        db.commit()
    make_user(db, 'boss', role='admin')
    p = login('boss')
    p.get('/admin/demo')
    p.post('/admin/demo/exam')
    assert p.get('/admin/demo/newcourse/syllabus.docx').status_code == 200
    r = p.post('/demo/guide/p1/2')                                       # now the presenter is the coordinator persona
    assert r.headers['location'].endswith('/items') and '/teacher/quiz/' in r.headers['location']
