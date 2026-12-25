"""2.8: Admin › Notify. An administrator writes one message for individuals, a role, a course (all or by role) or a team.
Every recipient gets their own email (never a shared To/Cc), through the worker, with an honest status per person:
queued -> sent | failed | skipped. Non-essential categories respect each person's email preferences; Account & access and
Urgent always go. Demo and preview accounts are never e-mailed (demo addresses are captured by the mailer)."""
from datetime import timedelta

from sqlalchemy import func, select

from .i18n import team_label
from .models import Course, CourseMember, Notice, NoticeRecipient, User, now

CATEGORIES = [('announcement', 'Announcement'), ('deadline', 'Deadline reminder'), ('account', 'Account & access'),
              ('policy', 'Policy update'), ('event', 'Event / industry visit'), ('urgent', 'Urgent')]
LABEL = dict(CATEGORIES)
ESSENTIAL = {'account', 'urgent'}
ROLES = [('student', 'Students'), ('faculty', 'Faculty'), ('ta', 'Teaching assistants'), ('admin', 'Administrators')]
MAX_RECIPIENTS = 2000
MAX_SENDS_PER_HOUR = 10


def wants(user, category):
    """False only when the person turned this non-essential category off."""
    if category in ESSENTIAL:
        return True
    from . import prefs                                  # 2.11.4: the person's choice for the matching category (Off = no email)
    return prefs.mode(user, prefs.NOTICE.get(category, 'announcements')) != 'off'


def _real(q):
    return q.where(User.active.is_(True), User.is_preview.is_(False))


def _unique(rows):
    seen, out = set(), []
    for u in rows:
        if u.id not in seen:
            seen.add(u.id)
            out.append(u)
    return out


def resolve(db, audience):
    """audience: {'mode': 'people'|'role'|'course'|'team', ...} -> (users, course_id or None, description)."""
    mode = audience.get('mode')
    if mode == 'people':
        keys = [k.strip().lower() for k in str(audience.get('people') or '').replace(',', '\n').splitlines() if k.strip()]
        users = list(db.scalars(_real(select(User)).where(func.lower(User.username).in_(keys) | func.lower(User.email).in_(keys))))
        return users, None, f'{len(users)} selected people'
    if mode == 'role':
        role = audience.get('role')
        if role not in dict(ROLES):
            raise ValueError('choose a role')
        if role == 'ta':
            q = select(User).join(CourseMember, CourseMember.user_id == User.id).where(CourseMember.role == 'ta', CourseMember.active.is_(True))
        else:
            q = select(User).where(User.roles.any(role))
        users = _unique(db.scalars(_real(q).where(User.demo_env_id.is_(None))))
        return users, None, f'all {dict(ROLES)[role].lower()} (every course)'
    if mode in ('course', 'team'):
        c = db.get(Course, int(audience.get('course_id') or 0))
        if c is None:
            raise ValueError('choose a course')
        q = select(User).join(CourseMember, CourseMember.user_id == User.id).where(CourseMember.course_id == c.id, CourseMember.active.is_(True))
        if mode == 'team':
            team = (audience.get('team') or '').strip()
            if not team:
                raise ValueError('choose a team')
            q = q.where(CourseMember.team == team)
            desc = f'{team_label(team)} in {c.code}'
        else:
            role = audience.get('course_role') or 'all'
            if role != 'all':
                q = q.where(CourseMember.role == role)
            desc = f'{c.code}: ' + ('everyone' if role == 'all' else dict(ROLES).get(role, role).lower())
        return _unique(db.scalars(_real(q))), c.id, desc
    raise ValueError('choose who receives it')


def sends_last_hour(db, user):
    return db.scalar(select(func.count()).select_from(Notice).where(Notice.created_by == user.id, Notice.status != 'draft',
                                                                    Notice.sent_at > now() - timedelta(hours=1))) or 0


def queue(db, notice, users):
    """One recipient row per person, with the reason when nobody will be e-mailed."""
    from . import mailer
    rows = []
    for u in users:
        st, err = 'queued', None
        if not u.email:
            st, err = 'skipped', 'no email address'
        elif u.demo_env_id or u.email.lower().endswith(mailer.DEMO_DOMAIN):
            st, err = 'skipped', 'demo account (never e-mailed)'
        elif not wants(u, notice.category):
            st, err = 'skipped', 'turned this category off'
        rows.append(NoticeRecipient(notice_id=notice.id, user_id=u.id, email=u.email, status=st, error=err))
    db.add_all(rows)
    notice.status, notice.sent_at = 'sending', now()
    return rows


def payload(notice, user=None, sender='Administrator'):
    from .web import now_local
    return {'category': notice.category, 'category_label': LABEL.get(notice.category, notice.category), 'title': notice.title,
            'body': notice.body, 'link': notice.link, 'link_label': notice.link_label, 'essential': notice.category in ESSENTIAL,
            'name': user.full_name if user else None, 'sender': sender, 'course_id': notice.course_id,
            'when': f'{now_local():%a %d %b %Y, %H:%M} (Asia/Dhaka)'}


def subject(notice):
    return f'{LABEL.get(notice.category, "Notice")}: {notice.title}'


def run(notice_id):
    """Worker job: send each queued recipient their own email and record the result."""
    from . import mailer
    from .db import SessionLocal
    db = SessionLocal()
    try:
        n = db.get(Notice, notice_id)
        if n is None:
            return 0
        author = db.get(User, n.created_by) if n.created_by else None
        sender = author.full_name if author else 'Administrator'
        sent = 0
        for r in db.scalars(select(NoticeRecipient).where(NoticeRecipient.notice_id == n.id, NoticeRecipient.status == 'queued')).all():
            u = db.get(User, r.user_id) if r.user_id else None
            try:
                res = mailer.send(r.email, subject(n), 'notice', **payload(n, u, sender))
                r.status, r.error = {'sent': ('sent', None), 'skipped': ('skipped', 'not on the mail allow-list'),
                                     'captured': ('skipped', 'demo address: captured, not sent')}.get(res, ('failed', f'unexpected result {res!r}'))
            except Exception as e:                    # one failure never stops the others
                r.status, r.error = 'failed', f'{type(e).__name__}: {e}'[:300]
            r.sent_at = now()
            sent += r.status == 'sent'
            db.commit()
        n.status = 'done'
        db.commit()
        return sent
    finally:
        db.close()


def counts(db, notice_id):
    rows = db.execute(select(NoticeRecipient.status, func.count()).where(NoticeRecipient.notice_id == notice_id)
                      .group_by(NoticeRecipient.status)).all()
    return {k: v for k, v in rows}
