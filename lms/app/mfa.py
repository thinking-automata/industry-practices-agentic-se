"""2.12.15 (S22, ASVS 5.0 6.3.3): a second factor for signing in. TOTP (RFC 6238: 30-second steps, 6 digits, one step of
clock drift either way), with ten single-use recovery codes.

* Required for administrators and faculty (MFA_REQUIRED, on by default); optional for TAs and students. Demo personas are
  exempt: they belong to a demo environment and can only be entered from the Demo Centre, never with a password.
* The secret is sealed with the key-encryption key (AI_KEY_KEK, as the AI key vault) and bound to the account's id, so a
  sealed secret copied to another account does not open. Without the key nothing can be enrolled (fail closed).
* A used step is remembered (users.mfa_last_step): a code at or before it is refused, so a code cannot be replayed.
* Recovery codes are random (50 bits each) and stored as SHA-256 hashes; each works once.
* The QR code is drawn here (segno, SVG): the secret never goes to an outside service.
"""
import base64
import hashlib
import hmac
import io
import re
import secrets
import time

from sqlalchemy import select

from . import config
from .models import MfaRecoveryCode, now

STEP = 30
DRIFT = 1
RECOVERY_COUNT = 10
ISSUER = 'Orangebd LMS'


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
        return vault._fernet()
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


def verify(user, code):
    """True and remembers the step when the code is right for this user's enrolled secret."""
    if not user.mfa_enabled:
        return False
    step = check_code(open_(user.mfa_secret, user.id), code, user.mfa_last_step)
    if step is None:
        return False
    user.mfa_last_step = step
    return True


# ---------------- recovery codes ----------------

def _norm(code):
    return re.sub(r'[^a-z0-9]', '', str(code or '').lower())


def _hash(code):
    return hashlib.sha256(('mfa-recovery:' + _norm(code)).encode()).hexdigest()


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
    h = _hash(code)
    for row in db.scalars(select(MfaRecoveryCode).where(MfaRecoveryCode.user_id == user.id, MfaRecoveryCode.used_at.is_(None))):
        if hmac.compare_digest(row.code_hash, h):
            row.used_at = now()
            return True
    return False


def recovery_left(db, user):
    from sqlalchemy import func
    return db.scalar(select(func.count()).select_from(MfaRecoveryCode).where(MfaRecoveryCode.user_id == user.id,
                                                                             MfaRecoveryCode.used_at.is_(None))) or 0


def second_factor_ok(db, user, code):
    """A TOTP code, or else one unused recovery code. Returns 'totp', 'recovery' or None."""
    if verify(user, code):
        return 'totp'
    if use_recovery_code(db, user, code):
        return 'recovery'
    return None


# ---------------- enrolment and removal ----------------

def start(user):
    """A new secret waiting for its first code (kept sealed on the account, not in the browser)."""
    secret = new_secret()
    user.mfa_pending = seal(secret, user.id)
    return secret


def pending_secret(user):
    return open_(user.mfa_pending, user.id) if user.mfa_pending else None


def confirm(db, user, code):
    """Turn the pending secret on when the code matches it. Returns the recovery codes, or None."""
    secret = pending_secret(user)
    if not secret:
        return None
    step = check_code(secret, code, None)
    if step is None:
        return None
    user.mfa_secret, user.mfa_pending, user.mfa_enabled_at, user.mfa_last_step = seal(secret, user.id), None, now(), step
    return new_recovery_codes(db, user)


def remove(db, user):
    user.mfa_secret = user.mfa_pending = user.mfa_enabled_at = user.mfa_last_step = None
    db.query(MfaRecoveryCode).filter(MfaRecoveryCode.user_id == user.id).delete(synchronize_session=False)
