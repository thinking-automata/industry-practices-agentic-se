"""Course settings kept in the database (edited in the portals, every change audited)."""
import copy

from sqlalchemy.orm import Session

from .models import Setting, now

# From docs/course-overview.md (Assessment). Weekly graded quizzes start at 0%: teachers may give them weight.
DEFAULT_WEIGHTS = [
    {'key': 'gate1', 'label': 'Gate 1: Problem and as-is', 'weight': 15},
    {'key': 'gate2', 'label': 'Gate 2: To-be design and prototype', 'weight': 20},
    {'key': 'gate3', 'label': 'Gate 3: Working product', 'weight': 20},
    {'key': 'gate4', 'label': 'Gate 4: Demo Day', 'weight': 25},
    {'key': 'ai_log', 'label': 'AI usage log', 'weight': 5},
    {'key': 'participation', 'label': 'Participation', 'weight': 5},
    {'key': 'individual', 'label': 'Individual (viva, Git record, peer review)', 'weight': 10},
    {'key': 'quizzes', 'label': 'Weekly graded quizzes', 'weight': 0},
]
DEFAULTS = {
    'weights': DEFAULT_WEIGHTS,
    'semester': {'start': None, 'end': None},
    'digest': {'time': '08:00', 'recipients': [], 'enabled': True, 'last_sent': None},
    'weights_locked': False,
    'weeks': {},
    'calendar': {'weeks': 14, 'holidays': []},
    'teams': [],
    'insights': {'description': '', 'outcomes': '', 'co_po': '', 'syllabus': '', 'schedule': '', 'reading': '', 'policies': ''},
    'defaults': {'graded_attempts': 1, 'late_penalty': 10},
    'course_ai': {'enabled': True, 'features': {}},
    'structure': {'unit': 'Week', 'titles': {}, 'streams': []},
    # 2.1 voiding a quiz attempt (decisions LMS-D1..D5 in docs/lms-audit): a voided attempt is kept for the record, never deleted
    'attempt_rules': {'void_counts_toward_limit': False, 'void_excluded_from_grade': True, 'void_reason_required': True,
                      'student_sees_void_note': False, 'ta_may_void': False},
    # 2.1 LMS-native team forming
    'team_rules': {'self_formation': True, 'min_size': 1, 'max_size': 6, 'deadline': None, 'locked': False,
                   # 2.2: open (seat matrix: pick a free place and confirm) | invite (create, invite, ask) | teacher (teachers assign)
                   'mode': 'open', 'allow_create': True, 'allow_invite': True, 'opens_at': None, 'show_names': False,
                   'locked_teams': [], 'roles': []},
    # 2.2: what this course uses. Off = hidden from navigation and dashboards; existing records are kept.
    'features': {'materials': True, 'assignments': True, 'quizzes': True, 'teams': True, 'workspace': True, 'meetings': True,
                 'reflections': True, 'templates': True, 'peer_feedback': True, 'discussions': True, 'github': True,
                 'analytics': True, 'reminders': True},           # 2.11.4 (S9): deadline reminders on for new courses
    # 2.2: automated reminders (only when the 'reminders' feature is on); days before a deadline
    'reminders': {'team_days': 2, 'reflection_days': 1, 'feedback_days': 1},
    # 2.4: when a weekly reflection is due if its template sets no day: {'weekday': 0-6 (Monday 0), 'time': 'HH:MM'}; None = no rule
    'reflection_due': None,
    # 2.11.6 (QW-5): students may post anonymously to classmates (staff always see the name); existing anonymous posts stay so
    'discussions': {'anonymous': True},
    # 2.12.0 (Q-1): private course messages; the reply time students are told to expect (working days, Fri/Sat not counted)
    'messages': {'reply_days': 2},
    # 2.12.3 (Q-3): students book or cancel office hours up to this many hours before the start
    'office_hours': {'cutoff_hours': 2},
    # 2.12.5 (Q-7): the minimum attendance % shown to students and teachers (None = no rule); never blocks anything
    'attendance': {'min_percent': None},
    # 2.12.8 (Q-10): optional weekly check-in in the weekly reflection; named = teachers see who answered what
    'checkin': {'enabled': True, 'named': False},
    # 2.5 (Master Prompt 05): what personal AI may do in this course. Outside-provider grading is off by default (submissions are
    # restricted data); until a teacher turns it on, grading suggestions use the institution's own model.
    'ai_assistant': {'enabled': True, 'summaries': True, 'chat': True, 'planner': True, 'analytics_explain': True, 'external_grading': False},
}
# settings that belong to a course (2.0): inside a course they live in courses.settings
COURSE_KEYS = ('weights', 'weights_locked', 'digest', 'semester', 'weeks', 'calendar', 'teams', 'course', 'insights', 'defaults',
               'course_ai', 'structure', 'attempt_rules', 'team_rules', 'features', 'reminders', 'reflection_due', 'ai_assistant',
               'discussions', 'messages', 'office_hours', 'attendance', 'checkin')


def course_value(course, key):
    s = course.settings or {}
    if key == 'course':
        return {'name': course.title, 'code': course.code, 'department': course.department or '', 'institution': course.institution or '',
                'partner': s.get('partner', ''), 'semester_label': course.term.name if course.term else '', 'id': course.id,
                'logos': list((course.branding or {}).get('logos') or []), 'status': course.status, 'read_only': course.read_only(),
                'grading_until': (course.term.grading_end().strftime('%d %b %Y') if course.term and course.term.grading_open() and course.status != 'archived' else ''),
                'join_code': course.join_code, 'website': s.get('website') or (_site() if s.get('sync_repo') else '')}
    if key == 'semester':
        # 2.1: the term's dates are the course's dates (one source: read-only, My courses, Course page, digest and weeks agree)
        t = course.term
        return {'start': t.start.isoformat() if t and t.start else None, 'end': t.end.isoformat() if t and t.end else None}
    default = copy.deepcopy(DEFAULTS.get(key))
    value = copy.deepcopy(s.get(key))
    if isinstance(default, dict) and isinstance(value, dict):
        default.update(value)
        return default
    return default if value is None else value


def _site():
    from . import config
    return config.COURSE_SITE


def course_put(course, key, value):
    from sqlalchemy.orm.attributes import flag_modified
    if key == 'semester':
        return                                   # read-only: dates belong to the term (Admin > Terms)
    if key == 'course':
        course.title = value.get('name') or course.title
        course.code = value.get('code') or course.code
        course.department = value.get('department', course.department)
        course.institution = value.get('institution', course.institution)
        value = {k: value[k] for k in ('partner', 'website') if k in value}
        s = dict(course.settings or {})
        s.update(value)
    else:
        s = dict(course.settings or {})
        s[key] = value
    course.settings = s
    flag_modified(course, 'settings')


def _course(db):
    from . import ctx
    from .models import Course
    cid = ctx.course_id()
    if cid:
        return db.get(Course, cid)
    # no course in context (CLI, old single-course callers): the first course, which is course 1 after the 2.0 move
    return db.query(Course).order_by(Course.id).first()


def get(db: Session, key):
    if key in COURSE_KEYS:
        c = _course(db)
        if c:
            return course_value(c, key)
    row = db.get(Setting, key)
    return copy.deepcopy(row.value) if row else copy.deepcopy(DEFAULTS.get(key))


def put(db: Session, key, value, user=None):
    if key in COURSE_KEYS:
        c = _course(db)
        if c:
            course_put(c, key, value)
            from . import policy
            policy.clear()
            return
    row = db.get(Setting, key)
    if not row:
        row = Setting(key=key)
        db.add(row)
    row.value, row.updated_at, row.updated_by = value, now(), (user.id if user else None)


def categories(db: Session):
    """(key, label) of every weighted category, plus 'other' (not counted)."""
    # 'quizzes' is filled by graded quizzes only (grades.compute): a task put there would never count
    return [(w['key'], w['label']) for w in get(db, 'weights') if w['key'] != 'quizzes'] + [('other', 'Other (not counted in the grade)')]
