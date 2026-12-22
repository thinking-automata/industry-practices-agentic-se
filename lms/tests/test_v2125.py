"""2.12.5 (Q-7): attendance: a phone list where everyone starts present, an optional 4-digit code, the student's own
record, a minimum % that is only shown, and attendance in analytics and the student record."""
from datetime import timedelta

from sqlalchemy import select

from app import attendance as AT, settings
from app.models import AttendanceMark, ClassSession, now
from conftest import make_user


def _session(te):
    te.post('/teacher/attendance', {'title': 'Week 1 lecture'})


def test_teacher_records_a_class_quickly(content, login):
    studs = [make_user(content, f's{i:02d}') for i in range(60)]
    make_user(content, 'teach', role='faculty')
    te = login('teach')
    _session(te)
    s = content.scalar(select(ClassSession))
    page = te.get(f'/teacher/attendance/{s.id}').text
    assert page.count('value="present" checked') == 60                                                 # AC1: all present by default
    form = {f'st_{u.id}': 'present' for u in studs}
    form[f'st_{studs[0].id}'], form[f'st_{studs[1].id}'] = 'absent', 'late'
    r = te.post(f'/teacher/attendance/{s.id}', form, follow_redirects=True)
    assert '58 present, 1 late, 1 absent' in r.text
    assert content.scalar(select(AttendanceMark).where(AttendanceMark.student_id == studs[0].id)).status == 'absent'
    summ = AT.summary(content, 1)
    assert summ[studs[1].id]['percent'] == 100 and summ[studs[0].id]['percent'] == 0


def test_student_sees_own_record_and_the_minimum_never_blocks(content, login):
    stu = make_user(content, 'stu')
    other = make_user(content, 'other')
    make_user(content, 'teach', role='faculty')
    te = login('teach')
    te.post('/teacher/course/features', {'att_min': '75', 'disc_anonymous': '1', 'reply_days': '2'})
    for _ in range(2):
        _session(te)
    a, b = list(content.scalars(select(ClassSession).order_by(ClassSession.id)))
    te.post(f'/teacher/attendance/{a.id}', {f'st_{stu.id}': 'present', f'st_{other.id}': 'present'})
    te.post(f'/teacher/attendance/{b.id}', {f'st_{stu.id}': 'absent', f'st_{other.id}': 'late'})
    s = login('stu')
    page = s.get('/attendance').text
    assert '50%' in page and 'at least 75%' in page and 'Absent' in page                               # AC2
    assert 'Other' not in page
    assert s.get('/student').status_code == 200 and s.get('/student/tasks').status_code == 200          # AC3: nothing blocked
    page = te.get('/teacher/attendance').text
    assert 'below 75%' in page
    assert 'Attendance' in te.get('/teacher/analysis?view=attendance').text
    assert 'attendance 50%' in te.get(f'/teacher/student/{stu.id}').text
    assert 'attendance 50%' in te.get(f'/teacher/student/{stu.id}/record.html').text


def test_code_marks_present_once_expires_and_limits_guesses(content, login):
    stu = make_user(content, 'stu')
    make_user(content, 'teach', role='faculty')
    te = login('teach')
    _session(te)
    s_ = content.scalar(select(ClassSession))
    te.post(f'/teacher/attendance/{s_.id}/code')
    content.expire_all()
    code = content.get(ClassSession, s_.id).code
    assert code and len(code) == 4 and code in te.get(f'/teacher/attendance/{s_.id}').text
    st = login('stu')
    r = st.post('/attendance/code', {'code': code}, follow_redirects=True)
    assert 'marked present' in r.text
    m = content.scalar(select(AttendanceMark).where(AttendanceMark.student_id == stu.id))
    assert (m.status, m.source) == ('present', 'code')
    te.post(f'/teacher/attendance/{s_.id}', {f'st_{stu.id}': 'late'})                                  # the teacher decides
    st.post('/attendance/code', {'code': code})
    content.expire_all()
    assert content.scalar(select(AttendanceMark).where(AttendanceMark.student_id == stu.id)).status == 'late'
    s2 = content.get(ClassSession, s_.id)
    s2.code_expires_at = now() - timedelta(minutes=1)
    content.commit()
    make_user(content, 'late')
    lt = login('late')
    assert 'not right or has expired' in lt.post('/attendance/code', {'code': code}, follow_redirects=True).text
    for _ in range(5):
        lt.post('/attendance/code', {'code': '0000'})
    assert 'Too many wrong codes' in lt.post('/attendance/code', {'code': code}, follow_redirects=True).text


def test_tas_take_attendance_and_students_cannot(content, login):
    stu = make_user(content, 'stu')
    make_user(content, 'helper', role='ta')
    h = login('helper')
    h.post('/teacher/attendance', {'title': 'Lab'})
    s = content.scalar(select(ClassSession))
    assert s is not None
    h.post(f'/teacher/attendance/{s.id}', {f'st_{stu.id}': 'absent'})
    assert content.scalar(select(AttendanceMark)).status == 'absent'
    assert login('stu').get('/teacher/attendance').status_code == 403
