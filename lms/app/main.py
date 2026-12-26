"""FastAPI application: student portal (/student), teacher portal (/teacher), login (/login)."""
import os

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from . import __version__, config, ctx
from .routes import admin, admin_courses, assist, auth, system, authoring, common, community, course_settings, courses, demo, forms, manage, materials, me, notify, peer, student, teacher, workspace, courseplan as courseplan_routes, loop, feedbackops, bank, messages as messages_routes, resources as resources_routes, officehours as officehours_routes, attendance as attendance_routes, mfa_routes, examtime as examtime_routes, release_rules as release_routes, aidrafts as aidrafts_routes
from .security import LoginRequired, MfaSetupRequired, NoCourse, PasswordChangeRequired
from .web import render

def _weak_secret(k):
    """2.12.14 (S19): too short, the example value, an obvious placeholder, or too few different characters. The local and test
    keys say so in their text and are allowed only when COOKIE_SECURE is off (plain-http development)."""
    low = (k or '').lower()
    if len(k or '') < 32 or len(set(k)) < 12 or low.startswith('change-me') or 'example' in low or 'changeme' in low:
        return True
    return config.COOKIE_SECURE and any(w in low for w in ('local-development', 'not-for-production', 'test-secret'))


if _weak_secret(config.SECRET_KEY):
    raise RuntimeError('Set SECRET_KEY to at least 32 random characters in the environment (not the example or a placeholder), '
                       'for example: python -c "import secrets; print(secrets.token_urlsafe(48))"')

def _check_mfa_vault():
    """2.12.17 (re-audit M-3, L-3): with two-step sign-in required, a missing or invalid AI_KEY_KEK would put every admin and
    teacher on a setup page that cannot work, and enrolled secrets could not be opened: refuse to start instead."""
    import logging
    from . import mfa
    if config.MFA_REQUIRED and not mfa.available():
        raise RuntimeError('MFA_REQUIRED is on but AI_KEY_KEK is missing or not a valid Fernet key: set it in the server .env '
                           '(see deploy/env.example), or set MFA_REQUIRED=0 for local development only.')
    if not config.MFA_REQUIRED and config.COOKIE_SECURE:
        logging.getLogger(__name__).warning('MFA_REQUIRED is off on a server with secure cookies: admins and teachers sign in with a password only.')


_check_mfa_vault()

app = FastAPI(title='Course LMS', version=__version__, docs_url=None, redoc_url=None, openapi_url=None)
MAX_BODY = 34 * 1024 * 1024   # just under nginx's client_max_body_size (35 MB); the admin's upload policy must fit inside it


@app.middleware('http')
async def guard(request: Request, call_next):
    ctx.set_request(request)
    request.state.course_id = request.session.get('course_id') if 'session' in request.scope else None
    from . import telemetry                     # 2.6: requests per minute for Admin > Live system grid (one pipelined Redis call)
    length = request.headers.get('content-length')
    if length and length.isdigit() and int(length) > MAX_BODY:
        telemetry.count_request(413, request.url.path)
        return PlainTextResponse('Upload too large.', status_code=413)
    try:
        response = await call_next(request)
    except Exception:
        telemetry.count_request(500, request.url.path)        # an unhandled error still counts as one
        raise
    telemetry.count_request(response.status_code, request.url.path)
    if request.url.path.startswith('/static/'):              # 2.11.1: versioned assets are immutable; anything else revalidates
        response.headers['Cache-Control'] = ('public, max-age=31536000, immutable' if request.query_params.get('v')
                                             else 'no-cache')
    elif response.headers.get('content-type', '').startswith('text/html'):
        response.headers.setdefault('Cache-Control', 'no-cache')
    response.headers.setdefault('X-Content-Type-Options', 'nosniff')
    response.headers.setdefault('X-Frame-Options', 'DENY')
    response.headers.setdefault('Referrer-Policy', 'same-origin')
    response.headers.setdefault('Content-Security-Policy',
                                "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'")
    if request.url.path.startswith(('/student', '/teacher', '/account', '/discussions', '/team', '/forms', '/reflections', '/feedback', '/messages', '/office-hours', '/attendance')):
        response.headers.setdefault('Cache-Control', 'no-store')
    if config.COOKIE_SECURE:
        response.headers.setdefault('Strict-Transport-Security', 'max-age=31536000')
    return response


# added last = runs first, so the session is ready for everything above
app.add_middleware(SessionMiddleware, secret_key=config.SECRET_KEY, session_cookie='lms_session',
                   max_age=14 * 24 * 3600,   # the admin's session timeout is checked on every request (security.current_user)
                   same_site='lax', https_only=config.COOKIE_SECURE)
app.mount('/static', StaticFiles(directory=os.path.join(os.path.dirname(__file__), 'static')), name='static')
for r in (auth.router, common.router, courses.router, admin_courses.router, course_settings.router, authoring.router, student.router, teacher.router, manage.router, admin.router, materials.router, community.router, workspace.router, forms.router, peer.router, me.router, demo.router, assist.router, system.router, notify.router, courseplan_routes.router, loop.router, feedbackops.router, bank.router, messages_routes.router, resources_routes.router, officehours_routes.router, attendance_routes.router, mfa_routes.router, examtime_routes.router, release_routes.router, aidrafts_routes.router):
    app.include_router(r)


def all_routes():
    """Every route, flat. 2.12.14: FastAPI 0.16x keeps each included router as one entry in app.routes."""
    def walk(rs):
        for r in rs:
            sub = getattr(r, 'original_router', None)
            if sub is not None:
                yield from walk(sub.routes)
            else:
                yield r
    return list(walk(app.routes))


@app.exception_handler(LoginRequired)
async def _login(request: Request, exc):
    return RedirectResponse('/login?next=' + request.url.path, status_code=303)


@app.exception_handler(NoCourse)
async def _nocourse(request: Request, exc):
    return RedirectResponse('/courses', status_code=303)


@app.exception_handler(MfaSetupRequired)
async def _mfa_setup(request: Request, exc):
    return RedirectResponse('/account/mfa', status_code=303)


@app.exception_handler(PasswordChangeRequired)
async def _pw(request: Request, exc):
    return RedirectResponse('/account/password', status_code=303)


@app.exception_handler(RequestValidationError)
async def _invalid(request: Request, exc):
    """A form field of the wrong type (a letter where a number belongs): a readable page, not raw JSON."""
    return render(request, 'error.html', status_code=400, title='Something is wrong with the form',
                  detail='A field has a value of the wrong kind (for example text where a number belongs). Go back, correct it and send it again.')


def _audit_denied(request: Request, detail):
    """2.12.14 (S21): every 403 is written to the audit log (who, which path), so denied attempts can be seen."""
    from .db import SessionLocal
    from .models import AuditLog
    from .security import client_ip
    try:
        uid = request.session.get('uid') if 'session' in request.scope else None
        with SessionLocal() as db:
            db.add(AuditLog(actor_id=uid, action='forbidden', target=request.url.path[:200], course_id=getattr(request.state, 'course_id', None),
                            detail={'method': request.method, 'detail': (detail or '')[:200]}, ip=client_ip(request)))
            db.commit()
    except Exception:                              # logging must never turn a 403 into a 500
        pass


@app.exception_handler(HTTPException)
async def _http(request: Request, exc: HTTPException):
    titles = {403: 'Not allowed', 404: 'Not found', 400: 'Something is wrong with the request', 429: 'Too many tries', 413: 'Too large'}
    detail = exc.detail if isinstance(exc.detail, str) else ''
    if exc.status_code == 404 and detail == 'Not Found':
        detail = 'This page does not exist, or you do not have access to it.'
    if exc.status_code == 403:
        _audit_denied(request, detail)
    return render(request, 'error.html', status_code=exc.status_code, title=titles.get(exc.status_code, 'Error'), detail=detail)


@app.get('/healthz', include_in_schema=False)
def healthz():
    return PlainTextResponse('ok')
