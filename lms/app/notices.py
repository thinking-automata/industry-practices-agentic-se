"""2.12.17 (re-audit M-5, M-1): security notices. The account holder is emailed when how they sign in changes (password
changed or reset, two-step sign-in turned on, off or reset, the second step locked); the owner admin is also told when a
second step is locked. Demo personas and accounts without an email get nothing; tests use the in-memory outbox."""
import logging

from . import config

log = logging.getLogger(__name__)


def _when():
    from datetime import datetime
    from zoneinfo import ZoneInfo
    return datetime.now(ZoneInfo(config.TIMEZONE)).strftime('%d %b %Y, %H:%M')


def send(user, what, detail=None, request=None, to=None):
    """Queue one notice. Never raises: a notice must not break the change it reports."""
    try:
        if user is None or user.demo_env_id:
            return False
        addr = (to or user.email or '').strip()
        if not addr or not config.email_configured():
            return False
        from .jobs import enqueue
        from .security import client_ip
        enqueue('app.tasks.send_email', addr, f'Security notice: {what}', 'security',
                {'name': user.full_name if not to else 'admin', 'what': what, 'detail': detail, 'when': _when(),
                 'ip': client_ip(request) if request is not None else ''})
        return True
    except Exception:
        log.exception('security notice for user %s not queued', getattr(user, 'id', None))
        return False


def owner(user, what, detail=None, request=None):
    """The same notice to the owner admin (OWNER_ADMIN_EMAIL), about another account."""
    if not config.OWNER_ADMIN_EMAIL or (user.email or '').lower() == config.OWNER_ADMIN_EMAIL:
        return False
    return send(user, f'{what} ({user.username})', detail, request, to=config.OWNER_ADMIN_EMAIL)
