"""2.12.0 (Q-1): private course messages ("Ask your teacher").

A conversation is between ONE student and the course's teaching team (faculty and TAs; admins may read). It can be about one
item (a task, a quiz or a week). States: open (the student is waiting), answered (staff wrote last), closed. Either side may
close it; a new message reopens it. Teachers may also start one with a student (QW-1 "Message the students who…" does, so the
student can answer in the same place). There are no student-to-student messages, no group chat and no attachments.

Every open, post, close and reopen is written to the audit log by the routes. The course setting messages.reply_days (working
days; Friday and Saturday are the weekend) is the reply time students are told to expect."""
from datetime import timedelta

from sqlalchemy import func, select

from . import settings
from .models import Conversation, ConversationMessage, CourseMember, Notification, Quiz, Task, User, now

STATES = ('open', 'answered', 'closed')
KINDS = ('task', 'quiz', 'week')
WEEKEND = (4, 5)                      # Friday, Saturday (Bangladesh)
MAX_NEW_PER_DAY = 10                  # a student may start at most this many conversations in 24 hours
MAX_BODY = 5000


def reply_days(db):
    try:
        return max(0, min(10, int((settings.get(db, 'messages') or {}).get('reply_days', 2))))
    except (TypeError, ValueError):
        return 2


def add_working_days(t, days):
    d = t
    left = days
    while left > 0:
        d += timedelta(days=1)
        if d.weekday() not in WEEKEND:
            left -= 1
    return d


def overdue(db, c, t=None):
    """True when an open conversation has waited longer than the course's expected reply time."""
    if c.state != 'open' or c.waiting_since is None:
        return False
    days = reply_days(db)
    return days > 0 and (t or now()) > add_working_days(c.waiting_since, days)


def age(c, t=None):
    """'3 h', '2 d 4 h' since the student started waiting."""
    if c.waiting_since is None:
        return ''
    s = int(((t or now()) - c.waiting_since).total_seconds())
    d, h, m = s // 86400, (s % 86400) // 3600, (s % 3600) // 60
    return f'{d} d {h} h' if d else (f'{h} h' if h else f'{max(m, 1)} min')


def is_staff_of(db, user, course_id):
    if user.has('admin'):
        return True
    return bool(db.scalar(select(CourseMember.id).where(CourseMember.user_id == user.id, CourseMember.course_id == course_id,
                                                        CourseMember.role.in_(('faculty', 'ta')), CourseMember.active.is_(True))))


def is_student_of(db, user_id, course_id):
    return bool(db.scalar(select(CourseMember.id).where(CourseMember.user_id == user_id, CourseMember.course_id == course_id,
                                                        CourseMember.role == 'student', CourseMember.active.is_(True))))


def can_write(db, user, course_id, student_id):
    """2.12.14 (S15): a student writes only while still in the course; staff only while staff of it (admins always)."""
    if user.id == student_id:
        return is_student_of(db, user.id, course_id)
    return is_staff_of(db, user, course_id)


def can_open(db, user, c):
    """Only the student and the course's staff (and administrators)."""
    return c is not None and (user.id == c.student_id or is_staff_of(db, user, c.course_id))


def about_choices(db, user, course_id):
    """What a student may link a question to: their visible tasks and quizzes and the course weeks."""
    from . import logic, policy
    tasks = [t for t in logic.tasks_for(db, user) if not t.week or policy.week_open(t.week)]
    quizzes = [q for q in db.scalars(select(Quiz).where(Quiz.course_id == course_id, Quiz.present.is_(True)).order_by(Quiz.week, Quiz.key))
               if policy.week_open(q.week)]
    weeks = int((settings.get(db, 'calendar') or {}).get('weeks') or 14)
    return ([('task', t.id, t.title) for t in tasks] + [('quiz', q.id, q.title) for q in quizzes]
            + [('week', w, f'Week {w}') for w in range(1, weeks + 1)])


def resolve_about(db, user, course_id, value):
    """'task:12' -> ('task', 12, 'Gate 1'); None when empty; ValueError when it is not one of the student's choices."""
    if not value:
        return None
    kind, _, oid = value.partition(':')
    if kind not in KINDS or not oid.isdigit():
        raise ValueError('unknown item')
    for k, i, label in about_choices(db, user, course_id):
        if k == kind and i == int(oid):
            return k, i, label
    raise ValueError('unknown item')


def about_link(c, staff):
    if c.about_kind == 'task':
        return f'/teacher/task/{c.about_id}' if staff else f'/student/task/{c.about_id}'
    if c.about_kind == 'quiz':
        return f'/teacher/quiz/{c.about_id}' if staff else f'/student/quiz/{c.about_id}'
    if c.about_kind == 'week':
        return f'/student/week/{c.about_id}' if not staff else None
    return None


def messages(db, c):
    return list(db.scalars(select(ConversationMessage).where(ConversationMessage.conversation_id == c.id).order_by(ConversationMessage.id)))


def mark_seen(db, user, c):
    staff_side = user.id != c.student_id
    for m in messages(db, c):
        from_student = m.author_id == c.student_id
        if from_student == staff_side and m.seen_at is None:
            m.seen_at = now()


def started_today(db, student_id, course_id):
    return db.scalar(select(func.count()).select_from(Conversation).where(
        Conversation.student_id == student_id, Conversation.course_id == course_id, Conversation.started_by == student_id,
        Conversation.created_at > now() - timedelta(hours=24))) or 0


def staff_of(db, course_id):
    return list(db.scalars(select(User).join(CourseMember, CourseMember.user_id == User.id).where(
        CourseMember.course_id == course_id, CourseMember.role.in_(('faculty', 'ta')), CourseMember.active.is_(True),
        User.active.is_(True), User.is_preview.is_(False)).order_by(User.id)))


def start(db, actor, course_id, student, subject, body, about=None, source=None, notify=True, email=True):
    """A new conversation with its first message. Returns the conversation."""
    t = now()
    from_student = actor.id == student.id
    c = Conversation(course_id=course_id, student_id=student.id, subject=subject.strip()[:200] or 'Question', started_by=actor.id,
                     about_kind=about[0] if about else None, about_id=about[1] if about else None,
                     about_label=about[2][:200] if about else None, source=source, created_at=t, last_at=t,
                     state='open' if from_student else 'answered', waiting_since=t if from_student else None)
    db.add(c)
    db.flush()
    _add(db, actor, c, body, notify=notify, email=email)
    return c


def post(db, actor, c, body):
    return _add(db, actor, c, body)


def _add(db, actor, c, body, notify=True, email=True):
    t = now()
    m = ConversationMessage(conversation_id=c.id, author_id=actor.id, body=body.strip()[:MAX_BODY], created_at=t)
    db.add(m)
    from_student = actor.id == c.student_id
    if from_student:
        if c.state != 'open':
            c.waiting_since = t
        c.state = 'open'
    else:
        c.state, c.waiting_since = 'answered', None
    c.last_at, c.closed_at = t, None
    db.flush()
    if notify:
        _notify(db, actor, c, m, from_student, email)
    return m


def set_state(db, actor, c, closed):
    if closed:
        c.state, c.closed_at, c.waiting_since = 'closed', now(), None
    else:
        last = db.scalar(select(ConversationMessage).where(ConversationMessage.conversation_id == c.id).order_by(ConversationMessage.id.desc()).limit(1))
        from_student = last is not None and last.author_id == c.student_id
        c.state, c.closed_at = ('open' if from_student else 'answered'), None
        c.waiting_since = (last.created_at if from_student else None)


def _notify(db, actor, c, m, from_student, email):
    """The other side gets a bell notice; e-mail follows each person's "Feedback and replies" choice (QW-4)."""
    from . import jobs, prefs
    path = f'/messages/{c.id}'
    targets = staff_of(db, c.course_id) if from_student else [db.get(User, c.student_id)]
    who = actor.full_name
    for u in targets:
        if u is None or u.id == actor.id:
            continue
        db.add(Notification(course_id=c.course_id, user_id=u.id, kind='dm', key=f'{c.id}:{m.id}',
                            text=(f'{who} asked: {c.subject}' if from_student else f'Your teacher replied: {c.subject}')[:300],
                            link=path, channel='email' if email else 'inapp'))
        if email and u.email and u.email_verified and not u.is_preview and prefs.mode(u, 'feedback') == 'instant':
            jobs.enqueue('app.tasks.send_email', u.email, f'{"Question" if from_student else "Reply"}: {c.subject}'[:120], 'dm',
                         {'name': u.full_name, 'who': who, 'subject': c.subject, 'text': m.body[:2000], 'path': path,
                          'course_id': c.course_id, 'from_student': from_student,
                          'reply_days': reply_days(db) if from_student else None})


def for_student(db, user, course_id):
    return list(db.scalars(select(Conversation).where(Conversation.student_id == user.id, Conversation.course_id == course_id)
                           .order_by(Conversation.last_at.desc())))


def queue(db, course_id, state='open'):
    """Staff view. 'open' = unanswered, oldest waiting first."""
    q = select(Conversation).where(Conversation.course_id == course_id)
    if state in STATES:
        q = q.where(Conversation.state == state)
    if state == 'open':
        q = q.order_by(Conversation.waiting_since.asc().nulls_last(), Conversation.id)
    else:
        q = q.order_by(Conversation.last_at.desc())
    return list(db.scalars(q.limit(500)))


def counts(db, course_id):
    rows = db.execute(select(Conversation.state, func.count()).where(Conversation.course_id == course_id).group_by(Conversation.state))
    return {k: v for k, v in rows}


def unread_for_student(db, user, course_id):
    """Conversations with a staff message the student has not opened yet."""
    return db.scalar(select(func.count(func.distinct(ConversationMessage.conversation_id))).join(
        Conversation, Conversation.id == ConversationMessage.conversation_id).where(
        Conversation.student_id == user.id, Conversation.course_id == course_id, ConversationMessage.author_id != user.id,
        ConversationMessage.seen_at.is_(None))) or 0


def archive_rows(db, course_id):
    """For the rollover archive: one row per message."""
    out = [['conversation', 'student', 'subject', 'about', 'state', 'at', 'author', 'text']]
    for c in db.scalars(select(Conversation).where(Conversation.course_id == course_id).order_by(Conversation.id)):
        for m in messages(db, c):
            out.append([c.id, c.student.username if c.student else '', c.subject, c.about_label or '', c.state, m.created_at,
                        m.author.username if m.author else '', m.body])
    return out
