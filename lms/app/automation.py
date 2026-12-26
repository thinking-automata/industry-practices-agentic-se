"""Routine reminders (2.2), so teachers do not chase students one by one.

Each reminder is stored once per (kind, key, user): running the job again never repeats it, and nothing is sent about work
that is already done. Reminders run only for courses that turned the 'reminders' feature on. They appear in the LMS (Home),
and go by email only when email is configured; the mailer's MAIL_ALLOWLIST (development: a test inbox only) still applies.
"""
import logging
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from . import config, forms as F, peer, policy, teams
from .ctx import course_id as cid
from .models import Notification, User, now

log = logging.getLogger('lms.automation')


def email_on():
    return config.email_configured() and policy.feature('reminders')


def _mailable(user):
    """2.4 (decision on reminders): reminder email goes only to a verified address; everyone still sees it in the LMS."""
    return bool(user.email and user.email_verified and (policy.get('reminders') or {}).get('email', True))


def _instant(user, kind):
    """2.11.4 (QW-4): email now only when this person's category is Instant (Daily goes into the 07:00 digest; Off: the bell only)."""
    from . import prefs
    return prefs.for_kind(user, kind) == 'instant'


def notify(db, user, kind, key, text, link=None, email=True, email_text=None, title=None):
    """Record (and email) one reminder unless this exact one was already given. Returns True if new."""
    try:
        with db.begin_nested():
            db.add(Notification(course_id=cid(), user_id=user.id, kind=kind, key=key, text=text[:300], link=link,
                                channel='email' if (email and email_on() and _mailable(user) and _instant(user, kind)) else 'inapp'))
            db.flush()
    except IntegrityError:
        return False
    if email and email_on() and _mailable(user) and _instant(user, kind):
        from . import jobs
        course = policy.get('course')
        # 2.8.1: the email says it in Bangla with English key terms; the LMS notification keeps its own text
        jobs.enqueue('app.tasks.send_email', user.email, f'Reminder: {(title or text)[:80]}', 'reminder',
                     {'title': title or 'Reminder', 'text': email_text or text, 'path': link,
                      'course': f'{course.get("code")} {course.get("name")}', 'course_id': course.get('id')})
    return True


def remind_unassigned(db, force=False):
    """Students without a team while formation is open. force (teacher button): once per day; automatic: once per deadline."""
    r = teams.rules(db)
    if teams.formation_state(r) != 'open':
        return 0
    d = teams.deadline(r)
    key = f'team:{now().date().isoformat()}' if force else f'team-deadline:{r.get("deadline") or "none"}'
    from .web import fmt_dt
    text = 'You are not in a team yet. Choose a free place in a team' + (f' before {fmt_dt(d)}' if d else '') + '.'
    bn = ('আপনি এখনো কোনো Team-এ নেই। Team matrix থেকে একটি Team-এ খালি জায়গা বেছে নিন।'
          + (f' Deadline: **{fmt_dt(d)}**।' if d else ''))
    return sum(notify(db, s, 'team', key, text, '/student/team', email_text=bn, title='Team formation') for s in teams.classmates_without_team(db))


def _dt(d):
    from .web import fmt_dt
    return fmt_dt(d)                         # course time, never UTC


def _days(cfg, key, default):
    """Days before a deadline; 0 switches that reminder off."""
    try:
        return int(cfg.get(key, default))
    except (TypeError, ValueError):
        return default


def run(db, t=None):
    """One pass for the current course (the worker calls this every few minutes). Returns how many reminders were new."""
    if not policy.feature('reminders'):
        return 0
    t = t or now()
    cfg = policy.get('reminders')
    n = 0
    r = teams.rules(db)
    d = teams.deadline(r)
    if policy.feature('teams') and d and _days(cfg, 'team_days', 2) > 0 and t < d <= t + timedelta(days=_days(cfg, 'team_days', 2)):
        n += remind_unassigned(db)
    if policy.feature('reflections') or policy.feature('templates'):
        studs = list(db.scalars(select(User).where(User.class_member(), User.active.is_(True))))
        for tpl in F.templates_for(db):
            for w in F.open_weeks(tpl):
                due = F.due_of(tpl, w)
                if not due or _days(cfg, 'reflection_days', 1) <= 0 or not (t < due <= t + timedelta(days=_days(cfg, 'reflection_days', 1))):
                    continue
                for s in studs:
                    team = teams.team_of(db, s.id)
                    if tpl.owner == 'team' and not team:
                        continue
                    resp = F.response(db, tpl, w, s, team)
                    if resp and resp.status == 'submitted':
                        continue
                    name = f'{tpl.title}' + (f' (Week {w})' if w else '')
                    who = 'আপনার Team এখনো' if tpl.owner == 'team' else 'আপনি এখনো'
                    did = 'Submit করেনি' if tpl.owner == 'team' else 'Submit করেননি'
                    n += notify(db, s, 'form', f'form:{tpl.id}:{w}', f'{tpl.title}' + (f' (week {w})' if w else '') +
                                f' is due {_dt(due)}.', f'/forms/{tpl.id}' + (f'?week={w}' if w else ''),
                                email_text=f'{who} **{name}** {did}। Deadline: **{_dt(due)}**।', title=name)
    if policy.feature('peer_feedback'):
        for f in peer.forms(db):
            if _days(cfg, 'feedback_days', 1) <= 0 or not (peer.is_open(f, t) and f.closes_at and f.closes_at <= t + timedelta(days=_days(cfg, 'feedback_days', 1))):
                continue
            for s, left in peer.completion(db, f)['missing']:
                n += notify(db, s, 'peer', f'peer:{f.id}', f'{f.title}: please give your feedback before {_dt(f.closes_at)}.', '/feedback',
                            email_text=f'**{f.title}**-এ আপনার Feedback এখনো দেওয়া হয়নি। Deadline: **{_dt(f.closes_at)}**।', title=f.title)
    n += deadlines(db, t, cfg)
    from . import officehours                              # 2.12.3 (Q-3): the day-before reminder for booked office hours
    n += officehours.remind(db, t)
    return n


def still_needed(db, n, user):
    """A reminder disappears from Home as soon as the work is done."""
    if n.kind == 'team_invite':
        from .models import TeamInvite
        try:
            inv = db.get(TeamInvite, int(n.key.split(':')[1]))
        except (ValueError, IndexError):
            return False
        return bool(inv and inv.status == 'pending')
    if n.kind == 'team_answer':
        return False                                    # information only: shown in the notification centre, not as a reminder
    if n.kind == 'team':
        return not teams.team_of(db, user.id) and policy.feature('teams')
    if n.kind == 'form':
        try:
            _, tid, w = n.key.split(':')
            tpl = db.get(F.FormTemplate, int(tid))
            r = F.response(db, tpl, int(w), user) if tpl and tpl.active else None
            return bool(tpl and tpl.active) and not (r and r.status == 'submitted')
        except (ValueError, F.FormError):
            return False
    if n.kind == 'peer':
        try:
            f = db.get(peer.PeerForm, int(n.key.split(':')[1]))
        except ValueError:
            return False
        return bool(f and peer.is_open(f)) and any(st != 'submitted' for f_, rows in peer.todo(db, user) if f_.id == f.id for _, _, st in rows)
    return True


def unread(db, user, limit=5):
    rows = list(db.scalars(select(Notification).where(Notification.course_id == cid(), Notification.user_id == user.id,
                                                      Notification.read_at.is_(None)).order_by(Notification.created_at.desc()).limit(20)))
    return [n for n in rows if still_needed(db, n, user)][:limit]


def deadlines(db, t, cfg):
    """2.11.4 (QW-3): assignment and quiz deadlines. task_due 48 h before (no submission yet); task_overdue 12 h after (still no
    submission, and the late policy still accepts work); quiz_open when a graded quiz opens and quiz_close 24 h before it closes
    (no submitted attempt). Once per student and item (the idempotent Notification), never in a past term."""
    from .models import Attempt, Quiz, Submission, Task
    from . import logic
    c = policy.get('course') or {}
    if c.get('read_only'):
        return 0
    on = {k: (cfg or {}).get(k, True) is not False for k in ('task_due', 'task_overdue', 'quiz_window')}
    n = 0
    if policy.feature('assignments') and (on['task_due'] or on['task_overdue']):
        for task in db.scalars(select(Task).where(Task.course_id == cid(), Task.active.is_(True), Task.due_at.is_not(None))):
            due = task.due_at
            soon = on['task_due'] and t < due <= t + timedelta(hours=48)
            late = on['task_overdue'] and due + timedelta(hours=12) <= t < due + timedelta(days=7) and task.late_policy in ('allow', 'penalty')
            if not (soon or late):
                continue
            done = set(db.scalars(select(Submission.user_id).where(Submission.task_id == task.id, Submission.submitted_at.is_not(None))))
            for s in logic.students_for_task(db, task):
                if s.id in done:
                    continue
                if soon:
                    n += notify(db, s, 'task_due', f'task_due:{task.id}', f'{task.title} is due {_dt(due)}.', f'/student/task/{task.id}',
                                email_text=f'আপনি এখনো **{task.title}** Submit করেননি। Deadline: **{_dt(due)}**।', title=task.title)
                if late:
                    pen = f' ({task.late_penalty}% off)' if task.late_policy == 'penalty' and task.late_penalty else ''
                    n += notify(db, s, 'task_overdue', f'task_overdue:{task.id}', f'{task.title} is overdue; late work is still accepted{pen}.',
                                f'/student/task/{task.id}',
                                email_text=f'**{task.title}**-এর Deadline পেরিয়ে গেছে, তবে এখনো Late submission নেওয়া হচ্ছে{pen}। Deadline ছিল **{_dt(due)}**।',
                                title=task.title)
    if policy.feature('quizzes') and on['quiz_window']:
        studs = None
        for q in db.scalars(select(Quiz).where(Quiz.course_id == cid(), Quiz.kind == 'graded', Quiz.present.is_(True), Quiz.locked.is_(False))):
            opening = q.opens_at and q.opens_at <= t < q.opens_at + timedelta(hours=24) and (not q.closes_at or t < q.closes_at)
            closing = q.closes_at and q.closes_at - timedelta(hours=24) <= t < q.closes_at
            if not (opening or closing):
                continue
            studs = studs if studs is not None else list(db.scalars(select(User).where(User.class_member(), User.active.is_(True))))
            took = set(db.scalars(select(Attempt.user_id).where(Attempt.quiz_id == q.id, Attempt.status == 'submitted')))
            from . import logic as _L
            applies = _L.quiz_filter(db)                 # 2.17.0: reminders only to the students the quiz is for
            for s in studs:
                if s.id in took or not applies(q, s.id):
                    continue
                if opening:
                    n += notify(db, s, 'quiz_open', f'quiz_open:{q.id}', f'{q.title} is open' + (f' until {_dt(q.closes_at)}.' if q.closes_at else '.'),
                                f'/student/quiz/{q.id}', email_text=f'**{q.title}** এখন খোলা' + (f'; বন্ধ হবে **{_dt(q.closes_at)}**-এ।' if q.closes_at else '।'),
                                title=q.title)
                if closing:
                    n += notify(db, s, 'quiz_close', f'quiz_close:{q.id}', f'{q.title} closes {_dt(q.closes_at)}.', f'/student/quiz/{q.id}',
                                email_text=f'আপনি এখনো **{q.title}** দেননি। Quiz বন্ধ হবে **{_dt(q.closes_at)}**-এ।', title=q.title)
    return n
