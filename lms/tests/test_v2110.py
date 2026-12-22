"""2.11.0: QW-1 "Message the students who…" and QW-2 replies on feedback (acceptance criteria of 04-roadmap.md)."""
from datetime import timedelta

import pytest
from sqlalchemy import select

from conftest import make_user
from app import mailer
from app.models import AuditLog, Course, CourseMember, Feedback, FeedbackReply, Notification, Submission, Task, User, now


@pytest.fixture
def outbox():
    mailer.OUTBOX.clear()
    yield mailer.OUTBOX


def _course(db):
    return db.scalar(select(Course).where(Course.code == 'CSE-AgenticSE'))


def _staff(db, login, name, role='faculty'):
    make_user(db, name, role=role if role != 'ta' else 'student')
    u = db.scalar(select(User).where(User.username == name))
    c = _course(db)
    m = db.scalar(select(CourseMember).where(CourseMember.user_id == u.id, CourseMember.course_id == c.id))
    if m is None:
        m = CourseMember(course_id=c.id, user_id=u.id, role=role)
        db.add(m)
    m.role = role
    if role == 'ta':
        u.roles = list(set((u.roles or []) + ['ta']))
    db.commit()
    a = login(name)
    a.get(f'/c/{c.id}?to=teacher')
    return a, u


def _class(db, n=10):
    out = []
    for i in range(n):
        make_user(db, f'qs{i}', role='student')
        u = db.scalar(select(User).where(User.username == f'qs{i}'))
        u.email_verified = True
        out.append(u)
    db.commit()
    return out


def test_qw1_exact_recipients_private_copies_audit_and_12h_guard(db, login, outbox):
    studs = _class(db)
    c = _course(db)
    t = Task(course_id=c.id, title='Gate 1: Problem and as-is', week=5, max_points=100, target='all')
    db.add(t)
    db.flush()
    others = [s for s in db.scalars(select(User).where(User.class_member(), User.active.is_(True))) if s not in studs]
    for s in studs[3:] + others:
        db.add(Submission(task_id=t.id, user_id=s.id, text='x', submitted_at=now()))
    db.commit()
    a, _ = _staff(db, login, 'qteach')
    page = a.get(f'/teacher/message?group=task:{t.id}:missing').text
    assert '3 students' in page and all(s.full_name in page for s in studs[:3]) and studs[4].full_name not in page
    assert '@' not in page.split('3 students', 1)[1].split('</section>', 1)[0]                  # names only, no addresses
    a.post('/teacher/message', {'group': f'task:{t.id}:missing', 'text': 'আপনি এখনো **Gate 1** Submit করেননি।', 'channel': 'both'})
    n = db.scalars(select(Notification).where(Notification.kind == 'message')).all()
    assert sorted(x.user_id for x in n) == sorted(s.id for s in studs[:3])
    assert len(outbox) == 3 and all(m['To'].count('@') == 1 and not m['Cc'] and not m['Bcc'] for m in outbox)
    assert {m['To'] for m in outbox} == {s.email for s in studs[:3]}
    log = db.scalar(select(AuditLog).where(AuditLog.action == 'message_students').order_by(AuditLog.id.desc()))
    assert log.detail['recipients'] == 3
    outbox.clear()
    page = a.get(f'/teacher/message?group=task:{t.id}:missing').text
    assert 'skipped' in page
    r = a.post('/teacher/message', {'group': f'task:{t.id}:missing', 'text': 'again', 'channel': 'both'}, follow_redirects=True)
    assert 'Sent to 0' in r.text and '3 skipped' in r.text and not outbox


def test_qw1_ta_only_when_the_course_allows(db, login):
    _class(db, 2)
    ta, _ = _staff(db, login, 'qta', role='ta')
    r = ta.post('/teacher/message', {'group': 'noteam', 'text': 'Join a team', 'channel': 'lms'})
    assert r.status_code == 403
    c = _course(db)
    c.settings = dict(c.settings or {}, ta_may_message=True)
    db.commit()
    r = ta.post('/teacher/message', {'group': 'noteam', 'text': 'Join a team', 'channel': 'lms'})
    assert r.status_code == 303
    assert ta.get('/teacher/message?group=bogus').status_code == 404


def test_qw2_reply_thread_privacy_read_state_and_delete_window(db, login, outbox):
    s1, s2 = _class(db, 2)
    c = _course(db)
    a, teacher = _staff(db, login, 'rteach')
    f = Feedback(course_id=c.id, student_id=s1.id, author_id=teacher.id, text='Good start; check your as-is model.')
    db.add(f)
    db.commit()
    st = login(s1.username)
    page = st.get('/student/feedback').text
    assert f'action="/replies/note/{f.id}"' in page and 'Reply' in page                     # a Reply box on every item
    st.post(f'/replies/note/{f.id}', {'body': 'Thank you. Which part of the model is wrong?'})
    dash = a.get('/teacher').text
    assert 'student message waits for your answer' in dash and '/teacher/messages' in dash      # within one page load
    other = login(s2.username)
    assert other.get(f'/replies/note/{f.id}').status_code == 404                              # private to the student and staff
    assert 'Not seen yet' in st.get(f'/replies/note/{f.id}').text
    a.get(f'/replies/note/{f.id}')
    assert 'Seen by your teacher' in st.get(f'/replies/note/{f.id}').text
    a.post(f'/replies/note/{f.id}', {'body': 'The pain points: add measured delays.'})
    assert any(n.user_id == s1.id and n.kind == 'reply' for n in db.scalars(select(Notification)))
    assert 'student reply waits' not in a.get('/teacher').text                                # answered now
    mine = db.scalar(select(FeedbackReply).where(FeedbackReply.author_id == s1.id))
    r = st.post(f'/replies/note/{f.id}/delete/{mine.id}', follow_redirects=True)
    assert 'Reply deleted' in r.text
    st.post(f'/replies/note/{f.id}', {'body': 'One more question.'})
    late = db.scalar(select(FeedbackReply).where(FeedbackReply.author_id == s1.id))
    late.created_at = now() - timedelta(minutes=16)
    db.commit()
    assert 'kept after 15 minutes' in st.post(f'/replies/note/{f.id}/delete/{late.id}', follow_redirects=True).text
    assert db.get(FeedbackReply, late.id) is not None
