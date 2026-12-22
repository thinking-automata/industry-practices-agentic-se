"""2.12.0 (Q-1): private course messages ("Ask your teacher") between one student and the course's teaching team."""
from datetime import timedelta

from sqlalchemy import select

from app import convos
from app.models import AuditLog, Conversation, ConversationMessage, Notification, Task, now
from conftest import make_user


def _mail(monkeypatch):
    sent = []
    monkeypatch.setattr('app.jobs.enqueue', lambda *a, **k: sent.append(a))
    return sent


def _verified(db, *users):
    for u in users:
        u.email_verified = True
    db.commit()


def test_only_the_student_and_course_staff_can_open_a_conversation(content, login, monkeypatch):
    _mail(monkeypatch)
    stu, other = make_user(content, 'stu'), make_user(content, 'other')
    make_user(content, 'teach', role='faculty')
    make_user(content, 'helper', role='ta')
    s = login('stu')
    r = s.post('/messages/new', {'subject': 'Gate 1 format', 'body': 'Is a PDF fine for Gate 1?'})
    assert r.status_code == 303
    c = content.scalar(select(Conversation).where(Conversation.student_id == stu.id))
    assert c.state == 'open' and c.waiting_since is not None
    assert 'Is a PDF fine for Gate 1?' in s.get(f'/messages/{c.id}').text
    assert login('other').get(f'/messages/{c.id}').status_code == 404                     # AC1: another student
    assert login('other').post(f'/messages/{c.id}', {'body': 'hi'}).status_code == 404
    assert 'Is a PDF fine' in login('teach').get(f'/messages/{c.id}').text                # faculty
    assert 'Is a PDF fine' in login('helper').get(f'/messages/{c.id}').text               # TA reads and replies
    login('helper').post(f'/messages/{c.id}', {'body': 'Yes, a PDF is fine.'})
    content.expire_all()
    assert content.get(Conversation, c.id).state == 'answered'


def test_staff_queue_shows_unanswered_with_age_and_expected_reply_time(content, login, monkeypatch):
    _mail(monkeypatch)
    stu = make_user(content, 'stu')
    make_user(content, 'teach', role='faculty')
    s = login('stu')
    assert 'within 2 working days' in s.get('/messages/new').text                          # AC3: default shown to students
    s.post('/messages/new', {'subject': 'Late join', 'body': 'I joined late; what should I do first?'})
    c = content.scalar(select(Conversation).where(Conversation.student_id == stu.id))
    c.waiting_since = now() - timedelta(days=6)
    content.commit()
    te = login('teach')
    page = te.get('/teacher/messages').text
    assert 'Late join' in page and '6 d' in page and 'over 2 working days' in page           # AC2: queue with age
    assert 'student message waits for your answer' in te.get('/teacher').text
    te.post('/teacher/course/features', {'reply_days': '3', 'disc_anonymous': '1'})        # AC3: a course setting
    assert 'within 3 working days' in s.get('/messages/new').text
    te.post(f'/messages/{c.id}', {'body': 'Start with week 1 materials.'})
    assert 'Late join' not in te.get('/teacher/messages').text                               # answered: off the queue
    assert 'Late join' in te.get('/teacher/messages?show=answered').text


def test_notices_follow_my_notification_choices(content, login, monkeypatch):
    sent = _mail(monkeypatch)
    stu = make_user(content, 'stu')
    teach = make_user(content, 'teach', role='faculty')
    _verified(content, stu, teach)
    s = login('stu')
    s.post('/messages/new', {'subject': 'Quiz 1', 'body': 'My attempt did not save.'})
    c = content.scalar(select(Conversation).where(Conversation.student_id == stu.id))
    assert [a[1] for a in sent] == ['teach@example.edu'] and sent[0][3] == 'dm'             # AC4: instant email to staff
    assert content.scalar(select(Notification).where(Notification.user_id == teach.id, Notification.kind == 'dm'))
    sent.clear()
    stu.email_prefs = {'modes': {'feedback': 'off'}}
    content.commit()
    login('teach').post(f'/messages/{c.id}', {'body': 'I restored it.'})
    assert sent == []                                                                         # student chose Off: bell only
    assert content.scalar(select(Notification).where(Notification.user_id == stu.id, Notification.kind == 'dm'))
    assert 'student@' not in str(sent)


def test_close_reopen_and_every_access_is_audited(content, login, monkeypatch):
    _mail(monkeypatch)
    stu = make_user(content, 'stu')
    make_user(content, 'teach', role='faculty')
    s = login('stu')
    s.post('/messages/new', {'body': 'Where is the week 2 reading?'})
    c = content.scalar(select(Conversation).where(Conversation.student_id == stu.id))
    assert c.subject == 'Where is the week 2 reading?'
    s.post(f'/messages/{c.id}/state', {'action': 'close'})
    content.expire_all()
    assert content.get(Conversation, c.id).state == 'closed'
    s.post(f'/messages/{c.id}', {'body': 'Sorry, one more thing.'})                          # writing again reopens
    content.expire_all()
    assert content.get(Conversation, c.id).state == 'open'
    login('teach').get(f'/messages/{c.id}')
    acts = set(content.scalars(select(AuditLog.action).where(AuditLog.target == f'conversation:{c.id}')))
    assert {'message_start', 'message_close', 'message_post', 'message_view'} <= acts         # AC6


def test_question_about_a_task_and_daily_limit(content, login, monkeypatch):
    _mail(monkeypatch)
    stu = make_user(content, 'stu')
    t = Task(course_id=1, title='Gate 1', description='x', max_points=10)
    content.add(t)
    content.commit()
    s = login('stu')
    assert f'/messages/new?about=task:{t.id}' in s.get(f'/student/task/{t.id}').text
    s.post('/messages/new', {'about': f'task:{t.id}', 'body': 'Can I use a diagram?'})
    c = content.scalar(select(Conversation).where(Conversation.student_id == stu.id))
    assert (c.about_kind, c.about_id, c.subject) == ('task', t.id, 'Gate 1')
    assert s.post('/messages/new', {'about': 'task:999999', 'body': 'x'}).status_code == 404   # not one of my items
    for i in range(convos.MAX_NEW_PER_DAY - 1):
        s.post('/messages/new', {'body': f'q{i}'})
    s.post('/messages/new', {'body': 'one too many'})
    assert content.scalar(select(ConversationMessage).where(ConversationMessage.body == 'one too many')) is None


def test_teacher_outreach_opens_a_thread_the_student_can_answer(content, login, monkeypatch):
    _mail(monkeypatch)
    stu = make_user(content, 'stu')
    make_user(content, 'teach', role='faculty')
    t = Task(course_id=1, title='Gate 1', description='x', max_points=10, due_at=now() + timedelta(days=2))
    content.add(t)
    content.commit()
    login('teach').post('/teacher/message', {'group': f'task:{t.id}:missing', 'text': 'Please submit Gate 1.', 'channel': 'inapp'})
    c = content.scalar(select(Conversation).where(Conversation.student_id == stu.id))
    assert c is not None and c.state == 'answered' and c.source == f'task:{t.id}:missing'
    n = content.scalar(select(Notification).where(Notification.user_id == stu.id, Notification.kind == 'message'))
    assert n.link == f'/messages/{c.id}'
    login('stu').post(f'/messages/{c.id}', {'body': 'Submitting tonight.'})
    content.expire_all()
    assert content.get(Conversation, c.id).state == 'open'


def test_an_administrator_can_read_for_oversight(content, login, monkeypatch):
    _mail(monkeypatch)
    stu = make_user(content, 'stu')
    make_user(content, 'boss', role='admin')
    login('stu').post('/messages/new', {'body': 'Hello'})
    c = content.scalar(select(Conversation).where(Conversation.student_id == stu.id))
    a = login('boss')
    assert 'Hello' in a.get(f'/messages/{c.id}').text
    assert content.scalar(select(AuditLog).where(AuditLog.action == 'message_view', AuditLog.target == f'conversation:{c.id}'))
