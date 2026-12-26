"""2.16.0: did the announcement's email reach every student? One row per student of the announcement's audience, from the email
log (each announcement email is logged with the tag ann:<id>): delivered, delivered to the demo inbox, failed (with the reason),
not sent (no address, or the student chose the daily digest or no email), or still queued."""
from sqlalchemy import select

from . import mailer, prefs
from .models import EmailLog, User

LABEL = {'sent': 'Delivered', 'demo': 'Delivered (demo inbox)', 'failed': 'Failed', 'no_email': 'No email address',
         'daily': 'Not emailed: daily digest chosen', 'off': 'Not emailed: email turned off', 'queued': 'Queued',
         'skipped': 'Not sent (address not allowed)', 'not_sent': 'Not emailed'}
DELIVERED = ('sent', 'demo')


def audience(db, a):
    q = select(User).where(User.with_role('student'), User.active.is_(True), User.is_preview.is_(False))
    if a.target == 'team':
        q = q.where(User.team == a.target_team)
    return list(db.scalars(q.order_by(User.full_name)))


def report(db, a):
    """(rows [(user, state, detail)], counts {state: n}, delivered, total) for an announcement."""
    logs = {}
    for e in db.scalars(select(EmailLog).where(EmailLog.template == f'ann:{a.id}').order_by(EmailLog.id)):
        logs[e.to.lower()] = e                                            # the latest attempt per address wins
    rows, counts = [], {}
    for u in audience(db, a):
        e = logs.get((u.email or '').lower())
        if e is not None:
            state = 'demo' if e.status == 'skipped' and e.error == mailer.DEMO_CAPTURED else e.status
            detail = e.error if state in ('failed', 'skipped') else ''
        elif not u.email:
            state, detail = 'no_email', ''
        elif prefs.mode(u, 'announcements') in ('daily', 'off'):
            state, detail = prefs.mode(u, 'announcements'), ''
        elif a.send_email and not a.emailed_at:
            state, detail = 'queued', ''
        else:
            state, detail = 'not_sent', ''
        rows.append((u, state, detail))
        counts[state] = counts.get(state, 0) + 1
    delivered = sum(counts.get(k, 0) for k in DELIVERED)
    return rows, counts, delivered, len(rows)
