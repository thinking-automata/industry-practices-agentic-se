"""2.11.4 (QW-4): "My notifications": for each of five categories, Instant, Daily digest (one email at 07:00 Asia/Dhaka) or Off.
Account & access and Urgent notices are always instant. The in-LMS bell always shows everything; these choices only decide
email. Stored in users.email_prefs['modes']; older on/off choices (2.8–2.11) still count (off stays off)."""
from datetime import timedelta

from sqlalchemy import select

CATS = [('deadlines', 'Deadlines', 'সময়সীমা'), ('feedback', 'Feedback and replies', 'Feedback ও উত্তর'),
        ('announcements', 'Announcements', 'ঘোষণা'), ('discussions', 'Discussions', 'আলোচনা'), ('team', 'Team', 'Team')]
MODES = [('instant', 'Instant'), ('daily', 'Daily digest'), ('off', 'Off')]
DEFAULT = {'deadlines': 'daily', 'feedback': 'instant', 'announcements': 'instant', 'discussions': 'daily', 'team': 'daily'}
KIND = {'form': 'deadlines', 'peer': 'deadlines', 'task_due': 'deadlines', 'task_overdue': 'deadlines', 'quiz_open': 'deadlines',
        'quiz_close': 'deadlines', 'team': 'team', 'team_invite': 'team', 'team_answer': 'team', 'reply': 'feedback', 'dm': 'feedback', 'office_hour': 'deadlines', 'notice': 'feedback',
        'message': 'announcements', 'announcement': 'announcements', 'discussion': 'discussions'}
NOTICE = {'announcement': 'announcements', 'deadline': 'deadlines', 'policy': 'announcements', 'event': 'announcements'}
LEGACY = {'deadlines': ('reminders', 'deadline'), 'feedback': ('feedback',), 'announcements': ('announcement', 'policy', 'event'),
          'team': ('reminders',), 'discussions': ()}


def mode(user, category):
    p = (user.email_prefs or {}) if user is not None else {}
    m = (p.get('modes') or {}).get(category)
    if m in ('instant', 'daily', 'off'):
        return m
    if any(p.get(k) is False for k in LEGACY.get(category, ())):
        return 'off'
    return DEFAULT.get(category, 'instant')


def for_kind(user, kind):
    return mode(user, KIND.get(kind, 'feedback'))


def save(user, form_get):
    p = dict(user.email_prefs or {})
    p['modes'] = {k: (form_get(k) if form_get(k) in ('instant', 'daily', 'off') else mode(user, k)) for k, _, _ in CATS}
    user.email_prefs = p
    return p['modes']


def digest_items(db, user, since):
    """Notifications since `since` in this person's daily categories (newest first)."""
    from .models import Notification
    daily = {k for k, _, _ in CATS if mode(user, k) == 'daily'}
    if not daily:
        return []
    rows = db.scalars(select(Notification).where(Notification.user_id == user.id, Notification.created_at > since)
                      .order_by(Notification.created_at.desc()).limit(60))
    return [n for n in rows if KIND.get(n.kind, 'feedback') in daily]


def send_digests(db, t=None, log=print):
    """Once a day (07:00 Asia/Dhaka, called by the worker): one email per person whose daily categories had something. An
    empty digest is never sent. Returns how many were queued."""
    from . import config, jobs
    from .models import User, now
    t = t or now()
    if not config.email_configured():
        return 0
    n = 0
    for u in db.scalars(select(User).where(User.active.is_(True), User.email_verified.is_(True), User.demo_env_id.is_(None),
                                           User.is_preview.is_(False))):
        p = dict(u.email_prefs or {})
        last = p.get('_digest_at')
        from datetime import datetime
        since = datetime.fromisoformat(last) if last else t - timedelta(hours=24)
        items = digest_items(db, u, since)
        if not items:
            continue
        jobs.enqueue('app.tasks.send_email', u.email, f'আজকের সারসংক্ষেপ · Daily summary ({len(items)})', 'mydigest',
                     {'name': u.full_name, 'items': [{'text': x.text, 'link': x.link or '/notifications', 'kind': x.kind,
                                                      'cat': dict((k, l) for k, l, _ in CATS).get(KIND.get(x.kind, 'feedback'))} for x in items[:30]],
                      'more': max(0, len(items) - 30)})
        p['_digest_at'] = t.isoformat()
        u.email_prefs = p
        n += 1
    db.commit()
    log(f'personal daily digests queued: {n}')
    return n
