"""2.12.6 (Q-5): the interface in English or Bangla (বাংলা), chosen per person (users.ui_lang).

Templates use the gettext functions of Jinja's i18n extension: {{ _('Text') }}; Python code uses i18n.gettext('Text').
The Bangla catalogue is app/i18n/bn.json: {English text: Bangla text}. Bangla follows the LMS's house style: Bangla
sentences with the course's English key terms (Assignment, Quiz, Submit, Deadline, Feedback, Team…) and Latin digits.
A text with no Bangla entry falls back to English and is recorded in MISSING; tests/test_v2126.py fails the build when any
student page has an unwrapped text or a missing entry."""
import contextvars
import json
import os

LANGS = (('en', 'English'), ('bn', 'বাংলা'))
_lang = contextvars.ContextVar('ui_lang', default=None)
_HERE = os.path.dirname(__file__)
MISSING = set()
_cat = {}


def catalogue():
    if not _cat:
        with open(os.path.join(_HERE, 'bn.json'), encoding='utf-8') as fh:
            _cat.update(json.load(fh))
    return _cat


def set_lang(code):
    _lang.set(code if code in dict(LANGS) else 'en')


def lang():
    """The language set for this render, else the signed-in person's (request.state.user is shared with the endpoint's
    thread, unlike a context variable set inside a dependency), else English (worker, emails, tests without a request)."""
    v = _lang.get()
    if v:
        return v
    from .. import ctx
    r = ctx.request()
    u = getattr(getattr(r, 'state', None), 'user', None) if r is not None else None
    return for_request(r, u)


def gettext(msg):
    if lang() != 'bn' or not msg:
        return msg
    t = catalogue().get(msg)
    if t is None:
        MISSING.add(msg)
        return msg
    return t


def pgettext(context, msg):
    """A text whose Bangla depends on its use: pgettext('state', 'Open') is the quiz state (খোলা), not the button (খুলুন)."""
    if lang() != 'bn' or not msg:
        return msg
    t = catalogue().get(f'{context}|{msg}')
    if t is None:
        MISSING.add(f'{context}|{msg}')
        return msg
    return t


def ngettext(singular, plural, n):
    return gettext(singular if n == 1 else plural)


def en_s(plural, suffix='s'):
    """The English plural ending, or nothing in Bangla (Bangla does not inflect these nouns): {{ en_s(n != 1) }}."""
    return suffix if plural and lang() != 'bn' else ''


def for_user(user):
    return (getattr(user, 'ui_lang', None) or 'en') if user is not None else 'en'


COOKIE = 'ui_lang'


def for_request(request, user):
    """2.13.0 (F3): a signed-in person's own choice; before sign-in, the choice the অ/EN button stored in a cookie."""
    if user is not None and getattr(user, 'id', None):
        return for_user(user)
    v = request.cookies.get(COOKIE) if request is not None and hasattr(request, 'cookies') else None
    return v if v in dict(LANGS) else 'en'


MONTHS_BN = {'Jan': 'জানু', 'Feb': 'ফেব্রু', 'Mar': 'মার্চ', 'Apr': 'এপ্রিল', 'May': 'মে', 'Jun': 'জুন', 'Jul': 'জুলাই', 'Aug': 'আগস্ট',
             'Sep': 'সেপ্টে', 'Oct': 'অক্টো', 'Nov': 'নভে', 'Dec': 'ডিসে'}
DAYS_BN = {'Mon': 'সোম', 'Tue': 'মঙ্গল', 'Wed': 'বুধ', 'Thu': 'বৃহস্পতি', 'Fri': 'শুক্র', 'Sat': 'শনি', 'Sun': 'রবি'}


def localise_date(text):
    """'22 Dec 2026, 16:07' -> '22 ডিসে 2026, 16:07' in Bangla (CLDR bn-BD month names, Latin digits kept)."""
    if lang() != 'bn' or not text:
        return text
    for k, v in MONTHS_BN.items():
        text = text.replace(f' {k} ', f' {v} ')
    for k, v in DAYS_BN.items():
        if text.startswith(k + ' '):
            text = v + text[len(k):]
    return text


def has_team_word(name):
    """2.14.1: True when a team name already says "team" ("Team 02", "দল ৩"), so no label goes in front of it ("Team Team 02")."""
    n = (name or '').strip().lower()
    return n.startswith('team') or n.startswith('দল')


def team_label(name, word='team'):
    """The team name with the word in front only when the name does not start with it: "Team 02", "team Falcons"."""
    return name if has_team_word(name) else f'{word} {name}'


# ---------------- the build check (tests/test_v2126.py) ----------------
# Phase 1 (Q-5): the student pages. Every visible text in these templates must be inside _() and have a Bangla entry.
STUDENT_TEMPLATES = ['base.html', 'account.html', 'messages/list.html', 'messages/new.html', 'messages/thread.html',
                     'officehours/student.html', 'attendance/student.html'] + [f'student/{n}' for n in (
    '_matrix.html', '_team_nav.html', 'announcements.html', 'course.html', 'dashboard.html', 'feedback.html', 'invite_review.html',
    'progress.html', 'quiz.html', 'result.html', 'task.html', 'tasks.html', 'team.html', 'team_invite.html', 'week.html')] + [
    # 2.13.0 (F3, F12): the To-do timeline and the public pages (sign-in, sign-up, forgotten password, accessibility statement)
    'me/timeline.html', 'login.html', 'signup.html', 'forgot.html', 'accessibility.html', '_signin_footer.html', '_sketch.html',
    'me/help.html', '_divisions.html', '_coursetl.html']   # 2.14.1: the help page too; 2.14.3: the division figures in the sign-in box
PY_SOURCES = ['timeline.py', 'coursetl.py', 'routes/student.py', 'routes/messages.py', 'routes/officehours.py', 'routes/attendance.py', 'officehours.py', 'policy.py']
# texts that reach a template as data (To-do badges and groups, action buttons, the unit name)
DYNAMIC = ['Team', 'Overdue', 'Quiz', 'Draft', 'Reflection', 'Document', 'Peer feedback', 'Team task', 'Meeting', 'Assignment',
           'Office hours', 'Revise', 'Material', 'Feedback', 'Reminder', 'This week', 'Later', 'Submit it now', 'Answer',
           'Choose a team', 'Continue', 'Start', 'Open the quiz', 'Open', 'Give feedback', 'Open tasks', 'Week',
           'state|Open', 'state|Locked', 'state|Not open yet', 'state|Closed', 'state|Removed',   # quiz states (logic.STATE_TEXT)
           # 2.13.0: Timeline groups, filters and notes (timeline.py), the lock reasons (logic.submission_blocked), sign-in messages
           'Today', 'Tomorrow', 'Next week', 'Missed', 'Completed', 'Assignments', 'Quizzes', 'Reflections and documents', 'Meetings',
           'Team formation', 'submitted', 'overdue', 'missed', 'due', 'attempted', 'closed · not attempted', 'closes', 'closed', 'held',
           'starts', 'you are in a team', 'join or create a team', 'answer it', 'not started', 'draft saved', 'submitted · feedback',
           'This work has been graded, so it cannot be changed.', 'The deadline has passed and this task does not accept late work.',
           'no serious or critical violations', 'Wrong username or password.', 'This account is not active. Ask your teacher.',
           'Your account waits for a teacher to approve it.', 'Confirm your email first: open the link we sent you.',
           'Too many tries from this network. Wait 15 minutes.', 'Already in a team', 'In your team', 'Invitation pending', 'Available',
           'your learning workspace', 'your teaching workspace', 'academic operations',
           'role|student', 'role|faculty', 'role|teaching assistant', 'role|administrator']   # the demo bar   # 2.14.1: tour titles (tours.TITLES) on Help
_MSG = __import__('re').compile(r"""(?<![\w.])_t?\(\s*'((?:[^'\\]|\\.)*)'\s*\)""")


def extract():
    """Every msgid the student pages use, in order of first use."""
    import re
    root = os.path.dirname(_HERE)
    out = []
    for rel in STUDENT_TEMPLATES:
        out += [m.replace("\\'", "'") for m in _MSG.findall(open(os.path.join(root, 'templates', rel), encoding='utf-8').read())]
    for rel in PY_SOURCES:
        out += [m.replace("\\'", "'") for m in _MSG.findall(open(os.path.join(root, rel), encoding='utf-8').read())]
    out += DYNAMIC
    from .. import tours        # 2.14.2: the guided tours (steps, buttons, welcome) for every role
    out += tours.texts()
    return [m for m in dict.fromkeys(out) if re.search(r'[A-Za-z]', m)]
