"""2.12.15 (S22): the second sign-in step, enrolment, recovery codes, turning it off, and the admin's reset.

Login: the password page puts only {'mfa_pending': {uid, sv, at, next}} in the session (no uid: not signed in). The code page
signs the person in (a new server-side session) only after a right code. Wrong codes wait longer each time, as wrong
passwords do (key mfa:<user id>), and are audited."""
import time

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from .. import mfa
from ..db import get_db
from ..models import User
from ..security import (audit, check_danger, client_ip, csrf_protect, end_sessions, flash, login_session, login_wait, reauth_ok,
                        record_login_failure, clear_login_failures, require_admin, require_user)
from ..web import render

router = APIRouter(dependencies=[Depends(csrf_protect)])
PENDING_SECONDS = 300


def _pending(request, db):
    p = request.session.get('mfa_pending') or {}
    u = db.get(User, p.get('uid')) if p.get('uid') else None
    if (u is None or not u.active or not u.mfa_enabled or u.session_version != p.get('sv')
            or time.time() - (p.get('at') or 0) > PENDING_SECONDS):
        request.session.pop('mfa_pending', None)
        return None, p
    return u, p


@router.get('/login/mfa')
def second_step_page(request: Request, db: Session = Depends(get_db)):
    u, _ = _pending(request, db)
    if u is None:
        flash(request, 'Sign in again: the second step must follow the password within 5 minutes.', 'error')
        return RedirectResponse('/login', status_code=303)
    return render(request, 'login_mfa.html')


@router.post('/login/mfa')
def second_step(request: Request, code: str = Form(''), db: Session = Depends(get_db)):
    from .auth import finish_login, home_for, safe_next
    u, p = _pending(request, db)
    if u is None:
        flash(request, 'Sign in again: the second step must follow the password within 5 minutes.', 'error')
        return RedirectResponse('/login', status_code=303)
    key, ip = f'mfa:{u.id}', client_ip(request)
    wait = login_wait(db, key, ip)
    if wait:
        audit(db, request, None, 'mfa_throttled', f'user:{u.id}', wait=wait)
        db.commit()
        return render(request, 'login_mfa.html', status_code=429, error=f'Too many wrong codes. Wait {wait} seconds and try again.')
    how = mfa.second_factor_ok(db, u, code)
    if not how:
        db.rollback()
        record_login_failure(db, key, ip)
        audit(db, request, None, 'mfa_failed', f'user:{u.id}')
        db.commit()
        return render(request, 'login_mfa.html', status_code=401,
                      error='That code is not right, or it was already used. Wait for the next code in your app and try again.')
    clear_login_failures(db, key)
    nxt = p.get('next') or ''
    finish_login(request, db, u, mfa=how)                # a brand-new session: the half-done one is gone
    if how == 'recovery':
        left = mfa.recovery_left(db, u)
        flash(request, f'You signed in with a recovery code; {left} left. Make new ones under My account › Two-step sign-in.'
              if left > 2 else f'Only {left} recovery codes are left: make new ones now under My account › Two-step sign-in.', 'error')
    if u.must_change_password:
        return RedirectResponse('/account/password', status_code=303)
    return RedirectResponse(safe_next(nxt) or home_for(u), status_code=303)


# ---------------- my account: enrol, recovery codes, turn off ----------------

def _page(request, db, user, status_code=200, **kw):
    ctx = dict(user=user, required=mfa.required(user), available=mfa.available(), left=mfa.recovery_left(db, user) if user.mfa_enabled else 0)
    if not user.mfa_enabled and ctx['available']:
        secret = mfa.pending_secret(user) if user.mfa_pending else None
        if secret is None:
            secret = mfa.start(user)
            db.commit()
        ctx.update(secret=mfa.group(secret), qr=mfa.qr_data_uri(mfa.uri(user, secret)))
    ctx.update(kw)
    return render(request, 'account_mfa.html', status_code=status_code, **ctx)


def _code_ok(request, db, user, code):
    """A code for an account form (with the same growing delay as the sign-in step). Returns (ok, error)."""
    key, ip = f'mfa:{user.id}', client_ip(request)
    wait = login_wait(db, key, ip)
    if wait:
        return False, f'Too many wrong codes. Wait {wait} seconds and try again.'
    how = mfa.second_factor_ok(db, user, code)
    if how:
        clear_login_failures(db, key)
        return True, None
    record_login_failure(db, key, ip)
    audit(db, request, user, 'mfa_failed', f'user:{user.id}')
    db.commit()
    return False, 'That code is not right, or it was already used. Wait for the next code and try again.'


@router.get('/account/mfa')
def mfa_page(request: Request, user=Depends(require_user), db: Session = Depends(get_db)):
    return _page(request, db, user)


@router.post('/account/mfa/start')
def mfa_restart(request: Request, user=Depends(require_user), db: Session = Depends(get_db)):
    if user.mfa_enabled:
        raise HTTPException(400, 'Two-step sign-in is already on.')
    mfa.start(user)
    db.commit()
    return RedirectResponse('/account/mfa', status_code=303)


@router.post('/account/mfa/enable')
def mfa_enable(request: Request, password: str = Form(''), code: str = Form(''), user=Depends(require_user), db: Session = Depends(get_db)):
    if user.mfa_enabled:
        return RedirectResponse('/account/mfa', status_code=303)
    ok, err = reauth_ok(user, password)
    if not ok:
        return _page(request, db, user, 400, error=err)
    key, ip = f'mfa:{user.id}', client_ip(request)
    wait = login_wait(db, key, ip)
    if wait:
        return _page(request, db, user, 429, error=f'Too many wrong codes. Wait {wait} seconds and try again.')
    codes = mfa.confirm(db, user, code)
    if codes is None:
        record_login_failure(db, key, ip)
        audit(db, request, user, 'mfa_failed', f'user:{user.id}', during='enrolment')
        db.commit()
        return _page(request, db, user, 400, error='That code does not match. Check the time on your phone and type the newest code.')
    user.session_version += 1                       # every other session (signed in with the password only) ends
    end_sessions(db, user)
    audit(db, request, user, 'mfa_enabled', f'user:{user.id}')
    db.commit()
    login_session(request, user)
    return render(request, 'account_mfa_codes.html', user=user, codes=codes, fresh=True)


@router.post('/account/mfa/recovery')
def mfa_recovery(request: Request, password: str = Form(''), code: str = Form(''), user=Depends(require_user), db: Session = Depends(get_db)):
    if not user.mfa_enabled:
        return RedirectResponse('/account/mfa', status_code=303)
    ok, err = reauth_ok(user, password)
    if ok:
        ok, err = _code_ok(request, db, user, code)
    if not ok:
        return _page(request, db, user, 400, error=err)
    codes = mfa.new_recovery_codes(db, user)
    audit(db, request, user, 'mfa_recovery_regenerated', f'user:{user.id}')
    db.commit()
    return render(request, 'account_mfa_codes.html', user=user, codes=codes, fresh=False)


@router.post('/account/mfa/disable')
def mfa_disable(request: Request, password: str = Form(''), code: str = Form(''), user=Depends(require_user), db: Session = Depends(get_db)):
    if mfa.required(user):
        raise HTTPException(403, 'Administrators and teachers must keep two-step sign-in on.')
    if not user.mfa_enabled:
        return RedirectResponse('/account/mfa', status_code=303)
    ok, err = reauth_ok(user, password)
    if ok:
        ok, err = _code_ok(request, db, user, code)
    if not ok:
        return _page(request, db, user, 400, error=err)
    mfa.remove(db, user)
    audit(db, request, user, 'mfa_disabled', f'user:{user.id}')
    db.commit()
    flash(request, 'Two-step sign-in is off.')
    return RedirectResponse('/account/mfa', status_code=303)


# ---------------- an admin resets someone else's second factor ----------------

@router.post('/admin/people/{uid}/mfa-reset')
def admin_mfa_reset(uid: int, request: Request, password: str = Form(''), typed: str = Form(''), code: str = Form(''),
                    user=Depends(require_admin), db: Session = Depends(get_db)):
    u = db.get(User, uid)
    if u is None or u.demo_env_id:
        raise HTTPException(404)
    if u.id == user.id:
        raise HTTPException(403, 'Reset your own second factor from My account, or ask another administrator.')
    err = check_danger(user, password, typed, f'RESET MFA {u.username}', code)
    if err:
        flash(request, err, 'error')
        return RedirectResponse(f'/admin/people/{uid}', status_code=303)
    mfa.remove(db, u)
    u.session_version += 1
    end_sessions(db, u)
    audit(db, request, user, 'mfa_reset', f'user:{u.id}', username=u.username)
    db.commit()
    flash(request, f'Two-step sign-in was reset for {u.full_name}. They set it up again at their next sign-in' +
          (' (required for their role).' if mfa.required(u) else '.'))
    return RedirectResponse(f'/admin/people/{uid}', status_code=303)
