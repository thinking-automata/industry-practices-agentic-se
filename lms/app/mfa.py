"""2.12.15 (S22, ASVS 5.0 6.3.3): a second factor for signing in. TOTP (RFC 6238: 30-second steps, 6 digits, one step of
clock drift either way), with ten single-use recovery codes.

* Required for administrators and faculty (MFA_REQUIRED, on by default); optional for TAs and students. Demo personas are
  exempt: they belong to a demo environment and can only be entered from the Demo Centre, never with a password.
* The secret is sealed with the key-encryption key (AI_KEY_KEK, as the AI key vault) and bound to the account's id, so a
  sealed secret copied to another account does not open. Without the key nothing can be enrolled (fail closed).
* A used step is remembered (users.mfa_last_step): a code at or before it is refused, so a code cannot be replayed.
* Recovery codes are random (50 bits each) and stored as SHA-256 hashes; each works once.
* The QR code is drawn here (segno, SVG): the secret never goes to an outside service.

2.12.17 (re-audit of 25 Dec 2026):
* M-1: a hard limit. Each second-step check holds the account row (SELECT ... FOR UPDATE), so parallel guesses wait their
  turn. After MFA_FAILS_RELOGIN wrong codes in a row the half-done sign-in is dropped and the password is asked again;
  after MFA_FAILS_LOCK the second step is locked for MFA_LOCK_HOURS (or until an admin resets it), and the person and the
  owner admin are emailed.
* M-2: a secret being set up is sealed together with the browser session it was shown in; another session gets a fresh
  one, and a password change or any session_version change throws it away (models.py, before_flush).
* M-3: when the stored secret cannot be opened, recovery codes still work. L-4: TOTP secrets and recovery-code hashes use
  keys derived from the KEK (HKDF), not the KEK the AI key vault uses; secrets sealed by 2.12.15/16 still open.
* L-1: a used step and a used recovery code are recorded with a conditional UPDATE; only one request can win.
* L-2: recovery codes are stored as HMAC-SHA256 with a derived key (older SHA-256 hashes still work, once each).
"""
import base64
import hashlib
import hmac
import io
import re
import secrets
import time

from datetime import timedelta

from sqlalchemy import or_, select, update
from sqlalchemy.orm import object_session

from . import config
from .models import MfaRecoveryCode, User, now

STEP = 30
DRIFT = 1
RECOVERY_COUNT = 10
ISSUER = 'Orangebd LMS'
TOTP_LABEL = 'orangebd-lms/mfa-totp/v1'
RECOVERY_LABEL = 'orangebd-lms/mfa-recovery/v1'


class MfaUnavailable(Exception):
    pass


def available():
    from .assist import vault
    return vault.available()


def required(user):
    """Must this account use a second factor? Admins and faculty, unless switched off for development (MFA_REQUIRED=0)."""
    if user is None or user.demo_env_id:
        return False
    return config.MFA_REQUIRED and bool(set(user.roles or []) & {'admin', 'faculty'})


def _fernet():
    from .assist import vault
    try:
        return vault.subkey_fernet(TOTP_LABEL, legacy=True)
    except vault.VaultUnavailable as e:
        raise MfaUnavailable('Two-step sign-in cannot be set up on this server yet: the administrator has not set the key-encryption key.') from e


def new_secret():
    import pyotp
    return pyotp.random_base32()


def seal(secret, user_id):
    return _fernet().encrypt(f'mfa:{user_id}:{secret}'.encode())


def open_(blob, user_id):
    from cryptography.fernet import InvalidToken
    try:
        kind, uid, secret = _fernet().decrypt(bytes(blob)).decode().split(':', 2)
    except (InvalidToken, ValueError) as e:
        raise MfaUnavailable('The stored second-factor secret cannot be read.') from e
    if kind != 'mfa' or uid != str(user_id):
        raise MfaUnavailable('This second-factor secret belongs to another account.')
    return secret


def reseal(user):
    """Seal an enrolled secret again with the current first key (cli rotate-keys). True when it changed."""
    if user.mfa_secret is None:
        return False
    user.mfa_secret = seal(open_(user.mfa_secret, user.id), user.id)
    return True


def _session_tag(sid):
    return hashlib.sha256(('mfa-setup:' + str(sid or '')).encode()).hexdigest()[:24]


def uri(user, secret):
    import pyotp
    return pyotp.TOTP(secret).provisioning_uri(name=user.username, issuer_name=ISSUER)


def qr_data_uri(text):
    """An SVG QR code as a data: URI (allowed by the CSP's img-src)."""
    import segno
    buf = io.BytesIO()
    segno.make(text, error='m').save(buf, kind='svg', scale=5, border=2, dark='#1A202A', light='#ffffff', xmldecl=False)
    return 'data:image/svg+xml;base64,' + base64.b64encode(buf.getvalue()).decode()


def group(secret):
    return ' '.join(secret[i:i + 4] for i in range(0, len(secret), 4))


def _digits(code):
    c = re.sub(r'\s+', '', str(code or ''))
    return c if re.fullmatch(r'\d{6}', c) else None


def check_code(secret, code, last_step, at=None):
    """The step the code belongs to (within one step of drift, and after last_step), or None."""
    import pyotp
    c = _digits(code)
    if not c:
        return None
    t = pyotp.TOTP(secret, interval=STEP)
    cur = int((at or time.time()) // STEP)
    for step in range(cur - DRIFT, cur + DRIFT + 1):
        if last_step is not None and step <= last_step:
            continue                                     # used already (or older than a used one): never twice
        if hmac.compare_digest(t.at(step * STEP), c):
            return step
    return None


def _claim_step(user, step):
    """L-1: record the used step only if no other request recorded it (or a later one) first."""
    db = object_session(user)
    if db is None:
        user.mfa_last_step = step
        return True
    n = db.execute(update(User).where(User.id == user.id, or_(User.mfa_last_step.is_(None), User.mfa_last_step < step))
                   .values(mfa_last_step=step).execution_options(synchronize_session=False)).rowcount
    if n == 1:
        from sqlalchemy.orm.attributes import set_committed_value
        set_committed_value(user, 'mfa_last_step', step)       # already stored by the UPDATE
    return n == 1


def verify(user, code):
    """True and remembers the step when the code is right for this user's enrolled secret. MfaUnavailable when the stored
    secret cannot be opened."""
    if not user.mfa_enabled:
        return False
    step = check_code(open_(user.mfa_secret, user.id), code, user.mfa_last_step)
    if step is None:
        return False
    return _claim_step(user, step)


# ---------------- recovery codes ----------------

def _norm(code):
    return re.sub(r'[^a-z0-9]', '', str(code or '').lower())


def _legacy_hash(code):
    return hashlib.sha256(('mfa-recovery:' + _norm(code)).encode()).hexdigest()


def _hashes(code):
    """L-2: HMAC-SHA256 with each derived recovery key (the first one is used for new codes), then the 2.12.15 hash."""
    from .assist import vault
    try:
        keys = vault.subkey_bytes(RECOVERY_LABEL)
    except vault.VaultUnavailable:
        keys = []
    return [hmac.new(k, _norm(code).encode(), hashlib.sha256).hexdigest() for k in keys] + [_legacy_hash(code)]


def _hash(code):
    from .assist import vault
    try:
        return hmac.new(vault.subkey_bytes(RECOVERY_LABEL)[0], _norm(code).encode(), hashlib.sha256).hexdigest()
    except vault.VaultUnavailable as e:
        raise MfaUnavailable('Recovery codes cannot be made on this server yet: the administrator has not set the key-encryption key.') from e


def new_recovery_codes(db, user):
    """Replace this user's recovery codes; returns the ten new codes (shown once, never stored in clear)."""
    db.query(MfaRecoveryCode).filter(MfaRecoveryCode.user_id == user.id).delete(synchronize_session=False)
    alphabet = 'abcdefghjkmnpqrstuvwxyz23456789'
    codes = []
    for _ in range(RECOVERY_COUNT):
        raw = ''.join(secrets.choice(alphabet) for _ in range(10))
        codes.append(f'{raw[:5]}-{raw[5:]}')
        db.add(MfaRecoveryCode(user_id=user.id, code_hash=_hash(raw), created_at=now()))
    return codes


def use_recovery_code(db, user, code):
    if len(_norm(code)) != 10:
        return False
    hs = _hashes(code)
    for row in db.scalars(select(MfaRecoveryCode).where(MfaRecoveryCode.user_id == user.id, MfaRecoveryCode.used_at.is_(None))):
        if any(hmac.compare_digest(row.code_hash, h) for h in hs):
            n = db.execute(update(MfaRecoveryCode).where(MfaRecoveryCode.id == row.id, MfaRecoveryCode.used_at.is_(None))
                           .values(used_at=now()).execution_options(synchronize_session=False)).rowcount
            return n == 1                                     # L-1: another request used it a moment ago
    return False


def recovery_left(db, user):
    from sqlalchemy import func
    return db.scalar(select(func.count()).select_from(MfaRecoveryCode).where(MfaRecoveryCode.user_id == user.id,
                                                                             MfaRecoveryCode.used_at.is_(None))) or 0


def second_factor_ok(db, user, code):
    """A TOTP code, or else one unused recovery code. Returns 'totp', 'recovery' or None. M-3: when the stored secret cannot
    be opened (a lost or wrong key), recovery codes are still tried; the failure is audited."""
    try:
        if verify(user, code):
            return 'totp'
    except MfaUnavailable as e:
        import logging
        logging.getLogger(__name__).error('MFA secret for user %s cannot be opened: %s', user.id, e)
        from .security import audit
        audit(db, None, user, 'mfa_secret_unreadable', f'user:{user.id}')
    if use_recovery_code(db, user, code):
        return 'recovery'
    return None


# ---------------- M-1: the hard limit on wrong codes ----------------

def locked(user):
    return user.mfa_locked_until is not None and user.mfa_locked_until > now()


def hold(db, user):
    """Hold this account's row until the transaction ends, and read it fresh: one second-step check at a time."""
    db.execute(select(User.id).where(User.id == user.id).with_for_update())
    db.refresh(user)
    if user.mfa_locked_until is not None and not locked(user):    # the lock time has passed: start counting again
        user.mfa_locked_until, user.mfa_failures = None, 0


def check(db, user, code):
    """One counted second-step check. Call with no other uncommitted work; the caller commits. Returns (how, outcome):
    how 'totp' / 'recovery' / None; outcome 'ok', 'wrong', 'relogin' (every MFA_FAILS_RELOGIN-th wrong code in a row),
    'locked' (refused: already locked) or 'just_locked' (this wrong code reached MFA_FAILS_LOCK)."""
    hold(db, user)
    if locked(user):
        return None, 'locked'
    how = second_factor_ok(db, user, code)
    if how:
        user.mfa_failures = 0
        return how, 'ok'
    user.mfa_failures = (user.mfa_failures or 0) + 1
    if user.mfa_failures >= config.MFA_FAILS_LOCK:
        user.mfa_locked_until = now() + timedelta(hours=config.MFA_LOCK_HOURS)
        return None, 'just_locked'
    if user.mfa_failures % config.MFA_FAILS_RELOGIN == 0:
        return None, 'relogin'
    return None, 'wrong'


def unlock(user):
    user.mfa_failures, user.mfa_locked_until = 0, None


# ---------------- enrolment and removal ----------------

def start(user, sid):
    """A new secret waiting for its first code, kept sealed on the account (not in the browser) and bound to the browser
    session it is shown in (M-2): sid is that session's random id."""
    secret = new_secret()
    user.mfa_pending = _fernet().encrypt(f'mfa-setup:{user.id}:{_session_tag(sid)}:{secret}'.encode())
    return secret


def pending_secret(user, sid):
    """The secret being set up, if it was made for this account in this browser session; otherwise None (make a new one)."""
    from cryptography.fernet import InvalidToken
    if not user.mfa_pending:
        return None
    try:
        kind, uid, tag, secret = _fernet().decrypt(bytes(user.mfa_pending)).decode().split(':', 3)
    except (InvalidToken, ValueError):
        return None
    if kind != 'mfa-setup' or uid != str(user.id) or not hmac.compare_digest(tag, _session_tag(sid)):
        return None
    return secret


def confirm(db, user, code, sid):
    """Turn the pending secret on when the code matches it. Returns the recovery codes, or None."""
    secret = pending_secret(user, sid)
    if not secret:
        return None
    step = check_code(secret, code, None)
    if step is None:
        return None
    user.mfa_secret, user.mfa_pending, user.mfa_enabled_at, user.mfa_last_step = seal(secret, user.id), None, now(), step
    unlock(user)
    return new_recovery_codes(db, user)


def remove(db, user):
    user.mfa_secret = user.mfa_pending = user.mfa_enabled_at = user.mfa_last_step = None
    unlock(user)
    db.query(MfaRecoveryCode).filter(MfaRecoveryCode.user_id == user.id).delete(synchronize_session=False)
