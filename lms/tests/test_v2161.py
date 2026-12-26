"""2.16.1: the new teacher designs everything hands-on: CO-PO (structured), weekly materials with a note, quizzes.

- CO-PO editor: COs with "assessed in", the programme's POs (the twelve standard ones to start), a CO x PO matrix (1-3); kept
  in step with the texts the LMS reads; shown in the course plan PDF; "checked by" from rubric criteria and quiz questions.
- The template: Programme outcomes and CO-PO matrix sheets; a Note for students column on Weeks; re-upload changes nothing.
- Weekly materials: a file (PDF), a link and a note per week; students see the note on the week's page.
- Quizzes in a brand-new course: written by hand (with CO tags), imported from the question bank, listed in the guided step.
"""
import io

import pytest
from openpyxl import load_workbook
from sqlalchemy import select

from conftest import make_user
from app import copo, settings
from app.demo import newcourse as NC
from app.models import Course, CourseResource, Quiz, Task

XLSX = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'


def _teacher(db, login):
    make_user(db, 'teach', role='faculty')
    t = login('teach')
    t.get('/teacher')
    return t


def _form(cos, pos, cells):
    f = {}
    for i, (code, text, where) in enumerate(cos):
        f.update({f'co_code_{i}': code, f'co_text_{i}': text, f'co_assessed_{i}': where})
    for j, (code, text) in enumerate(pos):
        f.update({f'po_code_{j}': code, f'po_text_{j}': text})
    for (i, j), v in cells.items():
        f[f'm_{i}_{j}'] = str(v)
    return f


def test_copo_editor_starts_with_standard_pos_and_saves_the_matrix(db, login):
    t = _teacher(db, login)
    page = t.get('/teacher/course/copo').text
    assert 'value="PO12"' in page and 'Life-long learning' in page
    r = t.post('/teacher/course/copo', _form([('CO1', 'Explain scope', 'A1'), ('CO2', 'Schedule work', '')], [('PO1', 'Knowledge'), ('PO11', 'PM')],
                                             {(0, 0): 3, (0, 1): 2, (1, 1): 1}))
    assert r.status_code == 303
    db.expire_all()
    c = db.get(Course, 1)
    st = copo.get(db, c)
    assert st['map'] == {'CO1': {'PO1': 3, 'PO11': 2}, 'CO2': {'PO11': 1}} and [p['code'] for p in st['pos']] == ['PO1', 'PO11']
    ins = settings.course_value(c, 'insights')
    assert 'CO1 Explain scope' in ins['outcomes'] and 'CO1 → PO1 (3), PO11 (2) · assessed in A1' in ins['co_po']
    assert '4 · Outcomes' in t.get('/teacher/course/guided?step=4').text and 'PO1 (3)' in t.get('/teacher/course/guided?step=4').text
    pdf = t.get('/teacher/course/plan.pdf')
    assert pdf.status_code == 200 and pdf.content[:4] == b'%PDF'


def test_copo_rejects_bad_codes(db, login):
    t = _teacher(db, login)
    t.post('/teacher/course/copo', _form([('X1', 'Bad', '')], [('PO1', 'K')], {}))
    assert not (db.get(Course, 1).settings or {}).get('copo')


def test_older_text_outcomes_are_read_into_the_structure(db):
    st = copo._from_text('CO1 Do a thing\nCO2 Do another', 'CO1 → PO1, PO6 · assessed in Gate 1\nCO2 → PO3 (3)')
    assert st['map'] == {'CO1': {'PO1': 2, 'PO6': 2}, 'CO2': {'PO3': 3}} and st['cos'][0]['assessed'] == 'Gate 1'


def test_checked_by_reads_rubric_criteria_and_quiz_questions(db, login):
    t = _teacher(db, login)
    t.post('/teacher/course/copo', _form([('CO1', 'Explain scope', '')], [('PO1', 'K')], {(0, 0): 3}))
    db.add(Task(course_id=1, title='Charter', rubric_data={'criteria': [{'id': 'c1', 'name': 'Scope', 'cos': ['CO1'],
                                                                        'levels': [{'points': 2, 'label': 'A', 'desc': ''}, {'points': 0, 'label': 'B', 'desc': ''}]}]}))
    db.commit()
    t.post('/teacher/author-import', files={'file': ('bank.xlsx', NC.question_bank_xlsx(), XLSX)})
    db.expire_all()
    chk = copo.checked_by(db, db.get(Course, 1), copo.get(db, db.get(Course, 1)))
    assert 'Charter (rubric)' in chk['CO1'] and any('(quiz)' in x for x in chk['CO1'])


def test_template_copo_sheets_and_week_notes_round_trip(db, login):
    t = _teacher(db, login)
    t.post('/teacher/course/import', files={'file': ('s.xlsx', NC.course_setup_xlsx(), XLSX)})
    page = t.get('/teacher/course/import').text
    assert 'Outcomes: 4 course outcomes, 12 programme outcomes, 12 links in the CO–PO matrix' in page
    t.post('/teacher/course/import/apply', {})
    db.expire_all()
    c = db.get(Course, 1)
    st = copo.get(db, c)
    assert st['map']['CO2'] == {'PO2': 3, 'PO5': 2, 'PO11': 3} and len(st['pos']) == 12
    assert c.settings['week_content']['3']['intro'].startswith('Week 3: work breakdown structure')
    wb = load_workbook(io.BytesIO(t.get('/teacher/course/template.xlsx').content))
    assert {'Programme outcomes', 'CO-PO matrix'} <= set(wb.sheetnames) and wb['Weeks']['K1'].value == 'Note for students'
    t.post('/teacher/course/import', files={'file': ('again.xlsx', t.get('/teacher/course/template.xlsx').content, XLSX)})
    page = t.get('/teacher/course/import').text
    for line in ('Outcomes:', 'Course outcomes replaced', 'CO–PO map replaced', 'Weeks:', 'Assignments:'):
        assert line not in page, line


def test_weekly_materials_file_link_and_note(db, login):
    t = _teacher(db, login)
    page = t.get('/teacher/materials?next=/teacher/course/guided%3Fstep%3D10').text
    assert 'A note for each week' in page and '← Guided course setup' in page
    r = t.post('/teacher/materials', data={'week': '1', 'title': 'Week 1 slides', 'source': 'file'},
               files={'upload': ('CSE-4105-week1-slides.pdf', NC.slides_pdf(), 'application/pdf')})
    assert r.status_code == 303
    t.post('/teacher/materials', {'week': '1', 'title': 'PMI', 'source': 'link', 'url': 'https://www.pmi.org/'})
    t.post('/teacher/materials/note', {'week': '1', 'note': 'Start with the slides, then the PMI page.'})
    db.expire_all()
    kinds = {r.kind for r in db.scalars(select(CourseResource).where(CourseResource.course_id == 1, CourseResource.week == 1))}
    assert kinds == {'file', 'link'}
    stu = make_user(db, 'stu')
    s = login('stu')
    import re as _re
    text = lambda url: _re.sub(r'\s+', ' ', _re.sub('<[^>]+>', ' ', s.get(url).text))
    assert 'Start with the slides, then the PMI page.' in text('/materials/week/1')          # the week's page: the note
    week = text('/student/week/1')
    assert 'Week 1 slides' in week and 'PMI' in week                                         # the student's week: file and link


def test_quizzes_in_a_brand_new_course(db, login):
    NC.build(db, with_teacher=True)
    db.commit()
    make_user(db, 'boss', role='admin')
    p = login('boss')
    p.get('/admin/demo')
    p.post('/demo/switch', {'uid': NC.teacher(db, NC.env(db)).id, 'next': '/teacher'})
    cid = NC.course(db, NC.env(db)).id
    assert '8 · Quizzes' in p.get('/teacher/course/guided?step=8').text
    r = p.post('/teacher/author/new', {'title': 'Week 2 check', 'week': '2', 'kind': 'graded', 'time_limit_minutes': '10', 'cos': 'CO1, CO2'})
    assert r.status_code == 303 and r.headers['location'].startswith('/teacher/author/')
    q = db.scalar(select(Quiz).where(Quiz.course_id == cid, Quiz.title == 'Week 2 check'))
    assert q and q.content['cos'] == ['CO1', 'CO2'] and q.locked
    r = p.post('/teacher/author-import', files={'file': ('CSE-4105-week1-question-bank.xlsx', NC.question_bank_xlsx(), XLSX)})
    assert r.status_code == 303
    bank = db.scalar(select(Quiz).where(Quiz.course_id == cid, Quiz.week == 1))
    assert bank and len(bank.content['questions']) == 5 and bank.content['questions'][0]['co'] == 'CO1'
    page = p.get('/teacher/course/guided?step=8').text
    assert 'Week 1 quiz: what is a project?' in page and 'Week 2 check' in page


def test_demo_centre_offers_the_quiz_bank_and_slides(db, login):
    NC.build(db)
    db.commit()
    make_user(db, 'boss', role='admin')
    p = login('boss')
    p.get('/admin/demo')
    assert p.get('/admin/demo/newcourse/week1-slides.pdf').content[:4] == b'%PDF'
    assert 'Questions' in load_workbook(io.BytesIO(p.get('/admin/demo/newcourse/question-bank.xlsx').content)).sheetnames
