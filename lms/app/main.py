"""FastAPI application: student portal (/student), teacher portal (/teacher), login (/login)."""
import os

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from . import __version__, config, ctx
from .routes import admin, admin_courses, assist, auth, system, authoring, common, community, course_settings, courses, demo, forms, manage, materials, me, notify, peer, student, teacher, workspace, courseplan as courseplan_routes, loop, feedbackops, bank, messages as messages_routes, resources as resources_routes, officehours as officehours_routes, attendance as attendance_routes
from .security import LoginRequired, NoCourse, PasswordChangeRequired
from .web import render

if not config.SECRET_KEY or len(config.SECRET_KEY) < 32:
    raise RuntimeError('Set SECRET_KEY (at least 32 random characters) in the environment.')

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
for r in (auth.router, common.router, courses.router, admin_courses.router, course_settings.router, authoring.router, student.router, teacher.router, manage.router, admin.router, materials.router, community.router, workspace.router, forms.router, peer.router, me.router, demo.router, assist.router, system.router, notify.router, courseplan_routes.router, loop.router, feedbackops.router, bank.router, messages_routes.router, resources_routes.router, officehours_routes.router, attendance_routes.router):
    app.include_router(r)


@app.exception_handler(LoginRequired)
async def _login(request: Request, exc):
    return RedirectResponse('/login?next=' + request.url.path, status_code=303)


@app.exception_handler(NoCourse)
async def _nocourse(request: Request, exc):
    return RedirectResponse('/courses', status_code=303)


@app.exception_handler(PasswordChangeRequired)
async def _pw(request: Request, exc):
    return RedirectResponse('/account/password', status_code=303)


@app.exception_handler(RequestValidationError)
async def _invalid(request: Request, exc):
    """A form field of the wrong type (a letter where a number belongs): a readable page, not raw JSON."""
    return render(request, 'error.html', status_code=400, title='Something is wrong with the form',
                  detail='A field has a value of the wrong kind (for example text where a number belongs). Go back, correct it and send it again.')


@app.exception_handler(HTTPException)
async def _http(request: Request, exc: HTTPException):
    titles = {403: 'Not allowed', 404: 'Not found', 400: 'Something is wrong with the request', 429: 'Too many tries', 413: 'Too large'}
    detail = exc.detail if isinstance(exc.detail, str) else ''
    if exc.status_code == 404 and detail == 'Not Found':
        detail = 'This page does not exist, or you do not have access to it.'
    return render(request, 'error.html', status_code=exc.status_code, title=titles.get(exc.status_code, 'Error'), detail=detail)


@app.get('/healthz', include_in_schema=False)
def healthz():
    return PlainTextResponse('ok')
