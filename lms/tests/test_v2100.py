"""2.10: course code/title, a live structure table, the guided setup, the course plan PDF and the Excel template/import."""
import io
import re

from sqlalchemy import select

from conftest import make_user
from app import coursesetup
from app.models import Course, CourseMember, User


def _faculty(db, login, name='cteach'):
    make_user(db, name, role='faculty')
    u = db.scalar(select(User).where(User.username == name))
    c = db.scalar(select(Course).where(Course.code == 'CSE-AgenticSE'))
    if not db.scalar(select(CourseMember).where(CourseMember.user_id == u.id, CourseMember.course_id == c.id)):
        db.add(CourseMember(course_id=c.id, user_id=u.id, role='faculty'))
        db.commit()
    a = login(name)
    a.get(f'/c/{c.id}?to=teacher')
    return a, c


def test_code_and_title_and_partial_insights(db, login):
    a, c = _faculty(db, login)
    other = Course(code='OTHER-1', title='Other course', term_id=c.term_id, status='active', join_code='OTHERX', settings={})
    db.add(other)
    db.commit()
    page = a.get('/teacher/course').text
    assert 'id="identity"' in page and '/static/course_setup.js' in page and 'id="unit-table"' in page
    assert 'already uses' in a.post('/teacher/course/identity', {'code': 'other-1', 'title': 'X title'}, follow_redirects=True).text
    a.post('/teacher/course/identity', {'code': 'CSE-4101', 'title': 'Industry Practices (renamed)', 'department': 'CSE'})
    db.expire_all()
    c = db.get(Course, c.id)
    assert (c.code, c.title) == ('CSE-4101', 'Industry Practices (renamed)')
    a.post('/teacher/course/insights', {'description': 'D1', 'reading': 'R1'})
    a.post('/teacher/course/insights', {'outcomes': 'CO1 Do things'})
    db.expire_all()
    ins = db.get(Course, c.id).settings['insights']
    assert ins['description'] == 'D1' and ins['reading'] == 'R1' and ins['outcomes'] == 'CO1 Do things'      # nothing else wiped


def test_guided_steps_and_return(db, login):
    a, c = _faculty(db, login)
    for i in range(7):
        r = a.get(f'/teacher/course/guided?step={i}')
        assert r.status_code == 200 and 'class="stepper"' in r.text
    r = a.post('/teacher/course/structure?return=guided&step=2', {'unit': 'Module', 'n': '3', 'title_1': 'Intro', 'title_2': 'Middle',
                                                                    'title_3': 'End', 'streams': 'Theory, Lab'}, follow_redirects=False)
    assert r.headers['location'] == '/teacher/course/guided?step=3'
    db.expire_all()
    st = db.get(Course, c.id).settings['structure']
    assert st['unit'] == 'Module' and st['titles']['3'] == 'End' and st['streams'] == ['Theory', 'Lab']


def test_course_plan_pdf_teacher_and_published_for_students(db, login):
    coursesetup.apply(db, db.scalar(select(Course).where(Course.code == 'CSE-AgenticSE')).id, log=lambda m: None)
    db.commit()
    a, c = _faculty(db, login)
    r = a.get('/teacher/course/plan.pdf')
    assert r.status_code == 200 and r.headers['content-type'] == 'application/pdf' and r.content[:5] == b'%PDF-' and len(r.content) > 8000
    make_user(db, 'pstud', role='student')
    s = login('pstud')
    assert s.get('/student/course/plan.pdf').status_code == 404 and 'Course plan (PDF)' not in s.get('/student/course').text
    a.post('/teacher/course/plan/publish', {'publish': '1'})
    assert s.get('/student/course/plan.pdf').status_code == 200 and 'Course plan (PDF)' in s.get('/student/course').text


def test_excel_roundtrip_review_and_apply(db, login):
    from openpyxl import load_workbook
    coursesetup.apply(db, db.scalar(select(Course).where(Course.code == 'CSE-AgenticSE')).id, log=lambda m: None)
    db.commit()
    a, c = _faculty(db, login)
    x = a.get('/teacher/course/template.xlsx')
    assert x.status_code == 200 and x.content[:2] == b'PK'
    wb = load_workbook(io.BytesIO(x.content))
    assert wb.sheetnames == ['Read me', 'Course', 'Weeks', 'Outcomes', 'Programme outcomes', 'CO-PO matrix', 'Assessment', 'About', 'Assignments',
                             'Rubric', 'Peer review', 'Materials', 'Announcement'] and wb['Weeks'].max_row == 15
    buf = io.BytesIO(); wb.save(buf)
    a.post('/teacher/course/import', files={'file': ('same.xlsx', buf.getvalue())}, data={})
    assert 'Nothing: the file matches the current setup.' in a.get('/teacher/course/import').text   # an untouched template changes nothing
    a.post('/teacher/course/import/apply', {'cancel': '1'})
    wb['Weeks']['B4'] = 'Design thinking: users first'
    wb['Assessment']['C2'] = 10                                                                        # sum becomes 95: refused
    buf = io.BytesIO(); wb.save(buf)
    a.post('/teacher/course/import', files={'file': ('edit.xlsx', buf.getvalue())}, data={})
    page = a.get('/teacher/course/import').text
    assert 'not 100%' in page and 'Apply these changes' not in page
    wb['Assessment']['C2'] = 15
    buf = io.BytesIO(); wb.save(buf)
    a.post('/teacher/course/import', files={'file': ('edit.xlsx', buf.getvalue())}, data={})
    page = a.get('/teacher/course/import').text
    assert 'Weeks: 14 rows read; 1 with a changed title' in page and 'Apply these changes' in page
    a.post('/teacher/course/import/apply', {})
    db.expire_all()
    s = db.get(Course, c.id).settings
    assert s['structure']['titles']['3'] == 'Design thinking: users first' and 'import_pending' not in s
    assert s['week_content']['3']['title'] == 'Design thinking: users first' and s['week_content']['3']['outline'] is True


def test_course1_setup_fills_titles_and_streams(db):
    c = db.scalar(select(Course).where(Course.code == 'CSE-AgenticSE'))
    coursesetup.apply(db, c.id, log=lambda m: None)
    db.commit()
    db.refresh(c)
    st = c.settings['structure']
    assert st['titles']['5'] == 'Industry standards' and len(st['titles']) == 14 and st['streams'][0].startswith('Stream A')
    assert coursesetup.apply(db, c.id, log=lambda m: None) == []
