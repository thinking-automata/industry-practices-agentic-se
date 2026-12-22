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
    return bool(user.email and user.email_verified and (policy.get('reminders') or {}).get('email', True)
                and (user.email_prefs or {}).get('reminders', True) is not False)      # 2.9: the person can turn reminder email off


def notify(db, user, kind, key, text, link=None, email=True, email_text=None, title=None):
    """Record (and email) one reminder unless this exact one was already given. Returns True if new."""
    try:
        with db.begin_nested():
            db.add(Notification(course_id=cid(), user_id=user.id, kind=kind, key=key, text=text[:300], link=link,
                                channel='email' if (email and email_on() and _mailable(user)) else 'inapp'))
            db.flush()
    except IntegrityError:
        return False
    if email and email_on() and _mailable(user):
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
