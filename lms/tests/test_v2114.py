"""2.11.4: QW-3 deadline reminders for assignments and quizzes, QW-4 instant / daily digest / off (04-roadmap.md criteria)."""
from datetime import timedelta

import pytest
from sqlalchemy import select

from conftest import make_user
from app import automation, ctx, mailer, prefs
from app.models import AuditLog, Course, Notification, Quiz, Submission, Task, User, now


@pytest.fixture
def outbox():
    mailer.OUTBOX.clear()
    yield mailer.OUTBOX


def _setup(db, n=2, modes=None):
    c = db.scalar(select(Course).where(Course.code == 'CSE-AgenticSE'))
    c.settings = dict(c.settings or {}, features={**((c.settings or {}).get('features') or {}), 'reminders': True},
                      reminders={'email': True, 'task_due': True, 'task_overdue': True, 'quiz_window': True})
    studs = []
    for i in range(n):
        make_user(db, f'rs{i}', role='student')
        u = db.scalar(select(User).where(User.username == f'rs{i}'))
        u.email_verified = True
        u.email_prefs = {'modes': dict(modes or {'deadlines': 'instant'})}
        studs.append(u)
    db.commit()
    return c, studs


def _run(db, c, t):
    with ctx.using(c.id):
        from app import policy
        policy.clear()
        n = automation.run(db, t)
        db.commit()
    return n


def test_qw3_due_overdue_once_and_submit_stops_it(db, outbox):
    c, (a, b) = _setup(db)
    t0 = now()
    task = Task(course_id=c.id, title='Gate 1: Problem and as-is', due_at=t0 + timedelta(hours=30), late_policy='allow', target='all', max_points=100)
    db.add(task)
    db.commit()
    _run(db, c, t0)
    _run(db, c, t0 + timedelta(minutes=5))                                    # the worker twice: nothing twice
    due = db.scalars(select(Notification).where(Notification.kind == 'task_due')).all()
    assert sorted(x.user_id for x in due) == sorted([a.id, b.id]) and len(due) == 2
    assert sum(1 for m in outbox if 'Gate 1' in m['Subject']) == 2
    db.add(Submission(task_id=task.id, user_id=b.id, text='done', submitted_at=t0 + timedelta(hours=1)))
    db.commit()
    later = task.due_at + timedelta(hours=13)
    _run(db, c, later)
    _run(db, c, later + timedelta(hours=3))
    over = db.scalars(select(Notification).where(Notification.kind == 'task_overdue')).all()
    assert [x.user_id for x in over] == [a.id]                                # the one who submitted gets no overdue notice


def test_qw3_no_overdue_when_late_work_is_closed_and_quiz_window(db, outbox):
    c, (a,) = _setup(db, 1)
    t0 = now()
    db.add(Task(course_id=c.id, title='Closed', due_at=t0 - timedelta(hours=13), late_policy='block', target='all', max_points=10))
    q = Quiz(course_id=c.id, source='portal', key='rq', week=1, kind='graded', title='Week 1 quiz', content={'questions': []}, content_hash='rq', source_path='portal/rq',
             present=True, locked=False, opens_at=t0 - timedelta(hours=1), closes_at=t0 + timedelta(hours=20))
    db.add(q)
    db.commit()
    _run(db, c, t0)
    kinds = sorted(n.kind for n in db.scalars(select(Notification).where(Notification.user_id == a.id)))
    assert kinds == ['quiz_close', 'quiz_open']


def test_qw4_daily_digest_not_instant_and_bell_always(db, outbox):
    c, (a,) = _setup(db, 1, modes={'deadlines': 'daily'})
    t0 = now()
    db.add(Task(course_id=c.id, title='Gate 2', due_at=t0 + timedelta(hours=40), late_policy='allow', target='all', max_points=10))
    db.commit()
    _run(db, c, t0)
    assert db.scalar(select(Notification).where(Notification.user_id == a.id, Notification.kind == 'task_due'))   # the bell has it
    assert not [m for m in outbox if m['To'] == a.email]                                                      # no instant email
    prefs.send_digests(db, t0 + timedelta(hours=1), log=lambda *x: None)
    mine = [m for m in outbox if m['To'] == a.email]
    assert len(mine) == 1 and 'Gate 2' in mine[0].get_body(('plain',)).get_content()
    outbox.clear()
    prefs.send_digests(db, t0 + timedelta(hours=2), log=lambda *x: None)
    assert not outbox                                                                                         # empty: not sent


def test_qw4_off_still_in_bell_and_page_saves_audited(db, login, outbox):
    c, (a,) = _setup(db, 1, modes={'deadlines': 'off'})
    db.add(Task(course_id=c.id, title='Gate 3', due_at=now() + timedelta(hours=40), late_policy='allow', target='all', max_points=10))
    db.commit()
    _run(db, c, now())
    assert db.scalar(select(Notification).where(Notification.user_id == a.id)) and not outbox
    s = login(a.username)
    page = s.get('/account/email').text
    assert 'My notifications' in page and 'Daily digest' in page and 'Feedback and replies' in page
    s.post('/account/email', {'deadlines': 'instant', 'feedback': 'daily', 'announcements': 'off', 'discussions': 'daily', 'team': 'instant'})
    db.expire_all()
    u = db.get(User, a.id)
    assert prefs.mode(u, 'feedback') == 'daily' and prefs.mode(u, 'announcements') == 'off'
    assert db.scalar(select(AuditLog).where(AuditLog.action == 'email_prefs', AuditLog.actor_id == a.id))


def test_legacy_off_choice_still_counts():
    class U:
        email_prefs = {'reminders': False, 'announcement': True}
    assert prefs.mode(U(), 'deadlines') == 'off' and prefs.mode(U(), 'feedback') == 'instant' and prefs.mode(U(), 'team') == 'off'
