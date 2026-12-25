"""Passwords, sessions, CSRF, roles, login rate limits and the audit log."""
import hmac
import re
import secrets
import string
from datetime import timedelta

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import Depends, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import config
from .db import get_db
from .models import AuditLog, LoginFailure, User, now

_ph = PasswordHasher()
# a fixed hash to verify against when the username does not exist, so timing does not reveal valid usernames
_DUMMY_HASH = _ph.hash('not-a-real-password-' + secrets.token_hex(8))


def hash_password(pw):
    return _ph.hash(pw)


def verify_password(pw, hashed):
    try:
        return _ph.verify(hashed or _DUMMY_HASH, pw)
    except (VerificationError, InvalidHashError):
        return False


def random_password(n=14):
    """Readable but strong: letters and digits without look-alikes, grouped for copying."""
    alphabet = ''.join(c for c in string.ascii_letters + string.digits if c not in 'Il1O0o')
    raw = ''.join(secrets.choice(alphabet) for _ in range(n))
    return '-'.join(raw[i:i + 5] for i in range(0, n, 5))


_COMMON = None


def common_passwords():
    """2.12.14 (S12): the 10,000 most common passwords (SecLists), lower-case, loaded once."""
    global _COMMON
    if _COMMON is None:
        import os
        path = os.path.join(os.path.dirname(__file__), 'data', 'common-passwords.txt')
        try:
            with open(path, encoding='utf-8') as fh:
                _COMMON = frozenset(line.strip().lower() for line in fh if line.strip() and not line.startswith('#'))
        except OSError:
            _COMMON = frozenset()
        _COMMON = _COMMON | {'password123', '1234567890', 'qwertyuiop'}
    return _COMMON


def password_problem(pw, user=None):
    if len(pw) < 10:
        return 'Use at least 10 characters.'
    if len(pw) > 200:
        return 'Use at most 200 characters.'
    if pw.lower() in common_passwords() or len(set(pw)) < 5:
        return 'This password is too easy to guess: it is on the list of the most common passwords.'
    if user and pw.lower() in {(user.username or '').lower(), (user.student_id or '').lower(), (user.email or '').lower()}:
        return 'Do not use your username, email or student ID as your password.'
    return None


# ---------------- sessions ----------------

def _sid_hash(sid):
    import hashlib
    return hashlib.sha256(str(sid).encode()).hexdigest()


def login_session(request: Request, user: User, db: Session = None):
    """2.12.14 (S4): a new server-side session row; the cookie holds only its random id. Ends at logout, at 'sign out
    everywhere', when the account changes (session_version) and after SESSION_MAX_HOURS."""
    import time as _t
    from datetime import timedelta as _td
    from sqlalchemy.orm import object_session
    from .models import UserSession
    old = request.session.get('sid')
    request.session.clear()
    db = db or object_session(user)
    if old:
        db.query(UserSession).filter(UserSession.id == _sid_hash(old)).delete(synchronize_session=False)
    db.query(UserSession).filter(UserSession.user_id == user.id, UserSession.expires_at < now()).delete(synchronize_session=False)
    sid = secrets.token_urlsafe(32)
    db.add(UserSession(id=_sid_hash(sid), user_id=user.id, created_at=now(), expires_at=now() + _td(hours=config.SESSION_MAX_HOURS)))
    db.commit()
    request.session.update({'uid': user.id, 'sv': user.session_version, 'sid': sid, 'csrf': secrets.token_urlsafe(32), 'seen': int(_t.time())})


def end_sessions(db: Session, user: User):
    from .models import UserSession
    db.query(UserSession).filter(UserSession.user_id == user.id).delete(synchronize_session=False)


def logout_session(request: Request, db: Session = None):
    sid = request.session.get('sid')
    request.session.clear()
    if not sid:
        return
    from .models import UserSession
    own = db is None
    if own:
        from .db import SessionLocal
        db = SessionLocal()
    try:
        db.query(UserSession).filter(UserSession.id == _sid_hash(sid)).delete(synchronize_session=False)
        db.commit()
    finally:
        if own:
            db.close()


def csrf_token(request: Request):
    tok = request.session.get('csrf')
    if not tok:
        tok = secrets.token_urlsafe(32)
        request.session['csrf'] = tok
    return tok


def flash(request: Request, text, kind='ok'):
    request.session.setdefault('flash', [])
    request.session['flash'] = request.session['flash'] + [[kind, text]]


def pop_flash(request: Request):
    return request.session.pop('flash', [])


async def csrf_protect(request: Request):
    """Every state-changing request must carry the session's CSRF token in the form field `csrf`."""
    if request.method in ('GET', 'HEAD', 'OPTIONS'):
        return
    form = await request.form()
    sent = form.get('csrf') or request.headers.get('x-csrf-token') or ''
    expected = request.session.get('csrf') or ''
    if not expected or not isinstance(sent, str) or not hmac.compare_digest(sent, expected):
        raise HTTPException(403, 'Your form expired or was not sent from this site. Go back, reload the page and try again.')


class LoginRequired(Exception):
    pass


class PasswordChangeRequired(Exception):
    pass


class MfaSetupRequired(Exception):
    """2.12.15 (S22): an admin or faculty account without a second factor: only the enrolment page opens until it has one."""


MFA_SETUP_PATHS = ('/account/mfa', '/account/mfa/start', '/account/mfa/enable', '/account/password', '/logout')


class NoCourse(Exception):
    """The user has no course to work in yet: send them to My courses."""


def resolve_course(request: Request, db: Session, user: User):
    """The course this request works in: the one chosen in the session if the user may use it, else their first course."""
    from .models import Course, CourseMember, Term
    cid = request.session.get('course_id')
    if cid and db.get(Course, cid) and (user.has('admin') or db.query(CourseMember).filter_by(course_id=cid, user_id=user.id, active=True).count()):
        return cid
    rows = (db.query(Course).join(CourseMember, CourseMember.course_id == Course.id).join(Term, Term.id == Course.term_id)
            .filter(CourseMember.user_id == user.id, CourseMember.active.is_(True), Course.status != 'draft')
            .order_by(Term.position.desc(), Course.id).all())
    from .courses import PHASE_ORDER, course_phase
    rows.sort(key=lambda c: PHASE_ORDER[course_phase(c)])        # a current course first, then past, then upcoming
    cid = rows[0].id if rows else None
    if not cid and user.has('admin'):
        c = db.query(Course).order_by(Course.id).first()
        cid = c.id if c else None
    if cid:
        request.session['course_id'] = cid
    return cid


def switch_course(request: Request, db: Session, cid):
    request.session['course_id'] = cid
    request.state.course_id = cid
    u = getattr(request.state, 'user', None)
    if u is not None:
        u.__dict__.pop('_mcache', None)


def enter_course(db: Session, cid, need='staff'):
    """An object belongs to course `cid`: allow it if the user may act there (switching the current course), else 403.
    need: 'staff' (faculty or admin), 'grader' (faculty, TA or admin) or 'student'."""
    from . import ctx
    request = ctx.request()
    user = getattr(request.state, 'user', None) if request is not None else None
    if user is None:
        raise HTTPException(403)
    if need == 'grader' and request.method not in ('GET', 'HEAD') and not GRADING_POSTS.match(request.url.path):
        need = 'staff'                        # only marking is open to TAs; every other change needs faculty in THAT course
    if cid != ctx.course_id():
        roles = user.course_roles(cid)
        ok = user.has('admin') if need != 'student' else False
        ok = ok or (need == 'staff' and 'faculty' in roles) or (need == 'grader' and roles & {'faculty', 'ta'}) or (need == 'student' and 'student' in roles)
        if not ok:
            raise HTTPException(403, 'This belongs to a course you are not part of.')
        switch_course(request, db, cid)
        read_only_guard(request, db)          # the object's course decides whether it may change, not the course we came from


def current_user(request: Request, db: Session = Depends(get_db)):
    uid = request.session.get('uid')
    if not uid:
        return None
    user = db.get(User, uid)
    if not user or not user.active or user.session_version != request.session.get('sv'):
        request.session.clear()
        return None
    from .models import UserSession
    sid = request.session.get('sid')
    row = db.get(UserSession, _sid_hash(sid)) if sid else None
    if row is None or row.user_id != user.id or row.expires_at < now():     # S4: logged out, or past the absolute limit
        request.session.clear()
        return None
    import time as _t
    from . import policy
    idle = int(policy.get('access').get('session_minutes') or 720) * 60
    seen = request.session.get('seen') or 0
    if _t.time() - seen > idle:               # session timeout (admin setting): idle longer than this logs you out
        request.session.clear()
        return None
    if _t.time() - seen > 60:
        request.session['seen'] = int(_t.time())
    return user


def require_user(request: Request, user: User | None = Depends(current_user), db: Session = Depends(get_db)):
    if not user:
        raise LoginRequired()
    if user.must_change_password and request.url.path not in ('/account/password', '/logout'):
        raise PasswordChangeRequired()
    from . import mfa
    if mfa.required(user) and not user.mfa_enabled and request.url.path not in MFA_SETUP_PATHS:
        raise MfaSetupRequired()
    request.state.user = user
    request.state.course_id = resolve_course(request, db, user)
    return user


def _first_course_with(db: Session, user: User, roles):
    from .models import CourseMember
    row = db.query(CourseMember.course_id).filter(CourseMember.user_id == user.id, CourseMember.active.is_(True),
                                                  CourseMember.role.in_(roles)).order_by(CourseMember.course_id.desc()).first()
    return row[0] if row else None


def read_only_guard(request: Request, db: Session):
    """Courses of a past or archived term are read-only for everyone in the course portals: pages open, nothing changes."""
    if request.method in ('GET', 'HEAD'):
        return
    from .models import Course
    c = db.get(Course, request.state.course_id)
    if c is not None and c.read_only():
        # LMS-042: after the term, staff may still mark (and only mark) until the term's grading date
        if c.status != 'archived' and c.term.grading_open() and GRADING_POSTS.match(request.url.path):
            return
        g = c.term.grading_end() if c.term else None
        raise HTTPException(403, 'This course belongs to a past term and is read-only.'
                            + (f' Marking was open until {g:%d %B %Y}.' if g and c.status != 'archived' else ''))


def require_student(request: Request, user: User = Depends(require_user), db: Session = Depends(get_db)):
    """A student, or an admin viewing as a student: then the page shows that student, read-only."""
    if not request.state.course_id:
        raise NoCourse()
    if not user.has('student') and not request.session.get('view_as'):
        cid = _first_course_with(db, user, ('student',))      # a student in another course: work there
        if cid:
            switch_course(request, db, cid)
    read_only_guard(request, db)
    va = request.session.get('view_as')
    if va and user.has('admin'):
        if request.method not in ('GET', 'HEAD'):
            raise HTTPException(403, 'You are viewing as a student: this view is read-only. Stop viewing as the student first.')
        target = db.get(User, va)
        if not target or not target.is_student:
            request.session.pop('view_as', None)
            raise HTTPException(404)
        request.state.real_user = user
        request.state.user = target
        return target
    if not user.is_student:
        raise HTTPException(403, 'This page is for students.')
    return user


GRADING_POSTS = re.compile(r'^/teacher/(attempt/\d+/(grade|void|restore)|submission/\d+/grade|answer/\d+/ai|submission/\d+/ai(-feedback)?'
                           r'|forms/response/\d+/(ai-)?feedback|message|attendance(/\d+(/code)?)?|task/\d+/marks)$')     # 2.11: /teacher/message (course setting decides)      # 2.4 (QA04 D2): TAs give reflection feedback too


def require_staff(request: Request, user: User = Depends(require_user), db: Session = Depends(get_db)):
    """Faculty and admins. A TA (read-only grader) may read teacher pages and enter marks, nothing else."""
    if not request.state.course_id:
        if user.has('admin'):
            raise NoCourse()
        raise HTTPException(403, 'This page is for teachers.')
    if not user.is_grader:
        cid = _first_course_with(db, user, ('faculty', 'ta'))   # a teacher in another course: work there
        if cid:
            switch_course(request, db, cid)
    read_only_guard(request, db)
    if user.is_staff:
        return user
    if user.has('ta') and (request.method in ('GET', 'HEAD') or GRADING_POSTS.match(request.url.path)):
        return user
    raise HTTPException(403, 'This page is for teachers.')


def reauth_ok(user: User, password: str):
    """2.12.14 (S14): a password typed again (dangerous actions, password change): at most LOGIN_MAX_PER_USER wrong tries per
    window for this account; after that even the right password waits for the window to pass."""
    from .db import SessionLocal
    with SessionLocal() as db:
        if tries_blocked(db, 'reauth', str(user.id)):
            return False, 'Too many wrong passwords. Wait 15 minutes and try again.'
        if verify_password(password or '', user.password_hash):
            return True, None
        count_try(db, 'reauth', str(user.id))
    return False, 'Your password is not right.'


def check_danger(user: User, password: str, typed: str, expected: str, code: str = None):
    """Dangerous admin actions need the admin's password again, a typed confirmation and (2.12.15, S22) a fresh code from
    the authenticator when the admin has a second factor. Returns an error text or None."""
    ok, err = reauth_ok(user, password)
    if not ok:
        return err
    if user.mfa_enabled:
        from . import mfa
        if not mfa.verify(user, code):
            from .db import SessionLocal
            with SessionLocal() as s:
                count_try(s, 'reauth', str(user.id))
            return 'The code from your authenticator app is not right (or was already used). Wait for the next code and try again.'
    if (typed or '').strip() != expected:
        return f'Type exactly: {expected}'
    return None


def require_admin(user: User = Depends(require_user)):
    if not user.has('admin'):
        raise HTTPException(403, 'This page is for the course admin.')
    return user


# ---------------- login rate limit ----------------

def client_ip(request: Request):
    return (request.client.host if request.client else '') or '?'


def login_wait(db: Session, username: str, ip: str):
    """2.12.14 (S3): seconds before the next login try may run (0: go now). One address: a hard limit per window. One
    username: no lockout (anyone could lock anyone out); after LOGIN_MAX_PER_USER failures each further try waits longer,
    5 s, 10 s, 20 s ... up to LOGIN_DELAY_MAX, so guessing stays slow while the owner can still log in."""
    import math
    since = now() - timedelta(minutes=config.LOGIN_WINDOW_MIN)
    by_ip = db.scalar(select(func.count()).select_from(LoginFailure).where(LoginFailure.ip == ip, LoginFailure.at > since))
    if by_ip >= config.LOGIN_MAX_PER_IP:
        return config.LOGIN_WINDOW_MIN * 60
    n, last = db.execute(select(func.count(), func.max(LoginFailure.at)).where(LoginFailure.username == username.lower(), LoginFailure.at > since)).one()
    if n < config.LOGIN_MAX_PER_USER or last is None:
        return 0
    delay = min(config.LOGIN_DELAY_MAX, config.LOGIN_DELAY_BASE * 2 ** (n - config.LOGIN_MAX_PER_USER))
    return max(0, math.ceil(delay - (now() - last).total_seconds()))


def login_blocked(db: Session, username: str, ip: str):
    return login_wait(db, username, ip) > 0


def tries_blocked(db: Session, kind: str, ip: str, limit=None):
    """2.12.14 (S3): sign-up and forgot-password tries per address, in their own namespace (never mixed with logins)."""
    key = f'{kind}:{ip}'[:64]
    since = now() - timedelta(minutes=config.LOGIN_WINDOW_MIN)
    n = db.scalar(select(func.count()).select_from(LoginFailure).where(LoginFailure.username == key, LoginFailure.ip == key, LoginFailure.at > since))
    return n >= (limit or config.LOGIN_MAX_PER_USER)


def count_try(db: Session, kind: str, ip: str):
    key = f'{kind}:{ip}'[:64]
    record_login_failure(db, key, key)


def record_login_failure(db: Session, username: str, ip: str):
    db.add(LoginFailure(username=username.lower()[:200], ip=ip[:64]))
    # keep the table small
    db.query(LoginFailure).filter(LoginFailure.at < now() - timedelta(days=1)).delete()
    db.commit()


def clear_login_failures(db: Session, username: str):
    db.query(LoginFailure).filter(LoginFailure.username == username.lower()).delete()


# ---------------- audit ----------------

def audit(db: Session, request: Request | None, actor: User | None, action: str, target: str = None, **detail):
    from . import ctx
    db.add(AuditLog(actor_id=actor.id if actor else None, action=action, target=target, course_id=ctx.course_id(),
                    detail=detail or None, ip=client_ip(request) if request else 'cli'))


# ---------------- email addresses and one-time links ----------------

def email_allowed(email):
    """Usernames are email addresses at the allowed domains (admin setting; default gmail.com, orangebd.com, mbstu.ac.bd and subdomains)."""
    from . import policy
    return policy.email_allowed(email)


def _old_email_allowed(email):
    import re as _re
    from . import config as _c
    email = (email or '').strip().lower()
    m = _re.fullmatch(r'[a-z0-9._%+-]+@([a-z0-9-]+(?:\.[a-z0-9-]+)+)', email)
    if not m:
        return False
    dom = m.group(1)
    return dom in ('gmail.com', 'orangebd.com') or dom == 'mbstu.ac.bd' or dom.endswith('.mbstu.ac.bd')


def new_token(db: Session, user: User, purpose, minutes, payload=None):
    import hashlib
    from datetime import timedelta as _td
    from .models import EmailToken
    raw = secrets.token_urlsafe(32)
    db.add(EmailToken(user_id=user.id, purpose=purpose, token_hash=hashlib.sha256(raw.encode()).hexdigest(),
                      payload=payload, expires_at=now() + _td(minutes=minutes)))
    return raw


def use_token(db: Session, raw, purpose, consume=True):
    import hashlib
    from .models import EmailToken
    if not raw or len(raw) > 100:
        return None
    tok = db.scalar(select(EmailToken).where(EmailToken.token_hash == hashlib.sha256(raw.encode()).hexdigest(), EmailToken.purpose == purpose))
    if not tok or tok.used_at or tok.expires_at < now():
        return None
    if consume:
        tok.used_at = now()
    return tok


def mail_rate_ok(db: Session, user: User, per_hour, purposes=None):
    """2.12.14 (S1): counted per kind of link, so sign-up mails cannot use up an account's password-reset mails."""
    from datetime import timedelta as _td
    from .models import EmailToken
    q = select(func.count()).select_from(EmailToken).where(EmailToken.user_id == user.id, EmailToken.created_at > now() - _td(hours=1))
    if purposes:
        q = q.where(EmailToken.purpose.in_(purposes))
    return db.scalar(q) < per_hour
