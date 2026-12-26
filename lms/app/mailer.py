"""Email in the course's academic style: HTML with both logos (inline images) plus a plain-text version.
Sent through Gmail SMTP with an App Password from the server's .env. Nothing is sent when it is not configured."""
import logging
import os
import smtplib
from email.headerregistry import Address
from email.message import EmailMessage
from email.utils import make_msgid

from . import config
from .web import templates

log = logging.getLogger('lms.mail')
OUTBOX = []          # MAIL_BACKEND=memory (tests): sent messages land here
STATIC = os.path.join(os.path.dirname(__file__), 'static')


class EmailNotConfigured(Exception):
    pass


_TEXT_ENV = None


def _text_env():
    global _TEXT_ENV
    if _TEXT_ENV is None:
        import jinja2
        _TEXT_ENV = jinja2.Environment(loader=templates.env.loader, autoescape=False)
    return _TEXT_ENV


def site_name():
    try:
        from . import policy
        return (policy.get('site') or {}).get('name') or 'Orangebd LMS'
    except Exception:
        return 'Orangebd LMS'


def allowed(to):
    return not config.MAIL_ALLOWLIST or to.lower() in config.MAIL_ALLOWLIST


COURSE_TEMPLATES = {'announcement', 'digest', 'results', 'team_invite', 'reminder', 'notice', 'message', 'reply', 'dm', 'course_invite'}


def course_band(template, ctx):
    """2.8.0: the course header band (code, title, term) for course emails; None for account emails."""
    if 'course_band' in ctx:
        return ctx['course_band']
    if template not in COURSE_TEMPLATES:
        return None
    from . import ctx as _c
    cid = ctx.get('course_id') or _c.course_id()
    if not cid:
        return None
    try:
        from .db import SessionLocal
        from .models import Course
        db = SessionLocal()
        try:
            c = db.get(Course, int(cid))
            return {'code': c.code, 'title': c.title, 'term': c.term.name if c.term else ''} if c else None
        finally:
            db.close()
    except Exception:
        return None


def course_sender(cid=None):
    """2.16.2: the display name for a course's emails: "<course title> (Orangebd LMS)"; None (the site sender) for the default
    sign-up course and outside a course."""
    from . import ctx as _c
    cid = cid or _c.course_id()
    if not cid:
        return None
    try:
        from .db import SessionLocal
        from .models import Course
        db = SessionLocal()
        try:
            c = db.get(Course, int(cid))
            if c is None or (c.settings or {}).get('signup_default'):
                return None
            return f'{c.title} (Orangebd LMS)'[:200]
        finally:
            db.close()
    except Exception:
        return None


def build(to, subject, template, from_name=None, reply_to=None, **ctx):
    from_name = from_name or course_sender(ctx.get('course_id'))
    ctx.setdefault('site_url', config.SITE_URL)
    ctx.setdefault('site_name', site_name())
    ctx['course_band'] = course_band(template, ctx)
    html_tpl = templates.get_template(f'email/{template}.html')
    text_tpl = _text_env().get_template(f'email/{template}.txt')       # plain text: no HTML escaping
    cid_mbstu, cid_obd = make_msgid(domain='agentic-se')[1:-1], make_msgid(domain='agentic-se')[1:-1]
    msg = EmailMessage()
    msg['Subject'] = subject
    # the sender is always the LMS's own account; a person can be named in the display name ("Alex via Orangebd LMS") and
    # replies can go to them (Reply-To), but no one's address is ever put in From (no spoofing)
    msg['From'] = Address(from_name or config.MAIL_FROM_NAME, addr_spec=config.SMTP_USER or 'noreply@agentic-se.local')
    msg['To'] = to
    if reply_to:
        msg['Reply-To'] = reply_to
    msg.set_content(text_tpl.render(**ctx))
    msg.add_alternative(html_tpl.render(cid_mbstu=cid_mbstu, cid_obd=cid_obd, subject=subject, **ctx), subtype='html')
    html_part = msg.get_payload()[1]
    logos = [(cid_obd, 'orangebd-logo.png')] + ([(cid_mbstu, 'mbstu-logo.png')] if ctx.get('course_band') else [])
    for cid, name in logos:                                     # 2.8.0: course emails also carry the university's logo
        with open(os.path.join(STATIC, name), 'rb') as fh:
            html_part.add_related(fh.read(), 'image', 'png', cid=f'<{cid}>', filename=name)
    return msg


def record(to, subject, template, status, error=None):
    """Email log for the admin: address, subject, result. Never the body."""
    try:
        from .db import SessionLocal
        from .models import EmailLog
        db = SessionLocal()
        try:
            db.add(EmailLog(to=to[:200], subject=subject[:300], template=template[:40], status=status, error=(error or '')[:500] or None))
            db.commit()
        finally:
            db.close()
    except Exception:
        log.exception('could not write the email log')


DEMO_DOMAIN = '@demo.example'
DEMO_CAPTURED = 'demo address: captured in the demo inbox, not sent'


def capture_demo(to, subject, template, tag=None, **ctx):
    """2.4: mail for a demo persona is stored in the demo inbox. Returns True when the address belongs to the demo (it is then never
    sent): an account of a demo environment, or any address at the reserved demo domain (second guard)."""
    from .db import SessionLocal
    from .models import DemoMail, User
    db = SessionLocal()
    try:
        u = db.query(User).filter(User.email == to).first()
        if not (u and u.demo_env_id) and not to.lower().endswith(DEMO_DOMAIN):
            return False
        if u and u.demo_env_id:
            text = _text_env().get_template(f'email/{template}.txt').render(site_url='', site_name=site_name(), **ctx)
            db.add(DemoMail(demo_env_id=u.demo_env_id, to_user_id=u.id, to_addr=to,
                            from_name=ctx.get('from_name') or course_sender(ctx.get('course_id')) or config.MAIL_FROM_NAME,
                            subject=subject[:300], text=text, template=template[:40]))
            db.commit()
        record(to, subject, tag or template, 'skipped', DEMO_CAPTURED)
        return True
    finally:
        db.close()


def send(to, subject, template, tag=None, **ctx):
    """Send now (called from the worker). Returns 'sent', 'skipped', 'captured' (demo) or raises. tag (2.16.0): what the email log
    records instead of the template name, e.g. 'ann:12' so an announcement's delivery can be shown per student."""
    if capture_demo(to, subject, template, tag=tag, **ctx):
        return 'captured'
    lt = tag or template
    if not config.email_configured():
        record(to, subject, lt, 'failed', 'email not configured')
        raise EmailNotConfigured()
    if not allowed(to):
        log.warning('mail to %s skipped: not in MAIL_ALLOWLIST', to)
        record(to, subject, lt, 'skipped', 'not in MAIL_ALLOWLIST')
        return 'skipped'
    try:
        result = _send(to, subject, template, **ctx)
    except Exception as e:
        record(to, subject, lt, 'failed', f'{type(e).__name__}: {e}')
        raise
    record(to, subject, lt, 'sent')
    return result


def _send(to, subject, template, **ctx):
    if to.lower().endswith(DEMO_DOMAIN):                     # never hand a demo address to a mail server
        raise RuntimeError('refusing to send to a demo address')
    msg = build(to, subject, template, **ctx)
    if config.MAIL_BACKEND == 'memory':
        OUTBOX.append(msg)
        return 'sent'
    with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=30) as s:
        if config.SMTP_STARTTLS:
            s.starttls()
        if config.SMTP_AUTH:
            s.login(config.SMTP_USER, config.SMTP_PASSWORD)
        s.send_message(msg)
    log.info('mail "%s" sent to %s', subject, to)
    return 'sent'


def preview_html(subject, template, **ctx):
    """2.8.0: the HTML exactly as e-mailed, for a browser (logos from /static instead of inline parts)."""
    ctx.setdefault('site_url', config.SITE_URL)
    ctx.setdefault('site_name', site_name())
    ctx['course_band'] = course_band(template, ctx)
    html = templates.get_template(f'email/{template}.html').render(cid_mbstu='cid-mbstu', cid_obd='cid-obd', subject=subject, **ctx)
    return html.replace('cid:cid-mbstu', '/static/mbstu-logo.png').replace('cid:cid-obd', '/static/orangebd-logo.png')


def preview_text(template, **ctx):
    ctx.setdefault('site_url', config.SITE_URL)
    ctx.setdefault('site_name', site_name())
    return _text_env().get_template(f'email/{template}.txt').render(**ctx)


PREVIEW_CSP = "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; frame-ancestors 'self'"
