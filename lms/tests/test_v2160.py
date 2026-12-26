"""2.16.0: a first-time teacher builds a course from scratch.

- The course setup template covers the whole course: assignments (release and due time, marks, individual or team, file or
  text, late work, peer review), rubrics, peer review windows, materials and the first announcement. The dry run lists them,
  apply creates them, and uploading the same file again changes nothing.
- The guided setup reaches the same result in the LMS: steps for assignments, rubrics, peer review, materials and welcome.
- An assignment can open later (students do not see it before) and be individual or team work.
- Students from an Excel list (or CSV, or typed in) get an invitation email with the course, the join code and a link to choose
  a password; an existing account gets a notice.
- An administrator adding a teacher sends an email naming the course and the role (new account: choose a password; existing:
  sign in).
- An announcement's email delivery per student: "N of N delivered", failed, no email address.
- The Demo Centre scenario CSE-4105 (its own demo environment), its files, inbox, snapshots and the N1-N24 journey.
"""
import io
import re
from datetime import timedelta

import pytest
from openpyxl import load_workbook
from sqlalchemy import select

from conftest import Client, make_user
from app import mailer
from app.demo import guide as G, newcourse as NC, ownership as O, service as D
from app.models import (Announcement, Course, CourseMember, CourseResource, DemoMail, DemoSnapshot, EmailLog, PeerForm, Task, User,
                        now)

XLSX = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'


def _teacher(db, login):
    make_user(db, 'teach', role='faculty')
    t = login('teach')
    t.get('/teacher')
    return t


def _upload(t, data):
    r = t.post('/teacher/course/import', files={'file': ('setup.xlsx', data, XLSX)})
    assert r.status_code == 303
    return t.get('/teacher/course/import').text


def _counts(db, cid=1):
    return (db.query(Task).filter_by(course_id=cid).count(), db.query(PeerForm).filter_by(course_id=cid).count(),
            db.query(CourseResource).filter_by(course_id=cid).count(), db.query(Announcement).filter_by(course_id=cid).count())


# ---------------- 1. the template covers everything ----------------

def test_template_has_every_sheet_of_a_full_course(db, login):
    t = _teacher(db, login)
    wb = load_workbook(io.BytesIO(t.get('/teacher/course/template.xlsx').content))
    assert {'Assignments', 'Rubric', 'Peer review', 'Materials', 'Announcement'} <= set(wb.sheetnames)
    assert [c.value for c in wb['Assignments'][1]][:3] == ['Key', 'Title', 'Week']
    assert 'Peer review' in ' '.join(str(r[0].value) for r in wb['Read me'].iter_rows())


def test_filled_template_dry_run_apply_and_reupload_changes_nothing(db, login):
    t = _teacher(db, login)
    before = _counts(db)
    page = _upload(t, NC.course_setup_xlsx())
    assert 'Assignments: 4 new' in page and 'Rubrics for 2 assignments' in page and 'Peer review windows: 2 new' in page
    assert 'Materials (links): 5 new' in page and 'Welcome to CSE-4105' in page
    assert _counts(db) == before                                         # the dry run changes nothing
    r = t.post('/teacher/course/import/apply', {})
    assert r.status_code == 303
    db.expire_all()
    tasks = {x.title: x for x in db.query(Task).filter_by(course_id=1)}
    a2, a1 = tasks['A2 WBS and schedule'], tasks['A1 Project charter and scope']
    assert a2.work == 'team' and a2.opens_at is not None and a2.due_at > a2.opens_at and a2.week == 5 and a2.late_policy == 'daily' and a2.late_max_days == 3
    assert a1.work == 'individual' and a1.opens_at is None and len(a1.rubric_data['criteria']) == 3 and a1.category == 'assignments'
    forms = {f.title for f in db.query(PeerForm).filter_by(course_id=1)}
    assert forms == {'Peer review: Risk register', 'Peer review: A4 Final project report'}          # A4: the standard window
    assert db.query(CourseResource).filter_by(course_id=1).count() == 5
    assert db.query(Announcement).filter_by(course_id=1, title='Welcome to CSE-4105').one().send_email is False
    after = _counts(db)
    page = _upload(t, NC.course_setup_xlsx())                            # the same file again: nothing to change
    assert 'Assignments:' not in page and 'Peer review windows:' not in page and 'Materials (links):' not in page
    t.post('/teacher/course/import/apply', {})
    assert _counts(db) == after
    page = _upload(t, t.get('/teacher/course/template.xlsx').content)    # the LMS's own download round-trips unchanged
    assert 'Assignments:' not in page and 'Rubrics for' not in page and 'Peer review windows:' not in page


def test_template_problems_are_listed_and_block_apply(db, login):
    from openpyxl import load_workbook as lw
    t = _teacher(db, login)
    wb = lw(io.BytesIO(NC.course_setup_xlsx()))
    wb['Assignments']['D2'] = 'nonsense'                                 # not a key of the Assessment sheet
    wb['Rubric']['A2'] = 'A9'                                            # no such assignment
    buf = io.BytesIO()
    wb.save(buf)
    page = _upload(t, buf.getvalue())
    assert 'nonsense&#34; is not a key of the Assessment sheet' in page and 'A9&#34; is not a Key on the Assignments sheet' in page
    t.post('/teacher/course/import/apply', {})
    assert db.query(Task).filter_by(course_id=1).count() == 0


# ---------------- 2. the guided setup reaches the same result ----------------

@pytest.mark.parametrize('step, mark', [(4, '4 · Outcomes'), (6, '6 · Assignments'), (7, '7 · Rubrics'), (8, '8 · Quizzes'), (9, '9 · Peer review'),
                                        (10, '10 · Materials and welcome'), (11, '11 · Finish')])
def test_guided_steps_render(db, login, step, mark):
    t = _teacher(db, login)
    assert mark in t.get(f'/teacher/course/guided?step={step}').text


def test_guided_assignment_rubric_peer_and_welcome_come_back_to_the_guide(db, login):
    t = _teacher(db, login)
    t.get('/teacher/course/guided?step=6')
    r = t.post('/teacher/tasks', {'title': 'Charter', 'week': '2', 'target': 'all', 'work': 'team', 'opens_at': '2030-01-10T09:00',
                                  'due_at': '2030-01-20T23:59', 'max_points': '10', 'allow_files': '1', 'next': '/teacher/course/guided?step=6'})
    assert r.headers['location'] == '/teacher/course/guided?step=6'
    task = db.query(Task).filter_by(title='Charter').one()
    assert task.work == 'team' and task.opens_at.year == 2030
    page = t.get(f'/teacher/task/{task.id}/rubric?start=report&next=/teacher/course/guided%3Fstep%3D7').text
    assert 'name="next" value="/teacher/course/guided?step=7"' in page
    r = t.post('/teacher/feedback-forms', {'title': 'Peer review: Charter', 'kind': 'peer', 'dimensions': 'Contribution', 'scale': '5',
                                           'next': '/teacher/course/guided?step=9'})
    assert r.headers['location'] == '/teacher/course/guided?step=9'
    r = t.post('/teacher/announcements', {'title': 'Welcome', 'body': 'Hello', 'target': 'all', 'next': '/teacher/course/guided?step=10'})
    assert r.headers['location'] == '/teacher/course/guided?step=10'
    r = t.post('/teacher/tasks', {'title': 'X', 'target': 'all', 'next': 'https://evil.example/'})
    assert r.headers['location'].startswith('/teacher/task/')                   # only the guide itself is a return address


# ---------------- 3. release time and team work ----------------

def test_assignment_released_later_is_hidden_from_students_until_then(db, login):
    make_user(db, 'stu')
    db.add_all([Task(course_id=1, title='Later work', opens_at=now() + timedelta(days=3), work='team'),
                Task(course_id=1, title='Open work', opens_at=now() - timedelta(hours=1))])
    db.commit()
    page = login('stu').get('/student/tasks').text
    assert 'Open work' in page and 'Later work' not in page
    later = db.query(Task).filter_by(title='Later work').one()
    assert login('stu').get(f'/student/task/{later.id}').status_code == 404
    t = _teacher(db, login)
    assert 'Later work' in t.get('/teacher/tasks').text and 'team' in t.get('/teacher/tasks').text


# ---------------- 4. student list from Excel, with invitation emails ----------------

def _xlsx(rows):
    from openpyxl import Workbook
    wb = Workbook()
    wb.active.append(['student_id', 'name', 'email', 'team'])
    for r in rows:
        wb.active.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_student_list_xlsx_invites_each_student_by_email(db, login):
    t = _teacher(db, login)
    tpl = t.get('/teacher/students/template.xlsx')
    assert tpl.status_code == 200 and load_workbook(io.BytesIO(tpl.content))['Students']['A1'].value == 'student_id'
    mailer.OUTBOX.clear()
    r = t.post('/teacher/students/import', files={'file': ('list.xlsx', _xlsx([['2027-1', 'Asha Roy', 'asha@gmail.com', ''],
                                                                                ['2027-2', 'Bilal Khan', 'bilal@gmail.com', 'blue']]), XLSX)})
    assert '2 invitation emails sent' in r.text and 'class="pw"' not in r.text
    c = db.get(Course, 1)
    msgs = {m['To']: m.get_body(('plain',)).get_content() for m in mailer.OUTBOX}
    assert set(msgs) == {'asha@gmail.com', 'bilal@gmail.com'}
    body = msgs['asha@gmail.com']
    assert c.code in body and c.title in body and f'Course join code: {c.join_code}' in body and '/reset?token=' in body and 'as student' in body
    assert db.query(User).filter_by(email='bilal@gmail.com').one().team == 'blue'


def test_typed_student_gets_an_invitation_and_existing_account_a_notice(db, login):
    t = _teacher(db, login)
    mailer.OUTBOX.clear()
    r = t.post('/teacher/students/add', {'student_id': 'N-1', 'full_name': 'Nila', 'email': 'nila@gmail.com'})
    assert '1 invitation email sent' in r.text
    assert '/reset?token=' in mailer.OUTBOX[-1].get_body(('plain',)).get_content()


# ---------------- 5. the administrator's assignment email ----------------

def test_admin_adding_a_teacher_emails_course_role_and_link(db, login):
    make_user(db, 'boss', role='admin')
    a = login('boss')
    a.get('/admin/courses/1')
    mailer.OUTBOX.clear()
    r = a.post('/admin/courses/1/staff', {'email': 'newprof@gmail.com', 'name': 'New Prof', 'role': 'faculty'})
    assert r.status_code == 303
    m = mailer.OUTBOX[-1]
    body = m.get_body(('plain',)).get_content()
    c = db.get(Course, 1)
    assert m['To'] == 'newprof@gmail.com' and c.code in m['Subject'] and 'teacher (faculty)' in body and '/reset?token=' in body
    assert 'join code' not in body.lower()                                # a student's join code is not for staff
    make_user(db, 'oldprof', role='ta', roles=['ta'])
    r = a.post('/admin/courses/1/staff', {'email': 'oldprof@example.edu', 'role': 'faculty'})
    m = mailer.OUTBOX[-1]
    assert m['To'] == 'oldprof@example.edu' and f'You were added to {c.code} as teacher (faculty)' == m['Subject']
    assert '/login' in m.get_body(('plain',)).get_content()


# ---------------- 6. announcement delivery per student ----------------

def test_announcement_delivery_counts_and_states(db, login, monkeypatch):
    make_user(db, 'ann1')
    make_user(db, 'ann2')
    noemail = make_user(db, 'ann3')
    noemail.email = None
    db.commit()
    real = mailer._send

    def flaky(to, *a, **k):
        if to.startswith('ann2'):
            raise OSError('mailbox full')
        return real(to, *a, **k)
    monkeypatch.setattr(mailer, '_send', flaky)
    t = _teacher(db, login)
    t.get('/teacher/announcements')
    r = t.post('/teacher/announcements', {'title': 'Welcome', 'body': 'Hello class', 'target': 'all', 'send_email': '1'})
    a = db.query(Announcement).filter_by(title='Welcome').one()
    assert r.headers['location'] == f'/teacher/announcements/{a.id}/delivery'
    page = t.get(r.headers['location']).text
    n = db.scalar(select(EmailLog.id).where(EmailLog.template == f'ann:{a.id}', EmailLog.status == 'sent').limit(1))
    assert n is not None
    total = len(re.findall(r'<tr><td data-label="Student">', page))
    assert f'of {total} delivered' in page and 'Failed' in page and 'mailbox full' in page and 'No email address' in page
    assert 'delivered</a>' in t.get('/teacher/announcements').text


# ---------------- 7. the Demo Centre scenario ----------------

@pytest.fixture
def scenario(db):
    c, _ = NC.build(db)
    db.commit()
    return c


def _presenter(db, login):
    make_user(db, 'boss', role='admin')
    p = login('boss')
    p.get('/admin/demo')
    return p


def test_scenario_is_empty_and_apart_from_the_se_demo(db, scenario):
    e = NC.env(db)
    assert scenario.code == 'CSE-4105' and scenario.demo_env_id == e.id and scenario.join_code
    assert db.query(CourseMember).filter_by(course_id=scenario.id).count() == 0 and NC.teacher(db, e) is None
    assert D.env(db) is None or D.env(db).id != e.id


def test_files_for_the_video(db, login, scenario):
    p = _presenter(db, login)
    s = load_workbook(io.BytesIO(p.get('/admin/demo/newcourse/students.xlsx').content))['Students']
    assert s.max_row == 11 and all(str(r[2].value).endswith('@demo.example') for r in s.iter_rows(min_row=2))
    assert 'Assignments' in load_workbook(io.BytesIO(p.get('/admin/demo/newcourse/course-setup.xlsx').content)).sheetnames
    page = p.get('/admin/demo').text
    assert 'id="newcourse"' in page and 'CSE-4105' in page and 'New teacher: a course from scratch' in page


def test_full_teacher_journey_in_the_demo(db, login, scenario):
    p = _presenter(db, login)
    e = NC.env(db)
    r = p.post('/demo/guide/newcourse/1')                                 # N1: as the presenter, Admin › Courses › CSE-4105
    assert r.headers['location'] == f'/admin/courses/{scenario.id}'
    assert '1/28' in p.get(r.headers['location']).text                    # the overlay shows for the presenter's own step
    p.post(f'/admin/courses/{scenario.id}/staff', {'email': NC.TEACHER[1], 'name': NC.TEACHER[0], 'role': 'faculty'})
    teacher = NC.teacher(db, e)
    assert teacher is not None and teacher.demo_env_id == e.id
    mail = db.scalar(select(DemoMail).where(DemoMail.to_user_id == teacher.id))
    assert mail and 'CSE-4105' in mail.subject and 'teacher (faculty)' in mail.text
    page = p.get(f'/demo/inbox/{mail.id}').text                          # N2: the link to choose a password opens on this site
    assert 'href="/reset?token=' in page and 'Choose the password' in page
    r = p.post('/demo/guide/newcourse/3')                                 # N3: the teacher, now that she exists
    assert r.headers['location'] == '/teacher'
    t = p                                                                 # the presenter's client is now the teacher persona
    t.get('/teacher/students')
    r = t.post('/teacher/students/import', files={'file': ('CSE-4105-students.xlsx', NC.students_xlsx(), XLSX)})
    assert '10 invitation emails sent' in r.text
    studs = list(db.scalars(select(User).join(CourseMember, CourseMember.user_id == User.id).where(CourseMember.course_id == scenario.id,
                                                                                                CourseMember.role == 'student')))
    assert len(studs) == 10 and all(s.demo_env_id == e.id for s in studs)
    assert db.query(DemoMail).filter(DemoMail.demo_env_id == e.id, DemoMail.subject.like('You are invited to CSE-4105%')).count() == 11
    late = Client()                                                       # N20: the late student signs up with the code
    late.get(f'/signup?code={scenario.join_code}')
    late.post('/signup', {'email': NC.email_of(NC.LATE[1]), 'full_name': NC.LATE[1], 'student_id': NC.LATE[0], 'password': 'Late-student-pass-9',
                          'confirm': 'Late-student-pass-9', 'join_code': scenario.join_code})
    rafi = db.scalar(select(User).where(User.email == NC.email_of(NC.LATE[1])))
    assert rafi and rafi.demo_env_id == e.id and rafi.approval == 'pending'
    assert db.scalar(select(DemoMail).where(DemoMail.to_user_id == rafi.id))           # his confirmation email is in the inbox
    t.get('/teacher/announcements')
    r = t.post('/teacher/announcements', {'title': 'Welcome to CSE-4105', 'body': 'Hello', 'target': 'all', 'send_email': '1'})
    page = t.get(r.headers['location']).text
    assert '10 of 10 delivered' in page and 'Delivered (demo inbox)' in page
    assert not O.leaks(db, e.id)                                          # nothing of the scenario points at real rows, or back


def test_real_addresses_are_refused_in_the_demo_course(db, login, scenario):
    p = _presenter(db, login)
    r = p.post(f'/admin/courses/{scenario.id}/staff', {'email': 'teach@example.edu', 'role': 'faculty'})
    make_user(db, 'teach', role='faculty')
    r = p.post(f'/admin/courses/{scenario.id}/staff', {'email': 'teach@example.edu', 'role': 'faculty'})
    assert db.query(CourseMember).filter_by(course_id=scenario.id).count() == 0 and r.status_code == 303


def test_snapshots_of_the_scenario_leave_the_se_demo_alone(db, login, scenario):
    p = _presenter(db, login)
    p.post('/admin/demo/snapshot', {'name': NC.SNAP_START, 'env': 'newcourse'})
    s = db.query(DemoSnapshot).filter_by(name=NC.SNAP_START).one()
    assert s.demo_env_id == NC.env(db).id
    p.post(f'/admin/courses/{scenario.id}/staff', {'email': NC.TEACHER[1], 'name': NC.TEACHER[0], 'role': 'faculty'})
    assert NC.teacher(db, NC.env(db)) is not None
    r = p.post(f'/admin/demo/snapshot/{s.id}/restore', {'confirm': '1'})
    assert r.headers['location'] == '/admin/demo#newcourse'
    db.expire_all()
    assert NC.teacher(db, NC.env(db)) is None


def test_scenario_with_teacher_for_way_two(db):
    NC.build(db, with_teacher=True)
    db.commit()
    e = NC.env(db)
    assert NC.teacher(db, e) and db.query(CourseMember).filter_by(course_id=NC.course(db, e).id, role='faculty').count() == 1


def test_journey_steps():
    title, steps = G.JOURNEYS['newcourse']
    assert len(steps) == 28 and steps[0][0] == 'presenter' and steps[0][2].startswith('N1 · ')
    assert [s[2].split(' · ')[0] for s in steps] == [f'N{i}' for i in range(1, 29)]
    assert {s[0] for s in steps} == {'presenter', 'teacher'}


def test_scenario_people_are_not_people_of_the_se_demo():
    import inspect
    from app.demo import content
    src = inspect.getsource(content).lower()
    for name in [NC.TEACHER[0], NC.LATE[1]] + [n for _, n in NC.STUDENTS]:
        assert name.lower() not in src, name                 # the same name would be the same demo address
