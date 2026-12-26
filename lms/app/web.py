"""Templates and small display helpers."""
import os
from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import Request
from fastapi.templating import Jinja2Templates

from . import __version__, config, logic, quizfmt
from .security import csrf_token, pop_flash

TZ = ZoneInfo(config.TIMEZONE)   # default; the admin can change the course time zone (policy.timezone)


def tz():
    from . import policy
    try:
        return ZoneInfo(policy.timezone())
    except Exception:
        return TZ


def now_local():
    from .models import now
    return now().astimezone(tz())
templates = Jinja2Templates(directory=os.path.join(os.path.dirname(__file__), 'templates'))
from . import i18n as _i18n  # noqa: E402                     2.12.6 (Q-5): {{ _('Text') }} in templates
templates.env.add_extension('jinja2.ext.i18n')
templates.env.install_gettext_callables(_i18n.gettext, _i18n.ngettext, newstyle=False)
templates.env.globals['en_s'] = _i18n.en_s
templates.env.globals['pgettext'] = _i18n.pgettext


def _overdue(when, done=False, still_open=True):
    from . import timeline as _tl           # 2.13.0 (F5): the one overdue rule, for templates
    return _tl.is_overdue(when, done, still_open)


templates.env.globals['overdue'] = _overdue


_ICONS = {'spark': 'M12 2l2.4 5.6L20 10l-5.6 2.4L12 18l-2.4-5.6L4 10l5.6-2.4z',
          'lock': 'M17 9V7A5 5 0 0 0 7 7v2H5v13h14V9zm-8-2a3 3 0 0 1 6 0v2H9z',
          'warn': 'M1 21h22L12 2zm12-3h-2v-2h2zm0-4h-2v-4h2z'}


def icon(name):
    """2.13.2 (design system): small inline SVG icons in place of emoji (no emoji icons in the interface)."""
    from markupsafe import Markup
    return Markup(f'<svg class="ico" viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" focusable="false"><path d="{_ICONS[name]}"/></svg>')


templates.env.globals['icon'] = icon


def paginate(total, page, per=100):
    """2.13.1 (staff F12): {page, pages, per, start, end, total} for 'Showing 1–100 of N' and the pager macro."""
    pages = max(1, -(-total // per))
    page = min(max(1, page), pages)
    start = (page - 1) * per
    return {'page': page, 'pages': pages, 'per': per, 'start': start, 'end': min(start + per, total), 'total': total}
from . import textmd as _textmd  # noqa: E402
templates.env.filters['md'] = _textmd.render                # 2.12.11: teacher-written Markdown, rendered safely


def fmt_dt(d, with_time=True):
    if not d:
        return ''
    d = d.astimezone(tz())
    from . import i18n                                      # 2.12.6 (Q-5): Bangla month names for Bangla readers
    return i18n.localise_date(d.strftime('%d %b %Y, %H:%M') if with_time else d.strftime('%d %b %Y'))


def local_input(d):
    """Value for an <input type=datetime-local> in course time."""
    return d.astimezone(tz()).strftime('%Y-%m-%dT%H:%M') if d else ''


def parse_local(text):
    """Read a datetime-local value typed in course time (Asia/Dhaka) into an aware datetime."""
    text = (text or '').strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text).replace(tzinfo=tz())
    except ValueError:
        return None


def guided_next(value):
    """2.16.0: where to go back to after a step of the guided course setup (only the guide itself, never another address)."""
    v = str(value or '')
    return v if v.startswith('/teacher/course/guided') and '//' not in v and '\\' not in v else None


def _demo_step(ctx, request, G):
    g = request.session.get('demo_guide')                   # 2.12.10: the journey step, shown in a corner overlay
    if isinstance(g, list) and len(g) == 2 and G.step(g[0], g[1]):
        title, steps = G.JOURNEYS[g[0]]
        ctx['demo_step'] = {'journey': g[0], 'journey_title': title, 'n': g[1], 'total': len(steps), 'title': steps[g[1] - 1][2],
                            'text': steps[g[1] - 1][3]}


def iso_dt(text):
    try:
        return fmt_dt(datetime.fromisoformat(text)) if text else ''
    except (TypeError, ValueError):
        return text


from . import policy as _policy  # noqa: E402

templates.env.filters.update(dt=fmt_dt, isodt=iso_dt, date=lambda d: fmt_dt(d, False), local_input=local_input, size=logic.human_size,
                             num=lambda x: ('%g' % round(x, 2)) if x is not None else '–')
import functools as _ft
import hashlib as _hl
import os as _os

_STATIC = _os.path.join(_os.path.dirname(__file__), 'static')


@_ft.lru_cache(maxsize=256)
def asset(path):
    """2.11.1: /static/<path>?v=<content hash>. A new file content gives a new URL, so no browser keeps an old copy after a
    release; the server sends versioned URLs as immutable for a year."""
    path = str(path).lstrip('/')
    full = _os.path.realpath(_os.path.join(_STATIC, path))
    try:
        if not full.startswith(_os.path.realpath(_STATIC) + _os.sep):
            raise OSError
        with open(full, 'rb') as fh:
            v = _hl.sha256(fh.read()).hexdigest()[:12]
    except OSError:
        v = __version__
    return f'/static/{path}?v={v}'


templates.env.globals.update(asset=asset, version=__version__, course_site=config.COURSE_SITE, state_text=logic.STATE_TEXT,
                             type_labels=quizfmt.TYPE_LABELS, answer_text=quizfmt.answer_text, response_text=quizfmt.response_text,
                             owner_email=config.OWNER_ADMIN_EMAIL, units=_policy.units, unit=_policy.unit_label,
                             attempt_status=logic.attempt_status_text, may_void=logic.may_void,
                             feature=_policy.feature, has_team_word=_i18n.has_team_word, team_label=_i18n.team_label,
                             now=lambda: __import__('app.models', fromlist=['now']).now(),      # 2.16.0
                             late_rule_text=logic.late_rule_text, late_pct=logic.late_pct, days_late=logic.days_late)   # 2.19.0


def render(request: Request, name, status_code=200, **ctx):
    ctx.setdefault('user', getattr(request.state, 'user', None))
    ctx['csrf'] = csrf_token(request)
    ctx['demo_centre'] = config.DEMO_CENTRE                       # 2.12.10: a local presenting tool, off on the live server
    ctx['flashes'] = pop_flash(request)
    ctx['request'] = request
    from . import i18n                                      # 2.12.6 (Q-5): the person's interface language
    i18n.set_lang(i18n.for_request(request, ctx.get('user')))
    ctx['ui_lang'] = i18n.lang()
    try:                                                    # 2.12.7 (Q-9): the course's one AI switch decides what this person sees
        from . import policy as _p
        ctx.setdefault('ai_for_me', _p.ai_for(ctx.get('user')))
    except Exception:
        ctx.setdefault('ai_for_me', False)
    from . import policy
    p = policy.get('policies')
    ctx.setdefault('allowed_ext', p['allowed_ext'])
    ctx.setdefault('max_files', p['max_files'])
    ctx.setdefault('max_mb', p['max_file_mb'])
    ctx.setdefault('course', policy.get('course') if getattr(request.state, 'course_id', None) else None)
    ctx.setdefault('site', policy.get('site'))
    ctx.setdefault('view_as', request.session.get('view_as') if hasattr(request, 'session') else None)
    u = ctx.get('user')
    if u is not None and getattr(u, 'id', None) and 'notif_unread' not in ctx:      # 2.3: the bell's number on every page
        try:
            from sqlalchemy.orm import object_session
            from .notifications import unread_count
            s = object_session(u)
            ctx['notif_unread'] = unread_count(s, u) if s is not None else 0
        except Exception:
            ctx['notif_unread'] = 0
        try:                                                      # 2.11.3: the top bar's course switcher (your courses, by term)
            from sqlalchemy.orm import object_session as _os2
            from . import courses as _courses
            _s = _os2(u)
            if _s is not None and not getattr(u, 'must_change_password', False):
                ctx.setdefault('my_course_groups', _courses.grouped(_courses.my_courses(_s, u)[:30]))
        except Exception:
            ctx.setdefault('my_course_groups', [])
        try:                                                      # 2.4: the demo banner while a presenter uses a persona
            if getattr(u, 'demo_env_id', None) and request.session.get('demo_presenter'):
                from sqlalchemy.orm import object_session as _os
                from .demo import guide as _G, service as _D
                from .demo import newcourse as _NC
                s_, e_ = _os(u), None
                e_ = _D.env(s_)
                n_ = _NC.env(s_)
                if n_ is not None and u.demo_env_id == n_.id:       # 2.16.0: a persona of the new-course scenario
                    people = _NC.personas(s_, n_)
                else:
                    people = [(g, p) for g, p in _D.personas(s_, e_) if g != 'All other students'] if e_ else []
                ctx['demo_banner'] = {'role': {'faculty': 'faculty', 'ta': 'teaching assistant', 'demo_admin': 'administrator'}.get(u.role, 'student'),
                                      'personas': people}
                _demo_step(ctx, request, _G)
            elif getattr(u, 'demo_env_id', None) is None and u.has('admin') and request.session.get('demo_guide'):
                from .demo import guide as _G                       # 2.16.0: a journey step the presenter does as themself
                _demo_step(ctx, request, _G)
        except Exception:
            ctx.pop('demo_banner', None)
        try:                                                      # 2.3: the guided tour for this home page, when due
            from sqlalchemy.orm import object_session
            from . import tours
            tour = tours.HOME.get(request.url.path)
            s = object_session(u)
            if tour and s is not None and not request.session.get('view_as'):
                ctx.setdefault('tour', tours.payload(s, u, tour, request.query_params.get('tour')))
        except Exception:
            ctx.setdefault('tour', None)
    if 'session' in request.scope:      # shared pages (Materials, Discussions) keep the navigation of the portal you came from
        for pre in ('student', 'teacher', 'admin'):
            if request.url.path == '/' + pre or request.url.path.startswith('/' + pre + '/'):
                request.session['portal'] = pre
        ctx.setdefault('last_portal', request.session.get('portal'))
    return templates.TemplateResponse(request, name, ctx, status_code=status_code)
