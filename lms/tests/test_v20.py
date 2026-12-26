"""LMS 2.0: many courses and terms, one account per person, a role per course, bulk setup with a dry run, faculty course
setup, quiz authoring and import, the record across terms, and the move of a 1.x database to course 1."""
import io
import json
import os
import subprocess
import sys
from datetime import date, timedelta

import pytest
from openpyxl import Workbook, load_workbook
from sqlalchemy import create_engine, text

from app import bulk, courses, ctx, mailer
from app.models import (Announcement, Attempt, AuditLog, Course, CourseMember, Quiz, Submission, Task, Term, User)
from conftest import PASSWORD, make_user
from test_quizzes import full_answers, quiz


@pytest.fixture(autouse=True)
def outbox():
    mailer.OUTBOX.clear()
    yield mailer.OUTBOX


def add_course(db, code, term_name='2026-27', start=None, end=None, status='active', archived=False):
    t = courses.term_by_name(db, term_name)
    if not t:
        t = Term(name=term_name, start=start, end=end, position=len(db.query(Term).all()) + 1, archived=archived)
        db.add(t)
        db.flush()
    c = courses.new_course(db, code=code, title=f'{code} title', department='Dept', institution='Uni', term_id=t.id, status=status,
                           settings={}, branding={})
    db.commit()
    return c


def enrol(db, username, cid, role):
    u = db.query(User).filter_by(username=username).one()
    courses.enrol(db, u, cid, role)
    db.commit()
    return u


def course_objects(db, cid, owner_id, student_id):
    """A quiz, an attempt, a task, a submission and an announcement in course `cid`."""
    q = Quiz(course_id=cid, source='portal', key='week-01/graded-x', week=1, kind='graded', set_no=0, title='B quiz',
             content={'format': 2, 'kind': 'graded', 'week': 1, 'title': 'B quiz', 'questions': [
                 {'id': 'q1', 'type': 'true_false', 'question': 'Yes?', 'answer': True, 'explanation': 'x'}]},
             content_hash='h', source_path='(portal)', locked=False)
    t = Task(course_id=cid, title='B task', description='x', max_points=10)
    db.add_all([q, t])
    db.flush()
    a = Attempt(quiz_id=q.id, user_id=student_id, number=1, status='submitted', snapshot=q.content, score=1, max_score=1)
    s = Submission(task_id=t.id, user_id=student_id, text='hi')
    an = Announcement(course_id=cid, title='B news', body='x', target='all', created_by=owner_id)
    db.add_all([a, s, an])
    db.commit()
    return q, a, t, s, an


# ---------------- isolation ----------------

def test_course_isolation_403_by_any_url(content, login):
    b = add_course(content, 'B-101')
    make_user(content, 'teach_a', role='faculty')                     # faculty in course 1 only
    make_user(content, 'stu_a')                                       # student in course 1 only
    stu_b = make_user(content, 'stu_b')
    courses.unenrol(content, stu_b, 1, 'student')
    teach_b = make_user(content, 'teach_b', role='faculty')
    courses.unenrol(content, teach_b, 1, 'faculty')
    enrol(content, 'stu_b', b.id, 'student')
    enrol(content, 'teach_b', b.id, 'faculty')
    q, a, t, s, an = course_objects(content, b.id, teach_b.id, stu_b.id)
    ta = login('teach_a')
    for url in (f'/teacher/quiz/{q.id}', f'/teacher/attempt/{a.id}', f'/teacher/task/{t.id}', f'/teacher/submission/{s.id}',
                f'/teacher/quiz/{q.id}/results.csv', f'/teacher/author/{q.id}', f'/figure/{q.id}/q1', f'/c/{b.id}'):
        assert ta.get(url, follow_redirects=False).status_code == 403, url
    for url in (f'/teacher/quiz/{q.id}/unlock', f'/teacher/quiz/{q.id}/lock', f'/teacher/announcements/{an.id}/toggle',
                f'/teacher/author/{q.id}/meta'):
        assert ta.post(url).status_code == 403, url
    sa = login('stu_a')
    for url in (f'/student/quiz/{q.id}', f'/student/attempt/{a.id}', f'/student/task/{t.id}', f'/c/{b.id}'):
        assert sa.get(url, follow_redirects=False).status_code in (403, 404), url
    assert sa.post(f'/student/quiz/{q.id}/start').status_code in (403, 404)
    assert 'B news' not in sa.get('/student').text
    # the course-B teacher sees B, not course 1
    tb = login('teach_b')
    assert tb.get(f'/teacher/quiz/{q.id}').status_code == 200
    assert tb.get(f'/teacher/quiz/{quiz(content, "week-01/graded").id}', follow_redirects=False).status_code == 403


def test_one_account_three_courses_sees_exactly_those(db, login):
    b, c, d = add_course(db, 'B-1'), add_course(db, 'C-1'), add_course(db, 'D-1')
    u = make_user(db, 'multi')                                         # student in course 1
    enrol(db, 'multi', b.id, 'student')
    enrol(db, 'multi', c.id, 'faculty')
    m = login('multi')
    page = m.get('/courses').text
    for code in ('CSE-AgenticSE', 'B-1', 'C-1'):
        assert code in page
    assert 'D-1' not in page
    assert m.get('/', follow_redirects=False).headers['location'] == '/courses'       # more than one course: My courses home
    assert {x.course_id for x in courses.memberships(db, u)} == {1, b.id, c.id}
    assert d.id


def test_faculty_in_two_courses_403_on_third(db, login):
    b, c = add_course(db, 'B-2'), add_course(db, 'C-2')
    make_user(db, 'prof', role='faculty')
    enrol(db, 'prof', b.id, 'faculty')
    p = login('prof')
    assert p.get(f'/c/{b.id}', follow_redirects=False).headers['location'] == '/teacher'
    assert 'B-2' in p.get('/teacher').text
    assert p.get(f'/c/{c.id}').status_code == 403
    assert p.get('/admin/courses').status_code == 403


def test_student_in_a_and_faculty_in_b_get_the_right_permissions(content, login):
    b = add_course(content, 'B-3')
    u = make_user(content, 'dual')                                     # student in course 1
    enrol(content, 'dual', b.id, 'faculty')
    other = make_user(content, 'other')
    courses.unenrol(content, other, 1, 'student')
    enrol(content, 'other', b.id, 'student')
    q, a, t, s, an = course_objects(content, b.id, u.id, other.id)
    d = login('dual')
    d.get('/c/1?to=student')
    assert d.get('/student').status_code == 200
    assert d.get('/teacher', follow_redirects=False).status_code in (200, 303)
    d.get('/c/1?to=student')
    g = quiz(content, 'week-01/graded')
    assert d.get(f'/teacher/quiz/{g.id}', follow_redirects=False).status_code == 403      # not a teacher in course 1
    assert d.get(f'/teacher/quiz/{q.id}').status_code == 200                            # but a teacher in B
    assert d.post(f'/teacher/quiz/{q.id}/lock', follow_redirects=False).status_code == 303
    assert d.get(f'/student/attempt/{a.id}', follow_redirects=False).status_code in (403, 404)   # not a student in B


def test_per_course_enrolment_and_student_id(db, login):
    b = add_course(db, 'B-4')
    make_user(db, 'prof', role='faculty')
    enrol(db, 'prof', b.id, 'faculty')
    s = make_user(db, 'kid', student_id='S-ONE')                       # in course 1 with S-ONE
    p = login('prof')
    p.get(f'/c/{b.id}')
    r = p.post('/teacher/students/add', {'student_id': 'S-TWO', 'full_name': 'Kid', 'email': 'kid@example.edu', 'username': 'kid@example.edu'})
    assert r.status_code == 200 and 'notice (existing account)' in r.text      # 2.16.0: emailed
    db.expire_all()
    assert db.query(User).filter(User.email == 'kid@example.edu').count() == 1           # linked, never duplicated
    ms = {m.course_id: m for m in db.query(CourseMember).filter_by(user_id=s.id, role='student')}
    assert ms[1].student_id == 'S-ONE' and ms[b.id].student_id == 'S-TWO'
    with ctx.using(b.id):
        assert db.get(User, s.id).student_id == 'S-TWO'
    with ctx.using(1):
        db.expire_all()
        assert db.get(User, s.id).student_id == 'S-ONE'
    # the course-1 teacher list does not show course-B-only students
    new = p.post('/teacher/students/add', {'student_id': 'S-3', 'full_name': 'Only B', 'email': 'onlyb@gmail.com', 'username': 'onlyb@gmail.com'})
    assert new.status_code == 200
    make_user(db, 't1', role='faculty')
    assert 'Only B' not in login('t1').get('/teacher/students').text


def test_join_code(db, login):
    b = add_course(db, 'B-5')
    make_user(db, 'joiner')
    j = login('joiner')
    r = j.post('/courses/join', {'code': 'WRONG123'})
    assert 'not right' in j.get('/courses').text
    r = j.post('/courses/join', {'code': b.join_code.lower()})
    assert r.headers['location'] == f'/c/{b.id}?to=student'
    db.expire_all()
    assert 'student' in db.query(User).filter_by(username='joiner').one().course_roles(b.id)


# ---------------- bulk setup ----------------

def sheet(courses_rows, faculty_rows=(), student_rows=()):
    wb = Workbook()
    wb.remove(wb.active)
    for name, rows in (('Courses', courses_rows), ('Faculty', faculty_rows), ('Students', student_rows)):
        ws = wb.create_sheet(name)
        ws.append(bulk.SHEETS[name])
        for r in rows:
            ws.append(list(r))
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


GOOD = dict(
    courses_rows=[['CSE-101', 'Programming', 'CSE', 'MBSTU', 'Spring 2027', '2027-01-10', '2027-05-30', 14, 'active'],
                  ['CSE-202', 'Databases', 'CSE', 'MBSTU', 'Spring 2027', '', '', 12, 'active'],
                  ['EEE-301', 'Circuits', 'EEE', 'MBSTU', 'Spring 2027', '', '', '', 'draft']],
    faculty_rows=[['CSE-101', '', 'alice@mbstu.ac.bd', 'Alice', 'faculty'], ['CSE-202', '', 'alice@mbstu.ac.bd', 'Alice', 'faculty'],
                  ['EEE-301', 'Spring 2027', 'bob@gmail.com', 'Bob', 'ta']],
    student_rows=[['CSE-101', '', 'S1', 'Sam', 'sam@gmail.com', 'Team A']])


def upload(c, raw, name='setup.xlsx'):
    return c.post('/admin/bulk/dry-run', files=[('files', (name, raw, 'application/octet-stream'))])


def token_of(html):
    import re
    return re.search(r'name="token" value="([^"]+)"', html).group(1)


def test_bulk_dry_run_writes_nothing_then_apply_then_idempotent(db, login):
    make_user(db, 'boss', role='admin')
    b = login('boss')
    assert b.get('/admin/bulk/template.xlsx').content[:2] == b'PK'
    wb = load_workbook(io.BytesIO(b.get('/admin/bulk/template.xlsx').content))
    assert wb.sheetnames == ['README', 'Courses', 'Faculty', 'Students'] and wb['Courses'].max_row == 2       # header + example row
    n_users = db.query(User).count()
    r = upload(b, sheet(**GOOD))
    assert r.status_code == 200 and 'nothing has been written' in r.text
    db.expire_all()
    assert db.query(Course).count() == 1 and db.query(User).count() == n_users and not courses.term_by_name(db, 'Spring 2027')
    assert r.text.count('>create<') == 1 + 3 + 2 + 1      # a term, 3 courses, 2 new staff accounts, 1 new student
    assert r.text.count('>link<') == 1                     # Alice's second course: the account made on her first row
    done = b.post('/admin/bulk/apply', {'token': token_of(r.text)})
    assert done.status_code == 200 and 'Applied' in done.text
    db.expire_all()
    t = courses.term_by_name(db, 'Spring 2027')
    assert t and t.start == date(2027, 1, 10)
    cs = {c.code: c for c in db.query(Course).filter_by(term_id=t.id)}
    assert set(cs) == {'CSE-101', 'CSE-202', 'EEE-301'} and cs['EEE-301'].status == 'draft' and cs['CSE-202'].settings['calendar']['weeks'] == 12
    alice = db.query(User).filter_by(email='alice@mbstu.ac.bd').one()
    assert alice.course_roles(cs['CSE-101'].id) == {'faculty'} and alice.course_roles(cs['CSE-202'].id) == {'faculty'}
    assert db.query(User).filter_by(email='bob@gmail.com').one().course_roles(cs['EEE-301'].id) == {'ta'}
    sam = db.query(CourseMember).filter_by(course_id=cs['CSE-101'].id, role='student').one()
    assert sam.student_id == 'S1' and sam.team == 'Team A'
    assert db.query(AuditLog).filter_by(action='bulk_apply').count() == 1
    assert 'CSE-101' in b.get(f'/admin/bulk/{token_of(r.text)}/report.csv').text
    # the same file again: nothing to change
    again = upload(b, sheet(**GOOD))
    assert '>create<' not in again.text and '>update<' not in again.text and 'Nothing to change' in again.text
    n_users, n_members = db.query(User).count(), db.query(CourseMember).count()
    db.expire_all()
    assert db.query(Course).count() == 4 and db.query(User).count() == n_users and db.query(CourseMember).count() == n_members


def test_bulk_bad_rows_get_per_row_errors(db, login):
    make_user(db, 'boss', role='admin')
    b = login('boss')
    bad = sheet([['', 'No code', 'X', 'Y', 'T1', '', '', '', ''],
                 ['OK-1', 'Fine', 'X', 'Y', 'T1', '2027-13-01', '', '', ''],
                 ['OK-2', 'Fine', 'X', 'Y', 'T1', '', '', 99, 'maybe'],
                 ['OK-3', 'Fine', 'X', 'Y', 'T1', '', '', '', '']],
                [['NOPE', '', 'x@gmail.com', 'X', 'faculty'], ['OK-3', '', 'not-an-email', 'Y', 'faculty'], ['OK-3', '', 'z@gmail.com', 'Z', 'dean']],
                [['OK-3', '', 'S1', 'A', 'a@gmail.com', ''], ['OK-3', '', 'S1', 'B', 'b@gmail.com', '']])
    r = upload(b, bad)
    for msg in ('code, title and term are required', 'is not a date', 'weeks must be', 'no course NOPE', 'email is missing or not valid',
                'role must be faculty or ta'):
        assert msg in r.text, msg
    b.post('/admin/bulk/apply', {'token': token_of(r.text)})
    db.expire_all()
    assert [c.code for c in db.query(Course).filter(Course.code.like('OK-%'))] == ['OK-3']
    assert db.query(User).filter(User.email == 'x@gmail.com').count() == 0
    assert upload(b, b'not a workbook').text.count('not a readable') == 1


def test_bulk_existing_email_links_instead_of_duplicating(db, login):
    make_user(db, 'boss', role='admin')
    existing = make_user(db, 'kim')                       # kim@example.edu, student in course 1
    b = login('boss')
    r = upload(b, sheet([['NEW-1', 'New', 'X', 'Y', '2026-27', '', '', '', 'active']], [['NEW-1', '', 'KIM@example.edu', 'Kim', 'faculty']],
                        [['NEW-1', '', 'S9', 'Kim', 'kim@example.edu', '']]))
    assert r.text.count('>link<') == 2
    b.post('/admin/bulk/apply', {'token': token_of(r.text)})
    db.expire_all()
    assert db.query(User).filter(User.email.ilike('kim@example.edu')).count() == 1
    new = db.query(Course).filter_by(code='NEW-1').one()
    assert db.get(User, existing.id).course_roles(new.id) == {'faculty', 'student'}
    assert db.get(User, existing.id).course_roles(1) == {'student'}


def test_csv_per_sheet_is_accepted(db, login):
    make_user(db, 'boss', role='admin')
    b = login('boss')
    r = b.post('/admin/bulk/dry-run', files=[('files', ('courses.csv', b'code,title,term\nCSV-1,From CSV,2026-27\n', 'text/csv')),
                                             ('files', ('faculty.csv', b'course code,email,name\nCSV-1,f@gmail.com,F\n', 'text/csv'))])
    assert r.text.count('>create<') == 2


# ---------------- terms, past courses, the record ----------------

def released_and_unreleased(db, cid, sid):
    qs = []
    for i, released in ((1, True), (2, False)):
        q = Quiz(course_id=cid, source='portal', key=f'week-0{i}/graded-r', week=i, kind='graded', set_no=0, title=f'Quiz {i} {"R" if released else "U"}',
                 content={'format': 2, 'kind': 'graded', 'week': i, 'title': 't', 'questions': [{'id': 'q1', 'type': 'true_false', 'question': 'x',
                                                                                                 'answer': True, 'explanation': 'e'}]},
                 content_hash='h', source_path='(portal)', results_released=released)
        db.add(q)
        db.flush()
        db.add(Attempt(quiz_id=q.id, user_id=sid, number=1, status='submitted', snapshot=q.content, score=1 if released else 0.37,
                       max_score=1))
        qs.append(q)
    db.commit()
    return qs


def test_students_in_two_terms_see_both_grouped_past_read_only(db, login):
    today = date.today()
    old = add_course(db, 'OLD-1', 'Fall 2025', today - timedelta(days=300), today - timedelta(days=150))
    up = add_course(db, 'UP-1', 'Fall 2027', today + timedelta(days=200), today + timedelta(days=300))
    s = make_user(db, 'alum')
    enrol(db, 'alum', old.id, 'student')
    enrol(db, 'alum', up.id, 'student')
    released_and_unreleased(db, old.id, s.id)
    a = login('alum')
    page = a.get('/courses').text.split('<main')[1]
    assert page.index('Current') < page.index('Past') < page.index('Upcoming')
    assert page.index('CSE-AgenticSE') < page.index('OLD-1') < page.index('UP-1') and 'read-only' in page
    a.get(f'/c/{old.id}?to=student')
    assert a.get('/student').status_code == 200
    assert 'read-only (past term)' in a.get('/student').text
    t = Task(course_id=old.id, title='Old task', description='x', max_points=10)
    db.add(t)
    db.commit()
    assert a.get(f'/student/task/{t.id}').status_code == 200
    r = a.post(f'/student/task/{t.id}', {'text': 'late'})
    assert r.status_code == 403 and 'read-only' in r.text                  # past term: nothing changes
    assert db.query(Submission).count() == 0


def test_unreleased_results_stay_hidden_in_past_terms_and_record(db, login):
    today = date.today()
    old = add_course(db, 'OLD-2', 'Fall 2024', today - timedelta(days=500), today - timedelta(days=400))
    s = make_user(db, 'grad')
    enrol(db, 'grad', old.id, 'student')
    released_and_unreleased(db, old.id, s.id)
    g = login('grad')
    rec = g.get('/record').text
    assert 'Quiz 1 R' in rec and '100%' in rec and 'Quiz 2 U' in rec and 'awaiting release' in rec and '37%' not in rec
    g.get(f'/c/{old.id}?to=student')
    for url in ('/student', '/student/progress', '/student/week/2'):
        assert '37%' not in g.get(url).text, url
    pdf = g.get('/record.pdf')
    assert pdf.status_code == 200 and pdf.content[:4] == b'%PDF'


def test_record_pdf_has_only_released_results(db, login):
    today = date.today()
    old = add_course(db, 'OLD-3', 'Fall 2023', today - timedelta(days=900), today - timedelta(days=800))
    s = make_user(db, 'grad3')
    enrol(db, 'grad3', old.id, 'student')
    released_and_unreleased(db, old.id, s.id)
    g = login('grad3')
    from app.routes.courses import _student_courses
    with ctx.using(None):
        groups = _student_courses(db, db.get(User, s.id))
    rows = [r for _, terms in groups for _, rs in terms for r in rs if r['course'].id == old.id][0]
    assert [q['result'] for q in rows['quizzes']] == ['100%', 'awaiting release']
    raw = g.get('/record.pdf').content
    assert raw[:4] == b'%PDF' and b'Unofficial record' in raw          # the document title says it; every page header too


def test_archived_term_makes_courses_read_only(db, login):
    b = add_course(db, 'ARC-1', 'Old term')
    make_user(db, 'boss', role='admin')
    make_user(db, 'prof', role='faculty')
    enrol(db, 'prof', b.id, 'faculty')
    a = login('boss')
    t = courses.term_by_name(db, 'Old term')
    a.post(f'/admin/terms/{t.id}/archive', {'archived': '1'})
    db.expire_all()
    assert db.get(Course, b.id).read_only()
    p = login('prof')
    p.get(f'/c/{b.id}')
    assert p.get('/teacher').status_code == 200
    assert p.post('/teacher/announcements', {'title': 'x', 'body': 'y', 'target': 'all'}).status_code == 403
    assert db.query(Course).count() == 2                                    # nothing deleted


# ---------------- faculty setup, authoring, import ----------------

def test_faculty_sets_up_own_course(db, login):
    b = add_course(db, 'SET-1')
    make_user(db, 'prof', role='faculty')
    enrol(db, 'prof', b.id, 'faculty')
    p = login('prof')
    p.get(f'/c/{b.id}')
    form = {'unit': 'Module', 'n': '6', 'start': '2027-01-01', 'end': '2027-04-01', 'title_1': 'Intro', 'visible_1': '1',
            'visible_2': '1', 'streams': 'Theory, Lab', 'sections': 'A, B', 'teams': 'Red, Blue'}
    p.post('/teacher/course/structure', form)
    p.post('/teacher/course/insights', {'description': 'A course about X', 'outcomes': 'CO1: do X', 'co_po': 'CO1-PO2'})
    p.post('/teacher/course/defaults', {'graded_attempts': '2', 'late_penalty': '20', 'ai_help': 'off'})
    p.post('/teacher/course/digest', {'time': '07:00', 'recipients': 'prof@example.edu', 'enabled': '1'})
    db.expire_all()
    s = db.get(Course, b.id).settings
    assert s['structure']['unit'] == 'Module' and s['structure']['titles'] == {'1': 'Intro'} and s['calendar']['weeks'] == 6
    assert s['insights']['description'] == 'A course about X' and s['defaults']['graded_attempts'] == 2
    assert s['course_ai']['enabled'] is False and s['digest']['recipients'] == ['prof@example.edu']
    db.expire_all()
    assert db.get(Course, 1).settings['digest']['recipients'] == ['shamim@orangebd.com']     # course 1 unchanged
    assert 'Module 1: Intro' in p.get('/teacher/quizzes').text or 'Module' in p.get('/teacher/course').text
    stu = make_user(db, 'learner')
    enrol(db, 'learner', b.id, 'student')
    page = login('learner')
    page.get(f'/c/{b.id}?to=student')
    assert 'A course about X' in page.get('/student/course').text
    from app import policy
    with ctx.using(b.id):
        policy.clear()
        assert not policy.ai_on('assess') and policy.n_units() == 6 and policy.course_default('graded_attempts') == 2
    assert stu.id


ALL_TYPES = [
    {'type': 'single', 'question': 'Pick B', 'options': 'A\n*B\nC', 'explanation': 'B'},
    {'type': 'multiple', 'question': 'Pick A and C', 'options': '*A\nB\n*C', 'explanation': 'AC', 'partial_credit': '1'},
    {'type': 'true_false', 'question': 'True?', 'answer': 'true', 'explanation': 'yes'},
    {'type': 'matching', 'question': 'Match', 'options': 'a => 1\nb => 2\n=> 3', 'explanation': 'm'},
    {'type': 'ordering', 'question': 'Order', 'options': 'one\ntwo\nthree', 'explanation': 'o'},
    {'type': 'short_answer', 'question': 'Say hi', 'accepted': 'hi\nhello', 'explanation': 's'},
    {'type': 'fill_blank', 'question': 'A ___ and a ___', 'accepted': 'cat | dog\nmouse', 'explanation': 'f'},
    {'type': 'open', 'question': 'Explain', 'rubric': 'Names a reason'},
]


def test_quiz_authoring_all_types_and_figure(db, login):
    make_user(db, 'prof', role='faculty')
    p = login('prof')
    r = p.post('/teacher/author/new', {'title': 'Portal quiz', 'week': '2', 'kind': 'graded'})
    qid = int(r.headers['location'].rsplit('/', 1)[1])
    assert 'Not unlocked' in p.post(f'/teacher/quiz/{qid}/unlock', follow_redirects=True).text      # empty: refused
    png = b'\x89PNG\r\n\x1a\n' + b'0' * 64
    for i, f in enumerate(ALL_TYPES):
        files = [('figure', ('chart.png', png, 'image/png'))] if i == 0 else None
        data = dict(f, figure_alt='A chart') if i == 0 else f
        r = p.post(f'/teacher/author/{qid}/question', data, files=files)
        assert 'not saved' not in p.get(r.headers['location'].split('#')[0]).text.lower(), f['type']
    bad = p.post(f'/teacher/author/{qid}/question', {'type': 'single', 'question': 'No right', 'options': 'A\nB'}, follow_redirects=True)
    assert 'mark exactly one option' in bad.text
    db.expire_all()
    q = db.get(Quiz, qid)
    assert [x['type'] for x in q.content['questions']] == [f['type'] for f in ALL_TYPES]
    assert q.content['questions'][0]['figure']['alt'] == 'A chart' and q.source == 'portal' and q.locked
    assert p.get(f'/figure/{qid}/q01').content == png
    p.post(f'/teacher/quiz/{qid}/unlock')
    db.expire_all()
    assert not db.get(Quiz, qid).locked
    # a student answers it, marked by the same engine
    make_user(db, 'stu')
    s = login('stu')
    r = s.post(f'/student/quiz/{qid}/start')
    assert r.status_code == 303, r.text[-1500:]
    aid = int(r.headers['location'].rsplit('/', 1)[1])
    s.post(f'/student/attempt/{aid}/submit', full_answers(db.get(Quiz, qid)))
    db.expire_all()
    a = db.get(Attempt, aid)
    assert a.status == 'submitted' and a.auto_points == a.max_score - 1      # every auto type right; open waits for the teacher


def test_repo_quiz_is_read_only_but_can_be_copied(content, login):
    make_user(content, 'prof', role='faculty')
    p = login('prof')
    g = quiz(content, 'week-01/graded')
    assert p.get(f'/teacher/author/{g.id}').status_code == 400
    r = p.post(f'/teacher/quiz/{g.id}/copy')
    new = int(r.headers['location'].rsplit('/', 1)[1])
    content.expire_all()
    c = content.get(Quiz, new)
    assert c.source == 'portal' and c.locked and c.content['questions'] == g.content['questions']


def test_import_json_v2_and_question_bank(db, login):
    make_user(db, 'prof', role='faculty')
    p = login('prof')
    path = os.path.join(os.path.dirname(__file__), 'fixtures', 'content', 'weeks', 'week-01', 'practice', 'set-1.json')
    data = json.load(open(path))
    png = b'\x89PNG\r\n\x1a\n' + b'1' * 40
    for x in data['questions']:
        x.pop('figure', None)
    data['questions'][0]['figure'] = {'src': 'figures/plot.png', 'alt': 'A plot'}
    r = p.post('/teacher/author-import', files=[('file', ('set-1.json', json.dumps(data).encode(), 'application/json'))])
    assert r.status_code == 400 and 'figures missing' in r.text
    r = p.post('/teacher/author-import', files=[('file', ('set-1.json', json.dumps(data).encode(), 'application/json')),
                                                ('figures', ('plot.png', png, 'image/png'))])
    assert r.status_code == 303, r.text[:400]
    db.expire_all()
    imp = db.query(Quiz).filter_by(source='import').one()
    assert len(imp.content['questions']) == len(data['questions']) and imp.locked
    assert p.get(f'/figure/{imp.id}/{data["questions"][0]["id"]}').content == png
    bad = dict(data, questions=[{'id': 'x', 'type': 'single', 'question': 'q', 'options': ['a'], 'answer': 3}])
    r = p.post('/teacher/author-import', files=[('file', ('bad.json', json.dumps(bad).encode(), 'application/json'))])
    assert r.status_code == 400 and 'options' in r.text
    tpl = p.get('/teacher/author-import/question-bank.xlsx').content
    r = p.post('/teacher/author-import', files=[('file', ('bank.xlsx', tpl, 'application/octet-stream'))])
    assert r.status_code == 303, r.text[:600]
    db.expire_all()
    bank = [q for q in db.query(Quiz).filter_by(source='import') if q.id != imp.id][0]
    assert {quiz_t['type'] for quiz_t in bank.content['questions']} == {'single', 'multiple', 'true_false', 'matching', 'ordering',
                                                                     'short_answer', 'fill_blank', 'open'}
    assert bank.week == 3 and bank.kind == 'practice'


# ---------------- admin courses, clone, marker model, branding ----------------

def test_admin_course_pages_clone_and_reassign(db, login):
    make_user(db, 'boss', role='admin')
    b = login('boss')
    b.post('/admin/terms', {'name': 'Spring 2028', 'start': '2028-01-01', 'end': '2028-05-01'})
    t = courses.term_by_name(db, 'Spring 2028')
    r = b.post('/admin/courses', {'code': 'ADM-1', 'title': 'Admin made', 'term_id': str(t.id), 'status': 'active'})
    cid = int(r.headers['location'].rsplit('/', 1)[1])
    b.post(f'/admin/courses/{cid}/staff', {'email': 'newprof@gmail.com', 'name': 'New Prof', 'role': 'faculty'})
    db.expire_all()
    np = db.query(User).filter_by(email='newprof@gmail.com').one()
    assert np.course_roles(cid) == {'faculty'} and np.must_change_password
    b.post('/admin/terms', {'name': 'Fall 2028'})
    t2 = courses.term_by_name(db, 'Fall 2028')
    r = b.post(f'/admin/courses/{cid}/clone', {'term_id': str(t2.id)})
    new = int(r.headers['location'].rsplit('/', 1)[1])
    db.expire_all()
    assert db.get(Course, new).status == 'draft' and db.get(Course, new).cloned_from == cid and np.course_roles(new) == {'faculty'}
    b.post(f'/admin/courses/{new}/staff/{np.id}/remove', {'role': 'faculty'})
    db.expire_all()
    assert db.get(User, np.id).course_roles(new) == set()
    assert 'ADM-1' in b.get(f'/admin/courses?term={t.id}').text


def test_marker_model_is_admin_only(db, login, tmp_path, monkeypatch):
    from app import config, policy
    status = tmp_path / 'status.json'
    status.write_text(json.dumps({'models': [{'file': 'qwen2.5-1.5b-instruct-q4_k_m.gguf', 'size': '1.1 GB'},
                                             {'file': 'qwen3-1.7b-q4_k_m.gguf', 'size': '1.2 GB'},
                                             {'file': 'nomic-embed-text-v1.5.Q4_K_M.gguf', 'size': '0.1 GB'}]}))
    monkeypatch.setattr(config, 'HOST_STATUS_FILE', str(status))
    monkeypatch.setattr(config, 'HOST_BACKUPS_DIR', str(tmp_path))
    make_user(db, 'prof', role='faculty')
    assert login('prof').post('/admin/ai/model', {'file': 'qwen3-1.7b-q4_k_m.gguf'}).status_code == 403
    assert policy.get('llm_model')['file'] == 'qwen2.5-1.5b-instruct-q4_k_m.gguf'           # the current marker stays the default
    make_user(db, 'boss', role='admin')
    b = login('boss')
    page = b.get('/admin/ai').text
    assert 'qwen3-1.7b-q4_k_m.gguf' in page and 'nomic-embed' not in page.split('Marker model')[1].split('</form>')[0]
    b.post('/admin/ai/model', {'file': '../../etc/passwd.gguf', 'password': PASSWORD, 'typed': 'SWITCH MODEL'})
    assert not (tmp_path / '.model-requested').exists()
    b.post('/admin/ai/model', {'file': 'qwen3-1.7b-q4_k_m.gguf', 'password': PASSWORD, 'typed': 'SWITCH MODEL'})
    req = json.loads((tmp_path / '.model-requested').read_text())
    policy.clear()
    assert req['file'] == 'qwen3-1.7b-q4_k_m.gguf' and policy.get('llm_model')['alias'] == 'qwen3-1.7b'
    from app import ai
    assert ai.marker_alias() == 'qwen3-1.7b'


def test_neutral_branding_and_course_logos(db, login):
    make_user(db, 'stu')
    page = login('stu').get('/student').text
    assert 'Orangebd LMS' in page and '/brand/course/1/' not in page          # course 1 in the tests has no logos
    db.get(Course, 1).branding = {'logos': ['mbstu-logo.png']}
    db.commit()
    from app import policy
    policy.clear()
    s = login('stu')
    assert '/brand/course/1/mbstu-logo.png' in s.get('/student').text
    assert s.get('/brand/course/1/mbstu-logo.png').status_code == 200
    assert s.get('/brand/course/1/other.png').status_code == 404


# ---------------- the move of a 1.x database to course 1 ----------------

def test_migration_0005_keeps_every_row_and_makes_course_1():
    url = os.environ['DATABASE_URL'].rsplit('/', 1)[0] + '/lms_migtest'
    admin = create_engine(os.environ['ADMIN_DATABASE_URL'], isolation_level='AUTOCOMMIT')
    with admin.connect() as c:
        c.execute(text('DROP DATABASE IF EXISTS lms_migtest WITH (FORCE)'))
        c.execute(text('CREATE DATABASE lms_migtest'))
    env = dict(os.environ, DATABASE_URL=url)
    here = os.path.join(os.path.dirname(__file__), '..')
    subprocess.run([sys.executable, '-m', 'alembic', 'upgrade', '0004'], cwd=here, env=env, check=True, capture_output=True)
    e = create_engine(url)
    with e.begin() as c:
        x = c.execute
        x(text("INSERT INTO users (username, email, full_name, role, roles, password_hash, must_change_password, session_version, active, created_at, student_id, team, is_preview) VALUES "
               "('jahidul', 'j@x.org', 'J', 'admin', '{admin}', 'h', false, 1, true, now(), NULL, NULL, false),"
               "('shamim', 's@x.org', 'S', 'faculty', '{faculty}', 'h', false, 1, true, now(), NULL, NULL, false),"
               "('owner', 'o@x.org', 'O', 'admin', '{admin,faculty,student}', 'h', false, 1, true, now(), 'PREVIEW', NULL, true),"
               "('stu', 'st@x.org', 'St', 'student', '{student}', 'h', false, 1, true, now(), 'CE1', 'Team A', false)"))
        x(text("INSERT INTO settings (key, value, updated_at) VALUES "
               "('course', CAST(:c AS json), now()), ('digest', CAST(:d AS json), now()), ('teams', CAST('[\"Team A\"]' AS json), now())"),
          {'c': json.dumps({'name': 'Industry Practices in Agentic Software Engineering', 'code': 'CSE-4207', 'semester_label': '2026-27'}),
           'd': json.dumps({'time': '08:00', 'recipients': ['shamim@orangebd.com'], 'enabled': True, 'last_sent': None})})
        qid = x(text("INSERT INTO quizzes (key, week, kind, set_no, title, content, content_hash, source_path, is_sample, present, locked, "
                     "max_attempts, show_results, results_released, synced_at, updated_at) VALUES ('week-01/graded', 1, 'graded', 0, 'Q', "
                     "CAST('{}' AS json), 'h', 'weeks/week-01/quiz.json', false, true, false, 1, 'after_release', false, now(), now()) RETURNING id")).scalar()
        x(text("INSERT INTO attempts (quiz_id, user_id, number, status, snapshot, seed, started_at, over_time, auto_points, score, max_score, needs_grading) "
               "VALUES (:q, 4, 1, 'submitted', CAST('{}' AS json), 0, now(), false, 1, 1, 1, false)"), {'q': qid})
        tid = x(text("INSERT INTO tasks (title, description, target, late_policy, late_penalty, max_points, allow_files, active, created_at) "
                     "VALUES ('T', 'd', 'all', 'accept', 0, 10, true, true, now()) RETURNING id")).scalar()
        x(text("INSERT INTO submissions (task_id, user_id, text, submitted_at, is_late) VALUES (:t, 4, 'x', now(), false)"), {'t': tid})
        x(text("INSERT INTO feedback (student_id, text, created_at) VALUES (4, 'good', now())"))
        x(text("INSERT INTO announcements (title, body, target, send_email, active, created_at) VALUES ('A', 'b', 'all', false, true, now())"))
        x(text("INSERT INTO audit_log (at, action) VALUES (now(), 'login')"))
    tables = ('users', 'quizzes', 'attempts', 'tasks', 'submissions', 'feedback', 'announcements', 'settings')
    with e.connect() as c:
        before = {t: c.execute(text(f'SELECT count(*) FROM {t}')).scalar() for t in tables}
    e.dispose()
    subprocess.run([sys.executable, '-m', 'alembic', 'upgrade', 'head'], cwd=here, env=env, check=True, capture_output=True)
    e = create_engine(url)
    with e.connect() as c:
        after = {t: c.execute(text(f'SELECT count(*) FROM {t}')).scalar() for t in tables}
        assert after == before
        code, title, inst, settings_json = c.execute(text('SELECT code, title, institution, settings FROM courses')).one()
        assert code == 'CSE-4207' and title.startswith('Industry Practices') and 'MBSTU' in inst
        s = settings_json if isinstance(settings_json, dict) else json.loads(settings_json)
        assert s['digest']['recipients'] == ['shamim@orangebd.com'] and s['sync_repo'] and s['teams'] == ['Team A']
        assert c.execute(text('SELECT name FROM terms')).scalar() == '2026-27'
        for t in ('quizzes', 'tasks', 'feedback', 'announcements'):
            assert c.execute(text(f'SELECT count(*) FROM {t} WHERE course_id = 1')).scalar() == before[t], t
        members = sorted(c.execute(text('SELECT u.username, m.role, m.student_id, m.team FROM course_members m JOIN users u ON u.id = m.user_id')).all())
        assert members == [('owner', 'faculty', None, None), ('owner', 'student', 'PREVIEW', None), ('shamim', 'faculty', None, None),
                           ('stu', 'student', 'CE1', 'Team A')]
        assert c.execute(text("SELECT count(*) FROM audit_log WHERE action = 'migration_multi_course'")).scalar() == 1
    e.dispose()
    with admin.connect() as c:
        c.execute(text('DROP DATABASE IF EXISTS lms_migtest WITH (FORCE)'))
    admin.dispose()


def test_compact_marking_prompt_follows_the_marker_setting(db, monkeypatch):
    from app import ai, config, policy, settings
    sent = []

    def post(url, payload, timeout):
        sent.append(payload)
        if 'You mark a student answer' in payload['messages'][0]['content']:
            return {'model': 'qwen3-1.7b', 'choices': [{'message': {'content': json.dumps({'met': [True, False, True], 'feedback': 'Add a risk.'})}}]}
        return {'model': 'qwen2.5', 'choices': [{'message': {'content': json.dumps({'score': 1.5, 'feedback': 'ok'})}}]}
    monkeypatch.setattr(ai, '_post', post)
    monkeypatch.setattr(config, 'LLM_URL', 'http://llm.test')
    assert ai.marker_prompt() == 'rubric' and ai.assess('Q', 'a\nb\nc', None, 'ans', 3)['score'] == 1.5     # 2.0.0 default unchanged
    settings.put(db, 'llm_model', {'file': 'Qwen3-1.7B-Q4_K_M.gguf', 'alias': 'qwen3-1.7b'})
    db.commit()
    policy.clear()
    assert ai.marker_prompt() == 'compact'
    r = ai.assess('Q', '- names the owner\n- names a risk\n- gives a fix', 'model answer', 'ans', 3)
    assert r['score'] == 2.0 and [c['point'] for c in r['checks']] == ['names the owner', 'names a risk', 'gives a fix']
    p = sent[-1]
    assert p['temperature'] == 0.0 and p['response_format']['json_schema']['schema']['properties']['met']['maxItems'] == 3
    assert p['messages'][1]['content'].endswith('Student answer: ans')         # the answer last: the shared prefix stays cached
    assert ai.assess('Q', 'r', None, 'ans', 4.5)['score'] == 2.0                # 2 of 5 points met, scaled to 4.5 marks: 1.8, to the nearest 0.5
    settings.put(db, 'llm_model', {'file': 'Qwen3-1.7B-Q4_K_M.gguf', 'alias': 'qwen3-1.7b', 'prompt': 'rubric'})
    db.commit()
    policy.clear()
    assert ai.marker_prompt() == 'rubric'                                       # an explicit choice wins
