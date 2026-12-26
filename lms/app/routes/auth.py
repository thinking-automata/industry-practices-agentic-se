from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from .. import mailer
from ..db import get_db
from ..models import User, now
from ..security import (audit, clear_login_failures, end_sessions, reauth_ok, client_ip, count_try, csrf_protect, current_user, flash, hash_password, login_session,
                        login_wait, logout_session, password_problem, record_login_failure, require_user, tries_blocked, verify_password)
from ..web import render

router = APIRouter(dependencies=[Depends(csrf_protect)])


def home_for(user):
    """One course: straight into it (as before 2.0). Several courses, none, or an admin: My courses."""
    from sqlalchemy.orm import object_session
    from .. import courses
    ms = courses.memberships(object_session(user), user) if object_session(user) else []
    cids = {m.course_id for m in ms}
    if 'demo_admin' in (user.roles or []):
        return '/demo/admin'
    if user.has('admin'):
        return '/admin'                 # 2.3: administrators start on the operations overview (My courses is one click away)
    if len(cids) == 1:
        return '/teacher' if {m.role for m in ms} & {'faculty', 'ta'} else '/student'
    return '/courses'


def safe_next(nxt):
    return nxt if nxt and nxt.startswith('/') and not nxt.startswith('//') and '\\' not in nxt else None


@router.get('/')
def index(user=Depends(current_user)):
    return RedirectResponse(home_for(user) if user else '/login', status_code=303)


@router.get('/login')
def login_page(request: Request, next: str = '', user=Depends(current_user)):
    if user:
        return RedirectResponse(home_for(user), status_code=303)
    return render(request, 'login.html', next=safe_next(next) or '')


@router.post('/login')
def login(request: Request, username: str = Form(''), password: str = Form(''), next: str = Form(''), db: Session = Depends(get_db)):
    username = username.strip()[:200]
    ip = client_ip(request)
    wait = login_wait(db, username, ip)
    if wait:
        audit(db, request, None, 'login_throttled', None, username=username[:120], wait=wait)
        db.commit()
        return render(request, 'login.html', status_code=429, next=next, username=username,
                      error=f'Too many failed tries. Wait {wait} seconds and try again, or use "Forgot password".' if wait <= 120
                      else 'Too many failed tries from this network. Wait 15 minutes.')
    user = db.scalar(select(User).where(or_(func.lower(User.username) == username.lower(), func.lower(User.email) == username.lower())))
    ok = verify_password(password, user.password_hash if user else None) and not (user and user.demo_env_id)   # demo personas: Demo Centre only
    if not user or not ok or not user.active:
        record_login_failure(db, username, ip)
        audit(db, request, None, 'login_failed', f'user:{user.id}' if user else None, username=username[:120])   # S21
        db.commit()
        if user and ok and user.approval == 'pending':
            msg = 'Your account waits for a teacher to approve it.' if user.email_verified else 'Confirm your email first: open the link we sent you.'
        else:
            msg = 'Wrong username or password.' if not user or not ok else 'This account is not active. Ask your teacher.'
        return render(request, 'login.html', status_code=401, next=next, username=username, error=msg)
    clear_login_failures(db, username)
    if user.mfa_enabled and not user.demo_env_id:
        # 2.12.15 (S22): the password was right; the account is NOT signed in until the second step (no uid in the session)
        import secrets as _s
        import time as _t
        request.session.clear()
        request.session.update({'mfa_pending': {'uid': user.id, 'sv': user.session_version, 'at': int(_t.time()), 'next': safe_next(next) or ''},
                                'csrf': _s.token_urlsafe(32)})
        audit(db, request, user, 'login_password_ok', f'user:{user.id}')
        db.commit()
        return RedirectResponse('/login/mfa', status_code=303)
    finish_login(request, db, user)
    if user.must_change_password:
        return RedirectResponse('/account/password', status_code=303)
    return RedirectResponse(safe_next(next) or home_for(user), status_code=303)


def finish_login(request, db, user, **detail):
    user.prev_login_at, user.last_login_at = user.last_login_at, now()
    audit(db, request, user, 'login', **detail)
    db.commit()
    login_session(request, user)


@router.post('/logout')
def logout(request: Request, db: Session = Depends(get_db)):
    uid = request.session.get('uid')
    if uid:
        audit(db, request, db.get(User, uid), 'logout', f'user:{uid}')   # S21
        db.commit()
    logout_session(request, db)
    return RedirectResponse('/login', status_code=303)


@router.get('/account')
def account_page(request: Request, user=Depends(require_user)):
    """2.11.6 (QW-6, S5): one My account page: password, notifications, the AI assistant, language, sign out everywhere."""
    from .. import calfeed
    return render(request, 'account.html', user=user, cal_url=calfeed.url(user))


@router.get('/calendar/{tok}.ics')
def calendar_feed(tok: str, db: Session = Depends(get_db)):
    """2.11.9 (QW-9): the personal calendar feed. No sign-in (calendar apps cannot sign in): the secret link is the key."""
    from fastapi import HTTPException
    from fastapi.responses import Response
    from .. import calfeed
    u = calfeed.find(db, tok)
    if u is None:
        raise HTTPException(404)
    return Response(calfeed.ics(db, u), media_type='text/calendar; charset=utf-8',
                    headers={'Cache-Control': 'private, max-age=900', 'Content-Disposition': 'inline; filename="orangebd-lms.ics"',
                             'X-Robots-Tag': 'noindex'})


@router.post('/account/ui-language')
def ui_language(request: Request, lang: str = Form('en'), next: str = Form('/'), user=Depends(require_user), db: Session = Depends(get_db)):
    """2.12.6 (Q-5): English or বাংলা for the whole interface; you stay on the page you were on."""
    from .. import i18n
    if lang not in dict(i18n.LANGS):
        raise HTTPException(400)
    before, user.ui_lang = user.ui_lang, lang
    audit(db, request, user, 'ui_language', f'user:{user.id}', before=before, after=lang)
    db.commit()
    nxt = next if next.startswith('/') and not next.startswith('//') else '/'
    return RedirectResponse(nxt, status_code=303)


@router.post('/ui-language')
def ui_language_any(request: Request, lang: str = Form('en'), next: str = Form('/'), user=Depends(current_user), db: Session = Depends(get_db)):
    """2.13.0 (F3): the অ/EN button in the top bar switches the interface language on every page, signed in or not. A signed-in
    person's choice is saved on the account; before sign-in it is kept in a cookie (no personal data, one year)."""
    from .. import config, i18n
    if lang not in dict(i18n.LANGS):
        raise HTTPException(400)
    if user is not None and not user.must_change_password:
        before, user.ui_lang = user.ui_lang, lang
        audit(db, request, user, 'ui_language', f'user:{user.id}', before=before, after=lang)
        db.commit()
    nxt = next if next.startswith('/') and not next.startswith('//') and '\\' not in next else '/'
    r = RedirectResponse(nxt, status_code=303)
    r.set_cookie(i18n.COOKIE, lang, max_age=365 * 86400, path='/', samesite='lax', secure=config.COOKIE_SECURE, httponly=True)
    return r


@router.post('/account/calendar/reset')
def calendar_reset(request: Request, user=Depends(require_user), db: Session = Depends(get_db)):
    user.calendar_version += 1                # the old link stops working at once
    audit(db, request, user, 'calendar_link_reset', f'user:{user.id}')
    db.commit()
    flash(request, 'Your calendar link is new. Add the new link to your calendar app; the old one no longer works.')
    return RedirectResponse('/account#calendar', status_code=303)


@router.post('/account/signout-everywhere')
def signout_everywhere(request: Request, user=Depends(require_user), db: Session = Depends(get_db)):
    user.session_version += 1                 # ends every session of this user, this one too
    end_sessions(db, user)
    audit(db, request, user, 'sign_out_everywhere', f'user:{user.id}')
    db.commit()
    logout_session(request, db)
    return RedirectResponse('/login', status_code=303)


@router.get('/account/password')
def password_page(request: Request, user=Depends(require_user)):
    from .. import mfa
    return render(request, 'password.html', user=user, mfa_next=mfa.required(user) and not user.mfa_enabled)


@router.post('/account/password')
def change_password(request: Request, current: str = Form(''), new: str = Form(''), confirm: str = Form(''),
                    user=Depends(require_user), db: Session = Depends(get_db)):
    error = None
    ok, err = reauth_ok(user, current)               # 2.12.14 (S14): limited guesses at the current password
    if not ok:
        error = err if 'Too many' in err else 'Your current password is not right.'
    elif new != confirm:
        error = 'The two new passwords are not the same.'
    elif new == current:
        error = 'Choose a new password, different from the current one.'
    else:
        error = password_problem(new, user)
    if error:
        return render(request, 'password.html', status_code=400, user=user, error=error)
    user.password_hash = hash_password(new)
    user.must_change_password = False
    user.session_version += 1   # signs out every other session of this user
    revoke_tokens(db, user)     # 2.12.14 (S13): links sent before the change stop working
    audit(db, request, user, 'password_change', f'user:{user.id}')
    db.commit()
    from .. import notices
    notices.send(user, 'Your password was changed', 'Every other place where you were signed in was signed out.', request)   # 2.12.17 (M-5)
    login_session(request, user)
    flash(request, 'Your password was changed.')
    return RedirectResponse(home_for(user), status_code=303)


# ---------------- sign-up, email verification, password reset ----------------

from .. import config  # noqa: E402
from ..jobs import enqueue  # noqa: E402
from ..models import EmailToken  # noqa: E402
from ..security import email_allowed, mail_rate_ok, new_token, use_token  # noqa: E402

GENERIC_SENT = ('If this address can use the portal, we have sent it an email. Open the link inside within {when}. '
                'Check your spam folder too. If you already have an account, use "Forgot password" instead.')


def send_link(user, purpose, raw, pending=False, course_id=None):
    if purpose == 'verify':
        enqueue('app.tasks.send_email', user.email, 'Confirm your email for ' + mailer.site_name(), 'verify',
                {'name': user.full_name, 'link': f'{config.SITE_URL}/verify?token={raw}', 'hours': config.VERIFY_HOURS, 'pending': pending,
                 **({'course_id': course_id} if course_id else {})})
    elif purpose == 'setup':
        # 2.12.14 (S1): a sign-up for an account a teacher already created: only the mailbox holder chooses its password
        enqueue('app.tasks.send_email', user.email, 'Choose your password for ' + mailer.site_name(), 'reset',
                {'name': user.full_name, 'username': user.username, 'link': f'{config.SITE_URL}/reset?token={raw}',
                 'minutes': config.VERIFY_HOURS * 60, 'setup': True})
    else:
        enqueue('app.tasks.send_email', user.email, 'Reset your password for ' + mailer.site_name(), 'reset',
                {'name': user.full_name, 'username': user.username, 'link': f'{config.SITE_URL}/reset?token={raw}', 'minutes': config.RESET_MINUTES})


@router.get('/signup')
def signup_page(request: Request, code: str = ''):
    from .. import policy
    code = ''.join(ch for ch in code.upper() if ch.isalnum())[:16]       # 2.16.0: a link can carry the course join code
    return render(request, 'signup.html', email_ok=config.email_configured(), closed=not policy.get('access')['signup_open'],
                  domains=_domains_text(), join_code=code)


def _domains_text():
    from .. import policy
    a = policy.get('access')
    return ', '.join(a['domains']) + (' (and subdomains of ' + ', '.join(a['subdomains']) + ')' if a.get('subdomains') else '')


@router.post('/signup')
def signup(request: Request, email: str = Form(''), full_name: str = Form(''), student_id: str = Form(''), password: str = Form(''),
           confirm: str = Form(''), join_code: str = Form(''), db: Session = Depends(get_db)):
    email, full_name, student_id = email.strip().lower()[:200], full_name.strip()[:200], student_id.strip()[:40]
    join_code = join_code.strip().upper()[:16]
    form = dict(email=email, full_name=full_name, student_id=student_id, join_code=join_code)
    from .. import policy
    if not policy.get('access')['signup_open']:
        return render(request, 'signup.html', status_code=403, email_ok=config.email_configured(), closed=True, **form)
    if not config.email_configured():
        return render(request, 'signup.html', status_code=503, email_ok=False, **form)

    def fail(msg):
        return render(request, 'signup.html', status_code=400, email_ok=True, error=msg, domains=_domains_text(), **form)
    from ..models import Course as _Course
    demo_course = db.scalar(select(_Course).where(_Course.join_code == join_code, _Course.demo_env_id.is_not(None))) if join_code else None
    if demo_course is not None:          # 2.16.0: a demo course's join code: only the reserved demo domain, and the account is a demo one
        if not email.endswith(mailer.DEMO_DOMAIN):
            return fail(f'This is a demonstration course: use an address at {mailer.DEMO_DOMAIN[1:]}.')
    elif not email_allowed(email):
        return fail(f'Use an email address at {_domains_text()}.')
    if not full_name:
        return fail('Write your full name.')
    if password != confirm:
        return fail('The two passwords are not the same.')
    if tries_blocked(db, 'signup', client_ip(request)):
        return fail('Too many tries from this network. Wait 15 minutes.')
    count_try(db, 'signup', client_ip(request))       # sign-up tries per network, apart from login failures (S3)
    existing = db.scalar(select(User).where(or_(func.lower(User.email) == email, func.lower(User.username) == email)))
    if existing:
        # 2.12.14 (S1, S5): a sign-up never changes an existing account and never carries a password. The password typed here
        # is discarded; a roster student gets a link at their own address to choose a password (and, when the admin turned
        # automatic linking off, to ask for approval). Sign-up mails have their own quota (one an hour), so they cannot use up
        # the account's password-reset mails.
        roster = existing.is_student and not existing.email_verified and existing.last_login_at is None
        if roster and existing.approval == 'approved' and mail_rate_ok(db, existing, 1, purposes=('setup',)):
            pending = not policy.get('access')['auto_link_roster']
            raw = new_token(db, existing, 'setup', config.VERIFY_HOURS * 60, {'pending': True} if pending else None)
            audit(db, request, None, 'signup_roster_pending' if pending else 'signup_roster', f'user:{existing.id}')
            db.commit()
            send_link(existing, 'setup', raw)
        elif existing.approval == 'pending' and not existing.email_verified and mail_rate_ok(db, existing, 1, purposes=('verify',)):
            raw = new_token(db, existing, 'verify', config.VERIFY_HOURS * 60)
            db.commit()
            send_link(existing, 'verify', raw, pending=True)
        db.commit()
        return render(request, 'message.html', title='Check your email', text=GENERIC_SENT.format(when=f'{config.VERIFY_HOURS} hours'))
    from .. import courses
    from ..models import Course
    if join_code:
        course = db.scalar(select(Course).where(Course.join_code == join_code, Course.status == 'active'))
        if not course or course.read_only():          # a past term's course takes no new students
            return fail('That course join code is not right. Ask your teacher for it.')
    else:      # no code: the course that takes open sign-ups (course 1 after the move to 2.0)
        course = next((c for c in db.scalars(select(Course).where(Course.status == 'active').order_by(Course.id))
                       if (c.settings or {}).get('signup_default')), None)
    if student_id and db.scalar(select(User).where(User.student_id_default == student_id)):
        return fail('This student ID belongs to another account. Ask your teacher.')
    u = User(username=email, email=email, full_name=full_name, student_id_default=student_id or None, role='student', roles=['student'],
             password_hash=hash_password(password), must_change_password=False, active=False, approval='pending', email_verified=False,
             demo_env_id=demo_course.demo_env_id if demo_course is not None else None)
    prob = password_problem(password, u)
    if prob:
        return fail(prob)
    db.add(u)
    db.flush()
    if course:
        courses.enrol(db, u, course.id, 'student', student_id=student_id or None)
    raw = new_token(db, u, 'verify', config.VERIFY_HOURS * 60)
    audit(db, request, None, 'signup', f'user:{u.id}', email=email, course=course.id if course else None)
    db.commit()
    send_link(u, 'verify', raw, pending=True, course_id=course.id if course else None)
    from .. import settings as _S                      # 2.16.2: the page footer names the course signed up for
    return render(request, 'message.html', title='Check your email', text=GENERIC_SENT.format(when=f'{config.VERIFY_HOURS} hours'),
                  **({'course': _S.course_value(course, 'course')} if course else {}))


@router.get('/verify')
def verify_page(request: Request, token: str = '', db: Session = Depends(get_db)):
    """2.12.14 (S1): opening the link changes nothing (mail scanners open links); the button below confirms."""
    if not use_token(db, token, 'verify', consume=False):
        return render(request, 'message.html', status_code=400, title='Link not valid',
                      text='This link has expired or was already used. Sign up again to get a new one.')
    return render(request, 'verify.html', token=token)


@router.post('/verify')
def verify(request: Request, token: str = Form(''), db: Session = Depends(get_db)):
    tok = use_token(db, token, 'verify')
    if not tok:
        return render(request, 'message.html', status_code=400, title='Link not valid',
                      text='This link has expired or was already used. Sign up again to get a new one.')
    u = tok.user
    u.email_verified = True                     # a password in an old token's payload is never applied (S1)
    db.query(EmailToken).filter(EmailToken.user_id == u.id, EmailToken.purpose == 'verify', EmailToken.used_at.is_(None)).delete()
    audit(db, request, u, 'email_verified', f'user:{u.id}')
    db.commit()
    from .. import settings as _S
    from ..models import Course as _C, CourseMember as _M
    c_ = db.scalar(select(_C).join(_M, _M.course_id == _C.id).where(_M.user_id == u.id).order_by(_M.id))
    extra = {'course': _S.course_value(c_, 'course')} if c_ else {}           # 2.16.2: the footer names their course
    if u.approval == 'pending' or not u.active:
        return render(request, 'message.html', title='Email confirmed',
                      text='Thank you. A teacher now approves your account; then you can log in with your email and password.', **extra)
    return render(request, 'message.html', title='Email confirmed', text='Thank you. You can now log in with your email and password.', login=True)


@router.get('/forgot')
def forgot_page(request: Request):
    return render(request, 'forgot.html', email_ok=config.email_configured())


@router.post('/forgot')
def forgot(request: Request, email: str = Form(''), db: Session = Depends(get_db)):
    email = email.strip().lower()[:200]
    if not config.email_configured():
        return render(request, 'forgot.html', status_code=503, email_ok=False)
    if tries_blocked(db, 'forgot', client_ip(request)):
        return render(request, 'forgot.html', status_code=429, email_ok=True, error='Too many tries from this network. Wait 15 minutes.')
    count_try(db, 'forgot', client_ip(request))
    u = db.scalar(select(User).where(or_(func.lower(User.email) == email, func.lower(User.username) == email)))
    if u and u.active and u.email and mail_rate_ok(db, u, config.MAIL_PER_HOUR, purposes=('reset',)):
        raw = new_token(db, u, 'reset', config.RESET_MINUTES)
        audit(db, request, None, 'password_reset_requested', f'user:{u.id}')
        db.commit()
        send_link(u, 'reset', raw)
    return render(request, 'message.html', title='Check your email',
                  text=f'If an active account uses this address, we have sent it a link to choose a new password. It works for {config.RESET_MINUTES} minutes.')


def _reset_token(db, raw, consume=False):
    return use_token(db, raw, 'reset', consume=consume) or use_token(db, raw, 'setup', consume=consume)


def revoke_tokens(db, user, purposes=('reset', 'setup', 'verify')):
    """2.12.14 (S13): a password change or reset ends every other link still waiting for this account."""
    db.query(EmailToken).filter(EmailToken.user_id == user.id, EmailToken.purpose.in_(purposes), EmailToken.used_at.is_(None)).delete(
        synchronize_session=False)


@router.get('/reset')
def reset_page(request: Request, token: str = '', db: Session = Depends(get_db)):
    if token:                                   # 2.12.14 (S13): keep the token out of the address bar, history and referrers
        if not _reset_token(db, token):
            return render(request, 'message.html', status_code=400, title='Link not valid', text='This link has expired or was already used. Ask for a new one.')
        request.session['reset_token'] = token
        return RedirectResponse('/reset', status_code=303)
    token = request.session.get('reset_token') or ''
    tok = _reset_token(db, token)
    if not tok:
        return render(request, 'message.html', status_code=400, title='Link not valid', text='This link has expired or was already used. Ask for a new one.')
    return render(request, 'reset.html', token=token, setup=tok.purpose == 'setup')


@router.post('/reset')
def reset_password(request: Request, token: str = Form(''), new: str = Form(''), confirm: str = Form(''), db: Session = Depends(get_db)):
    tok = _reset_token(db, token)
    if not tok:
        return render(request, 'message.html', status_code=400, title='Link not valid', text='This link has expired or was already used. Ask for a new one.')
    u = tok.user
    error = 'The two passwords are not the same.' if new != confirm else password_problem(new, u)
    if error:
        return render(request, 'reset.html', status_code=400, token=token, error=error, setup=tok.purpose == 'setup')
    tok.used_at = now()
    pending = tok.purpose == 'setup' and bool((tok.payload or {}).get('pending'))
    u.password_hash, u.must_change_password, u.email_verified = hash_password(new), False, True
    u.session_version += 1
    revoke_tokens(db, u)
    if pending:                                 # S5: only now, after the mailbox holder chose a password, a teacher approves
        u.approval, u.active = 'pending', False
    request.session.pop('reset_token', None)
    audit(db, request, u, 'password_set_by_email' if tok.purpose == 'setup' else 'password_reset_by_email', f'user:{u.id}')
    db.commit()
    if tok.purpose != 'setup':
        from .. import notices
        notices.send(u, 'Your password was reset', 'The password was changed with a reset link sent to this address.', request)
    if pending:
        return render(request, 'message.html', title='Password chosen', text='Thank you. A teacher now approves your account; then you can log in with your email and this password.')
    return render(request, 'message.html', title='Password changed', text='Your new password is set. Log in with it now.', login=True)
