"""Course-wide policies the admin edits at run time (stored in the settings table, cached for a few seconds).
Everything has a safe default, so a fresh install behaves exactly like before."""
import copy
import time

from . import config

DEFAULTS = {
    'course': {'name': 'Industry Practices in Agentic Software Engineering', 'code': 'CSE-AgenticSE', 'department': 'Department of CSE, MBSTU',
               'partner': 'Orangebd', 'semester_label': '2026-27'},
    'calendar': {'weeks': 14, 'holidays': []},                 # holidays: [{"date": "2027-02-21", "name": "..."}]
    'weeks': {},                                               # "1": {"visible": true, "release": "2027-01-10"}
    'policies': {'graded_attempts': 1, 'late_penalty': 10, 'max_file_mb': 10, 'max_files': 3,
                 'allowed_ext': list(config.ALLOWED_EXT), 'timezone': config.TIMEZONE},
    'access': {'signup_open': True, 'domains': ['gmail.com', 'orangebd.com', 'mbstu.ac.bd'], 'subdomains': ['mbstu.ac.bd'],
               'auto_link_roster': True, 'session_minutes': config.SESSION_HOURS * 60},
    'ai': {'enabled': True, 'draft_only': False,
           'features': {'assess': True, 'explain': True, 'feedback': True, 'questions': True, 'similarity': True, 'digest': True, 'at_risk': True}},
    'teams': [],
    'weights_locked': False,
    'site': {'name': 'Orangebd LMS', 'logo': None},            # the neutral header; courses show their own logos inside
    'llm_model': {'file': 'qwen2.5-1.5b-instruct-q4_k_m.gguf', 'alias': 'qwen2.5-1.5b-instruct'},   # AI marker (admin only)
}
AI_FEATURES = {'assess': 'AI Assessment (scores)', 'explain': 'Explain my mistake (students)', 'feedback': 'Feedback drafts',
               'questions': 'Practice-question drafts', 'similarity': 'Similarity check', 'digest': 'AI summary in the digest',
               'at_risk': 'At-risk explanations'}
KIND_FEATURE = {'reflection_feedback': 'feedback', 'rubric_suggest': 'assess', 'assess_answer': 'assess', 'assess_submission': 'assess', 'explain': 'explain', 'draft_feedback': 'feedback',
                'questions': 'questions', 'similarity': 'similarity', 'digest': 'digest', 'at_risk': 'at_risk', 'batch': 'assess'}
NGINX_BODY_MB = 35          # client_max_body_size on the server; uploads per submission must fit under it
UPLOAD_BUDGET_MB = 32       # leaves room for the form itself
_cache = {}


def _db():
    from .db import SessionLocal
    return SessionLocal()


def get(key, db=None):
    from . import ctx, settings as _s
    scoped = key in _s.COURSE_KEYS and ctx.course_id()
    ck = (key, ctx.course_id() if scoped else None)
    hit = _cache.get(ck)
    if hit and hit[0] > time.time():
        return copy.deepcopy(hit[1])
    own = db is None
    db = db or _db()
    try:
        if scoped:
            value = _s.get(db, key)
            _cache[ck] = (time.time() + 5, value)
            return copy.deepcopy(value)
        from .models import Setting
        row = db.get(Setting, key)
        value = row.value if row else None
    except Exception:
        value = None
    finally:
        if own:
            db.close()
    default = copy.deepcopy(DEFAULTS.get(key))
    if isinstance(default, dict) and isinstance(value, dict):
        default.update(value)
        value = default
    elif value is None:
        value = default
    _cache[ck] = (time.time() + 5, value)
    return copy.deepcopy(value)


def put(db, key, value, user=None):
    from . import settings
    settings.put(db, key, value, user)
    _cache.clear()


def clear():
    _cache.clear()
    from . import ctx
    ctx.reset_home()


# ---------------- convenience ----------------

def max_file_bytes():
    return int(get('policies')['max_file_mb']) * 1024 * 1024


def max_files():
    return int(get('policies')['max_files'])


def allowed_ext():
    return tuple(get('policies')['allowed_ext'])


def timezone():
    return get('policies').get('timezone') or config.TIMEZONE


def email_allowed(email):
    import re
    email = (email or '').strip().lower()
    m = re.fullmatch(r'[a-z0-9._%+-]+@([a-z0-9-]+(?:\.[a-z0-9-]+)+)', email)
    if not m:
        return False
    dom, acc = m.group(1), get('access')
    if dom in acc['domains']:
        return True
    return any(dom.endswith('.' + d) for d in acc.get('subdomains', []))


def ai_on(feature=None):
    if not config.ai_configured():
        return False
    a = get('ai')
    if not (bool(a.get('enabled')) and (feature is None or bool(a['features'].get(feature, True)))):
        return False
    from . import ctx
    if ctx.course_id():                      # a course may turn AI (or a feature) off, never on beyond the admin's limits
        ca = get('course_ai') or {}
        if ca.get('enabled') is False or ai_audience(ca) == 'off':
            return False
        if feature is not None and (ca.get('features') or {}).get(feature) is False:
            return False
    return True


AI_AUDIENCES = (('off', 'Off'), ('teachers', 'Teachers only'), ('all', 'Teachers and students'))


def ai_audience(ca=None):
    """2.12.7 (Q-9): the one AI switch of the current course: off | teachers | all. A course saved before 2.12.7 has no
    'audience': AI off maps to off, AI on to all (with its detailed switches unchanged), so nothing changes for it."""
    from . import ctx
    if ca is None:
        if not ctx.course_id():
            return 'all'
        ca = get('course_ai') or {}
    a = ca.get('audience')
    if a in dict(AI_AUDIENCES):
        return a
    return 'off' if ca.get('enabled') is False else 'all'


def ai_for(user):
    """May this person see and use AI help in the current course? Staff unless Off; students only with 'all'."""
    if user is None:
        return False
    a = ai_audience()
    if a == 'all':
        return True
    if a == 'off':
        return False
    from . import ctx
    if user.has('admin'):
        return True
    return bool(user.course_roles(ctx.course_id()) & {'faculty', 'ta'})


def n_units():
    """How many weeks (or modules) the current course has (faculty setting; default 14)."""
    try:
        return max(1, min(52, int((get('calendar') or {}).get('weeks') or 14)))
    except (TypeError, ValueError):
        return 14


def units():
    return range(1, n_units() + 1)


def unit_label(w, titled=True):
    """'Week 3' or 'Module 3', with the faculty's title when there is one: 'Week 3: Requirements with AI'."""
    st = get('structure') or {}
    from .i18n import gettext as _t                          # 2.12.6 (Q-5)
    name = _t(st.get('unit') or 'Week')
    t = (st.get('titles') or {}).get(str(w)) if titled else None
    return f'{name} {w}' + (f': {t}' if t else '')


def course_default(key):
    """A course default (faculty setting) inside the admin's limits; falls back to the admin's policy."""
    p = get('policies')
    d = get('defaults') or {}
    v = d.get(key, p.get(key))
    if key == 'graded_attempts':
        return v if v in (1, 2) else p['graded_attempts']
    if key == 'late_penalty':
        return v if isinstance(v, int) and 0 <= v <= 100 else p['late_penalty']
    return v


def week_open(week, today=None):
    """Students see a week when it is not hidden and its release date (if any) has come."""
    from datetime import date
    w = get('weeks').get(str(week)) or {}
    if w.get('visible') is False:
        return False
    rel = w.get('release')
    if rel:
        from .web import now_local
        return (today or now_local().date()) >= date.fromisoformat(rel)
    return True


def is_owner(user):
    return bool(user and config.OWNER_ADMIN_EMAIL and (user.email or '').lower() == config.OWNER_ADMIN_EMAIL)


# ---------------- 2.2 course features ----------------

FEATURES = {'materials': 'Learning materials', 'assignments': 'Assignments', 'quizzes': 'Quizzes', 'teams': 'Team formation',
            'workspace': 'Team workspace (overview, members, tasks)', 'meetings': 'Team meetings and minutes',
            'reflections': 'Reflections', 'templates': 'Fillable templates (e.g. team charter)', 'peer_feedback': 'Peer and team feedback',
            'discussions': 'Discussions', 'github': 'GitHub links (team repository field)', 'analytics': 'Analytics',
            'reminders': 'Automatic reminders (in the LMS, and by email when email is set up)'}
FEATURE_NEEDS = {'workspace': 'teams', 'meetings': 'workspace', 'peer_feedback': 'teams'}


def feature(name):
    """Is this course feature on? Outside a course: on. A feature whose prerequisite is off is off too."""
    from . import ctx
    if not ctx.course_id():
        return True
    f = get('features') or {}
    if not f.get(name, True):
        return False
    need = FEATURE_NEEDS.get(name)
    return feature(need) if need else True


def require_feature(name):
    from fastapi import HTTPException
    if not feature(name):
        raise HTTPException(404, 'This part of the course is turned off by your teacher.')
