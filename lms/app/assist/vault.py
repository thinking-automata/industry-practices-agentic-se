"""Personal API keys, encrypted at rest with a key-encryption key (AI_KEY_KEK) that exists only in the server's .env.

Never logged, never returned whole: only a masked hint (last 4 characters) is shown. Without AI_KEY_KEK nothing can be
saved (fail closed). Decryption happens only inside the gateway, for the owner's own request."""
from .. import config


class VaultUnavailable(Exception):
    pass


def _keys():
    """2.12.17 (M-3): AI_KEY_KEK may hold several Fernet keys, comma-separated; the first seals new values, all of them open
    (rotate by putting a new key first, re-sealing with `python -m app.cli rotate-keys`, then dropping the old key)."""
    from cryptography.fernet import Fernet
    raw = [k.strip() for k in (config.AI_KEY_KEK or '').split(',') if k.strip()]
    if not raw:
        raise VaultUnavailable('Personal AI keys cannot be stored on this server yet: the administrator has not set the key-encryption key.')
    try:
        return [(k.encode(), Fernet(k.encode())) for k in raw]
    except (ValueError, TypeError) as e:
        raise VaultUnavailable('The server key-encryption key is not valid.') from e


def _fernet():
    from cryptography.fernet import MultiFernet
    return MultiFernet([f for _, f in _keys()])


def subkey_bytes(label: str):
    """2.12.17 (L-4): 32 bytes derived from each KEK for one purpose (HKDF-SHA256, info=label), first key first. The AI key
    vault keeps the KEK itself; two-step sign-in and its recovery codes use their own derived keys."""
    import base64
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    return [HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=label.encode()).derive(base64.urlsafe_b64decode(k))
            for k, _ in _keys()]


def subkey_fernet(label: str, legacy=False):
    """A MultiFernet of the derived keys (sealing with the first); legacy=True also opens values sealed with the KEK itself."""
    import base64
    from cryptography.fernet import Fernet, MultiFernet
    fs = [Fernet(base64.urlsafe_b64encode(b)) for b in subkey_bytes(label)]
    return MultiFernet(fs + ([f for _, f in _keys()] if legacy else []))


def available():
    try:
        _fernet()
        return True
    except VaultUnavailable:
        return False


def seal(secret: str, user_id: int) -> bytes:
    """Encrypt; the owner's id is bound into the plaintext so a row copied to another user does not decrypt for them."""
    secret = (secret or '').strip()
    if not secret or len(secret) > 512 or any(c.isspace() for c in secret):
        raise ValueError('That does not look like an API key.')
    return _fernet().encrypt(f'{user_id}:{secret}'.encode())


def open_(blob: bytes, user_id: int) -> str:
    from cryptography.fernet import InvalidToken
    try:
        uid, _, secret = _fernet().decrypt(bytes(blob)).decode().partition(':')
    except InvalidToken as e:
        raise VaultUnavailable('The stored key cannot be read; connect the provider again.') from e
    if uid != str(user_id):
        raise VaultUnavailable('This key belongs to another account.')
    return secret


def hint(secret: str) -> str:
    s = (secret or '').strip()
    return ('•' * 8 + s[-4:]) if len(s) >= 8 else '•' * 8


def redact(text: str, *secrets) -> str:
    """Remove any key from a text before it is shown or stored (provider error messages sometimes echo it)."""
    out = str(text or '')
    for s in secrets:
        if s and len(s) >= 6:
            out = out.replace(s, '[key removed]')
    return out[:500]
