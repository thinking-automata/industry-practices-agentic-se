"""2.11 (QW-1): "Message the students who…". The recipients come only from a named group the server works out itself
(never a list of ids from the browser): task:<id>:missing | task:<id>:ungraded | task:<id>:below:<pct> | quiz:<id>:missing |
quiz:<id>:below:<pct> | risk | noteam. Each student gets a private copy: an in-LMS notification and, if chosen, their own email
(never a group email). The same group may reach the same student at most once in 12 hours."""
import re
from datetime import timedelta

from sqlalchemy import select

from . import logic, teams
from .ctx import course_id as cid
from .models import Attempt, Course, Notification, Quiz, Submission, Task, User, now

WINDOW = timedelta(hours=12)


def _students(db):
    return [s for s in db.scalars(select(User).where(User.class_member(), User.active.is_(True)).order_by(User.full_name))]


def resolve(db, group):
    """(title, students, link, default text in Bangla with English key terms). ValueError for an unknown group."""
    m = re.fullmatch(r'(task|quiz):(\d+):(missing|ungraded|below)(?::(\d{1,3}))?|risk|noteam', group or '')
    if not m:
        raise ValueError('unknown group')
    if group == 'risk':
        rows = logic.at_risk(db, _students(db), now())
        return ('Students who may need help', [r['user'] for r in rows], '/student',
                'আপনার Course-এ কিছু কাজ পিছিয়ে আছে বলে মনে হচ্ছে। এই সপ্তাহে LMS-এ আপনার To-do দেখে নিন; সাহায্য লাগলে আমাকে জানান।')
    if group == 'noteam':
        return ('Students without a team', teams.classmates_without_team(db), '/student/team',
                'আপনি এখনো কোনো Team-এ যোগ দেননি। Team matrix থেকে একটি Team-এ খালি জায়গা বেছে নিন।')
    kind, oid, what, pct = m.group(1), int(m.group(2)), m.group(3), int(m.group(4) or 50)
    if kind == 'task':
        t = db.get(Task, oid)
        if t is None or t.course_id != cid():
            raise ValueError('unknown task')
        studs = logic.students_for_task(db, t)
        subs = {s.user_id: s for s in db.scalars(select(Submission).where(Submission.task_id == t.id))}
        if what == 'missing':
            sel = [s for s in studs if s.id not in subs or not subs[s.id].submitted_at]
            return (f'Not submitted: {t.title}', sel, f'/student/task/{t.id}',
                    f'আপনি এখনো **{t.title}** Submit করেননি।' + (' Deadline: ' + _dt(t.due_at) + '।' if t.due_at else '') + ' সমস্যা হলে আমাকে জানান।')
        if what == 'ungraded':
            sel = [s for s in studs if s.id in subs and subs[s.id].submitted_at and subs[s.id].graded_at is None]
            return (f'Submitted, not graded yet: {t.title}', sel, f'/student/task/{t.id}',
                    f'আপনার **{t.title}** পেয়েছি; Grading চলছে। Result release হলে জানানো হবে।')
        sel = [s for s in studs if s.id in subs and subs[s.id].grade is not None and t.max_points
               and 100 * float(logic.effective_grade(subs[s.id]) or 0) / float(t.max_points) < pct]
        return (f'Below {pct}%: {t.title}', sel, f'/student/task/{t.id}',
                f'**{t.title}**-এর Feedback দেখে নিন। পরের কাজে উন্নতির জন্য চাইলে আমার সাথে কথা বলুন।')
    q = db.get(Quiz, oid)
    if q is None or q.course_id != cid():
        raise ValueError('unknown quiz')
    studs = _students(db)
    best = {}
    for a in db.scalars(select(Attempt).where(Attempt.quiz_id == q.id, Attempt.status == 'submitted')):
        best[a.user_id] = max(best.get(a.user_id, -1), a.percent or 0)
    if what in ('missing', 'ungraded'):
        sel = [s for s in studs if s.id not in best]
        return (f'No attempt yet: {q.title}', sel, f'/student/quiz/{q.id}',
                f'আপনি এখনো **{q.title}** দেননি।' + (' Quiz বন্ধ হবে ' + _dt(q.closes_at) + '-এ।' if q.closes_at else ''))
    sel = [s for s in studs if s.id in best and best[s.id] < pct]
    return (f'Below {pct}%: {q.title}', sel, f'/student/quiz/{q.id}',
            f'**{q.title}**-এ আপনার Score {pct}%-এর নিচে। Practice set দিয়ে আবার চর্চা করুন; প্রশ্ন থাকলে Discussions-এ লিখুন।')


def _dt(d):
    from .web import fmt_dt
    return fmt_dt(d)


def recent(db, group, user_ids):
    """Students who already got a message from this group in the last 12 hours."""
    if not user_ids:
        return set()
    rows = db.scalars(select(Notification.user_id).where(Notification.course_id == cid(), Notification.kind == 'message',
                                                         Notification.key.like(f'{group}|%'), Notification.created_at > now() - WINDOW,
                                                         Notification.user_id.in_(user_ids)))
    return set(rows)


def may_send(user, db):
    """Faculty always; a teaching assistant only when the course allows it (course setting ta_may_message)."""
    roles = user.course_roles(cid())
    if 'faculty' in roles or user.has('admin'):
        return True
    c = db.get(Course, cid())
    return 'ta' in roles and bool((c.settings or {}).get('ta_may_message'))


def send(db, actor, group, text, email):
    """Returns (sent, skipped_recent). One notification per student; one email each when email is chosen and allowed."""
    from . import jobs, mailer, policy
    title, studs, link, _ = resolve(db, group)
    skip = recent(db, group, [s.id for s in studs])
    stamp = now().strftime('%Y%m%d%H%M%S')
    sent = []
    course = policy.get('course')
    from . import convos
    for s in studs:
        if s.id in skip:
            continue
        # 2.12.0 (Q-1): each private copy is also a conversation, so the student can answer in the same place
        c = convos.start(db, actor, cid(), s, title, text.replace('**', ''), source=group[:80], notify=False)
        db.add(Notification(course_id=cid(), user_id=s.id, kind='message', key=f'{group}|{stamp}', text=text.replace('**', '')[:300],
                            link=f'/messages/{c.id}', channel='email' if email else 'inapp'))
        sent.append(s)
        s._conv_path = f'/messages/{c.id}'
    db.flush()
    if email:
        for s in sent:
            from . import prefs
            if s.email and s.email_verified and prefs.mode(s, 'announcements') == 'instant':
                jobs.enqueue('app.tasks.send_email', s.email, f'Message from your teacher · {course.get("code")}', 'message',
                             {'name': s.full_name, 'text': text, 'sender': actor.full_name, 'path': getattr(s, '_conv_path', link), 'title': title,
                              'course_id': course.get('id')})
    return sent, [s for s in studs if s.id in skip]
