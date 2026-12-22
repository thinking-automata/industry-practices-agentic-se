from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from .. import mailer
from ..db import get_db
from ..models import User, now
from ..security import (audit, clear_login_failures, client_ip, csrf_protect, current_user, flash, hash_password, login_blocked,
                        login_session, logout_session, password_problem, record_login_failure, require_user, verify_password)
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
    if login_blocked(db, username, ip):
        return render(request, 'login.html', status_code=429, next=next, username=username,
                      error='Too many failed tries. Wait 15 minutes, or ask your teacher to reset your password.')
    user = db.scalar(select(User).where(or_(func.lower(User.username) == username.lower(), func.lower(User.email) == username.lower())))
    ok = verify_password(password, user.password_hash if user else None) and not (user and user.demo_env_id)   # demo personas: Demo Centre only
    if not user or not ok or not user.active:
        record_login_failure(db, username, ip)
        if user and ok and user.approval == 'pending':
            msg = 'Your account waits for a teacher to approve it.' if user.email_verified else 'Confirm your email first: open the link we sent you.'
        else:
            msg = 'Wrong username or password.' if not user or not ok else 'This account is not active. Ask your teacher.'
        return render(request, 'login.html', status_code=401, next=next, username=username, error=msg)
    clear_login_failures(db, username)
    user.prev_login_at, user.last_login_at = user.last_login_at, now()
    audit(db, request, user, 'login')
    db.commit()
    login_session(request, user)
    if user.must_change_password:
        return RedirectResponse('/account/password', status_code=303)
    return RedirectResponse(safe_next(next) or home_for(user), status_code=303)


@router.post('/logout')
def logout(request: Request):
    logout_session(request)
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
    audit(db, request, user, 'sign_out_everywhere', f'user:{user.id}')
    db.commit()
    logout_session(request)
    return RedirectResponse('/login', status_code=303)


@router.get('/account/password')
def password_page(request: Request, user=Depends(require_user)):
    return render(request, 'password.html', user=user)


@router.post('/account/password')
def change_password(request: Request, current: str = Form(''), new: str = Form(''), confirm: str = Form(''),
                    user=Depends(require_user), db: Session = Depends(get_db)):
    error = None
    if not verify_password(current, user.password_hash):
        error = 'Your current password is not right.'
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
    audit(db, request, user, 'password_change', f'user:{user.id}')
    db.commit()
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


def send_link(user, purpose, raw, pending=False):
    if purpose == 'verify':
        enqueue('app.tasks.send_email', user.email, 'Confirm your email for ' + mailer.site_name(), 'verify',
                {'name': user.full_name, 'link': f'{config.SITE_URL}/verify?token={raw}', 'hours': config.VERIFY_HOURS, 'pending': pending})
    else:
        enqueue('app.tasks.send_email', user.email, 'Reset your password for ' + mailer.site_name(), 'reset',
                {'name': user.full_name, 'username': user.username, 'link': f'{config.SITE_URL}/reset?token={raw}', 'minutes': config.RESET_MINUTES})


@router.get('/signup')
def signup_page(request: Request):
    from .. import policy
    return render(request, 'signup.html', email_ok=config.email_configured(), closed=not policy.get('access')['signup_open'],
                  domains=_domains_text())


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
    if not email_allowed(email):
        return fail(f'Use an email address at {_domains_text()}.')
    if not full_name:
        return fail('Write your full name.')
    if password != confirm:
        return fail('The two passwords are not the same.')
    if login_blocked(db, 'signup:' + client_ip(request), client_ip(request)):
        return fail('Too many tries from this network. Wait 15 minutes.')
    record_login_failure(db, 'signup:' + client_ip(request), 'signup')  # counts sign-up tries per network (not real failures)
    existing = db.scalar(select(User).where(or_(func.lower(User.email) == email, func.lower(User.username) == email)))
    if existing:
        roster = existing.is_student and not existing.email_verified and existing.last_login_at is None
        if roster and existing.approval == 'approved' and not policy.get('access')['auto_link_roster']:
            # the admin turned off automatic linking: confirm the email, then a teacher approves
            existing.approval, existing.active = 'pending', False
            raw = new_token(db, existing, 'verify', config.VERIFY_HOURS * 60, {'password_hash': hash_password(password)})
            audit(db, request, None, 'signup_roster_pending', f'user:{existing.id}')
            db.commit()
            send_link(existing, 'verify', raw, pending=True)
        elif roster and existing.approval == 'approved':
            # a teacher already added this student: verifying the email links the sign-up to that record
            prob = password_problem(password, existing)
            if prob:
                return fail(prob)
            if mail_rate_ok(db, existing, config.MAIL_PER_HOUR):
                raw = new_token(db, existing, 'verify', config.VERIFY_HOURS * 60, {'password_hash': hash_password(password)})
                audit(db, request, None, 'signup_roster', f'user:{existing.id}')
                db.commit()
                send_link(existing, 'verify', raw)
        elif existing.approval == 'pending' and not existing.email_verified and mail_rate_ok(db, existing, config.MAIL_PER_HOUR):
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
             password_hash=hash_password(password), must_change_password=False, active=False, approval='pending', email_verified=False)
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
    send_link(u, 'verify', raw, pending=True)
    return render(request, 'message.html', title='Check your email', text=GENERIC_SENT.format(when=f'{config.VERIFY_HOURS} hours'))


@router.get('/verify')
def verify(request: Request, token: str = '', db: Session = Depends(get_db)):
    tok = use_token(db, token, 'verify')
    if not tok:
        return render(request, 'message.html', status_code=400, title='Link not valid',
                      text='This link has expired or was already used. Sign up again to get a new one.')
    u = tok.user
    u.email_verified = True
    if tok.payload and tok.payload.get('password_hash'):
        u.password_hash, u.must_change_password = tok.payload['password_hash'], False
        u.session_version += 1
    db.query(EmailToken).filter(EmailToken.user_id == u.id, EmailToken.purpose == 'verify', EmailToken.used_at.is_(None)).delete()
    audit(db, request, u, 'email_verified', f'user:{u.id}')
    db.commit()
    if u.approval == 'pending' or not u.active:
        return render(request, 'message.html', title='Email confirmed',
                      text='Thank you. A teacher now approves your account; then you can log in with your email and password.')
    return render(request, 'message.html', title='Email confirmed', text='Thank you. You can now log in with your email and password.', login=True)


@router.get('/forgot')
def forgot_page(request: Request):
    return render(request, 'forgot.html', email_ok=config.email_configured())


@router.post('/forgot')
def forgot(request: Request, email: str = Form(''), db: Session = Depends(get_db)):
    email = email.strip().lower()[:200]
    if not config.email_configured():
        return render(request, 'forgot.html', status_code=503, email_ok=False)
    if login_blocked(db, 'forgot:' + client_ip(request), client_ip(request)):
        return render(request, 'forgot.html', status_code=429, email_ok=True, error='Too many tries from this network. Wait 15 minutes.')
    record_login_failure(db, 'forgot:' + client_ip(request), 'forgot')
    u = db.scalar(select(User).where(or_(func.lower(User.email) == email, func.lower(User.username) == email)))
    if u and u.active and u.email and mail_rate_ok(db, u, config.MAIL_PER_HOUR):
        raw = new_token(db, u, 'reset', config.RESET_MINUTES)
        audit(db, request, None, 'password_reset_requested', f'user:{u.id}')
        db.commit()
        send_link(u, 'reset', raw)
    return render(request, 'message.html', title='Check your email',
                  text=f'If an active account uses this address, we have sent it a link to choose a new password. It works for {config.RESET_MINUTES} minutes.')


@router.get('/reset')
def reset_page(request: Request, token: str = '', db: Session = Depends(get_db)):
    if not use_token(db, token, 'reset', consume=False):
        return render(request, 'message.html', status_code=400, title='Link not valid', text='This link has expired or was already used. Ask for a new one.')
    return render(request, 'reset.html', token=token)


@router.post('/reset')
def reset_password(request: Request, token: str = Form(''), new: str = Form(''), confirm: str = Form(''), db: Session = Depends(get_db)):
    tok = use_token(db, token, 'reset', consume=False)
    if not tok:
        return render(request, 'message.html', status_code=400, title='Link not valid', text='This link has expired or was already used. Ask for a new one.')
    u = tok.user
    error = 'The two passwords are not the same.' if new != confirm else password_problem(new, u)
    if error:
        return render(request, 'reset.html', status_code=400, token=token, error=error)
    tok.used_at = now()
    u.password_hash, u.must_change_password, u.email_verified = hash_password(new), False, True
    u.session_version += 1
    audit(db, request, u, 'password_reset_by_email', f'user:{u.id}')
    db.commit()
    return render(request, 'message.html', title='Password changed', text='Your new password is set. Log in with it now.', login=True)
