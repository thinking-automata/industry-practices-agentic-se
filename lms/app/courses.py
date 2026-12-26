"""Courses, terms and enrolments: one account per person, many courses, a role in each.

A person's role in a course lives in course_members (user, course, role). The account keeps a global `roles` list too:
admin is global, and the other roles there only say "this person is faculty/TA/student somewhere" (used outside a course).
"""
import secrets
import string

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import Course, CourseMember, Term, User, now

COURSE_ROLES = ('faculty', 'ta', 'student')


def join_code():
    return ''.join(secrets.choice(string.ascii_uppercase.replace('O', '').replace('I', '') + '23456789') for _ in range(8))


def join_blocked(db: Session, user: User, course=None):
    """Why this person may not join a course with a student join code (None = may join). The single rule for the
    My courses page and for POST /courses/join. Join codes are for students: admins manage enrolments on Admin > Courses,
    and teaching staff are added by an admin. A teacher who is also a student somewhere may still join as a student,
    but never a course they teach."""
    if user.has('admin'):
        return 'Join codes are for students. As an admin, add people to a course on Admin > Courses.'
    held = {m.role: m.course_id for m in db.scalars(select(CourseMember).where(CourseMember.user_id == user.id, CourseMember.active.is_(True)))}
    roles = set(held)
    if roles and 'student' not in roles:
        return 'Join codes are for students. To teach another course, ask the admin to add you to it.'
    if course is not None and db.scalar(select(func.count()).select_from(CourseMember).where(
            CourseMember.user_id == user.id, CourseMember.course_id == course.id, CourseMember.role.in_(('faculty', 'ta')))):
        return 'You teach this course, so you cannot join it as a student.'
    if course is not None and db.scalar(select(func.count()).select_from(CourseMember).where(
            CourseMember.user_id == user.id, CourseMember.course_id == course.id, CourseMember.role == 'student', CourseMember.active.is_(False))):
        return 'Your teacher removed you from this course. Ask them if you should be in it again.'
    return None


STARTER_WEIGHTS = [{'key': 'assignments', 'label': 'Assignments', 'weight': 40}, {'key': 'midterm', 'label': 'Mid-term examination', 'weight': 20},
                   {'key': 'final', 'label': 'Final examination', 'weight': 40}, {'key': 'quizzes', 'label': 'Weekly graded quizzes', 'weight': 0}]


def new_course(db: Session, **kw):
    c = Course(**kw)
    if not c.join_code:
        c.join_code = join_code()
        while db.scalar(select(Course.id).where(Course.join_code == c.join_code)):
            c.join_code = join_code()
    c.settings = dict(c.settings or {})
    # 2.16.2: a new course starts with a neutral weighting, not course 1's gates (a clone keeps its source's weighting)
    c.settings.setdefault('weights', [dict(w) for w in STARTER_WEIGHTS])
    c.branding = dict(c.branding or {})
    db.add(c)
    db.flush()
    return c


def term_by_name(db: Session, name):
    return db.scalar(select(Term).where(func.lower(Term.name) == (name or '').strip().lower()))


def sync_roles(user: User, db: Session):
    """Keep the account's global roles list = admin (if held) + every role the person has in any course."""
    held = {m.role for m in db.scalars(select(CourseMember).where(CourseMember.user_id == user.id, CourseMember.active.is_(True)))}
    roles = [r for r in ('admin',) if r in (user.roles or [])] + [r for r in COURSE_ROLES if r in held]
    if not roles:
        roles = ['student'] if 'student' in (user.roles or []) else list(user.roles or ['student'])
    user.roles = roles
    user.role = 'admin' if 'admin' in roles else roles[0]


def enrol(db: Session, user: User, course_id, role='student', student_id=None, team=None, section=None):
    """Add (or reactivate) the person's role in a course. Idempotent: never a second row for the same role."""
    if role not in COURSE_ROLES:
        raise ValueError(role)
    c = db.get(Course, course_id)
    if c is not None and (user.demo_env_id or None) != (c.demo_env_id or None):
        raise ValueError('Demo accounts and real accounts are never enrolled across the demo boundary.')
    m = db.scalar(select(CourseMember).where(CourseMember.course_id == course_id, CourseMember.user_id == user.id,
                                             CourseMember.role == role))
    created = m is None
    if created:
        m = CourseMember(course_id=course_id, user_id=user.id, role=role)
        db.add(m)
    m.active = True
    if role == 'student':
        m.student_id = student_id or m.student_id or user.student_id_default
        if team is not None:
            m.team = team or None
        if section is not None:
            m.section = section or None
    db.flush()
    user.__dict__.pop('_mcache', None)
    sync_roles(user, db)
    return m, created


def unenrol(db: Session, user: User, course_id, role):
    db.query(CourseMember).filter(CourseMember.course_id == course_id, CourseMember.user_id == user.id, CourseMember.role == role).delete()
    db.flush()
    user.__dict__.pop('_mcache', None)
    sync_roles(user, db)


def memberships(db: Session, user: User):
    return list(db.scalars(select(CourseMember).where(CourseMember.user_id == user.id, CourseMember.active.is_(True))))


def my_courses(db: Session, user: User, all_for_admin=False):
    """[(course, [roles])] the person belongs to (admins: every course when all_for_admin)."""
    roles = {}
    for m in memberships(db, user):
        roles.setdefault(m.course_id, []).append(m.role)
    if all_for_admin and user.has('admin'):
        ids = list(db.scalars(select(Course.id)))
    else:
        ids = list(roles)
    if not ids:
        return []
    cs = list(db.scalars(select(Course).where(Course.id.in_(ids))))
    return [(c, sorted(roles.get(c.id, []), key=COURSE_ROLES.index)) for c in cs if c.status != 'draft' or user.has('admin') or 'faculty' in roles.get(c.id, [])]


PHASE_ORDER = {'current': 0, 'past': 1, 'upcoming': 2}


def grouped(items):
    """Group (course, roles) by term phase: current, then past (newest first), then upcoming. Returns [(label, [(term, [(course, roles)])])]."""
    by_term = {}
    for c, roles in items:
        by_term.setdefault(c.term, []).append((c, roles))
    out = {'current': [], 'past': [], 'upcoming': []}
    for t, rows in by_term.items():
        rows.sort(key=lambda x: (x[0].code, x[0].id))
        out[course_phase(rows[0][0])].append((t, rows))
    out['current'].sort(key=lambda x: (-(x[0].position or 0), x[0].name))
    out['past'].sort(key=lambda x: (x[0].end or x[0].start or now().date(), x[0].position or 0), reverse=True)
    out['upcoming'].sort(key=lambda x: (x[0].start or now().date(), x[0].position or 0))
    return [(k.title(), out[k]) for k in ('current', 'past', 'upcoming') if out[k]]


def course_phase(c: Course):
    if c.status == 'archived' or (c.term and c.term.archived):
        return 'past'
    return c.term.phase() if c.term else 'current'


def by_code(db: Session, code, term=None):
    q = select(Course).where(func.lower(Course.code) == (code or '').strip().lower())
    if term is not None:
        q = q.where(Course.term_id == term.id)
    return list(db.scalars(q.order_by(Course.id.desc())))


def user_by_email(db: Session, email):
    return db.scalar(select(User).where(func.lower(User.email) == (email or '').strip().lower())) if email else None


def clone(db: Session, src: Course, term: Term, code=None, keep_faculty=True, take_sync=False):
    """A new offering of a course in another term: same structure, settings, insights and content; no students or results."""
    from .models import Quiz
    c = new_course(db, code=code or src.code, title=src.title, department=src.department, institution=src.institution, term_id=term.id,
                   status='draft', settings={k: v for k, v in (src.settings or {}).items() if k not in ('digest_last_sent', 'sync_status')},
                   branding=dict(src.branding or {}), cloned_from=src.id)
    # only one offering follows the private repo: the new one takes it over when asked (a new term of course 1)
    c.settings['sync_repo'] = bool(take_sync and (src.settings or {}).get('sync_repo'))
    c.settings['signup_default'] = bool(take_sync and (src.settings or {}).get('signup_default'))
    if take_sync:
        s = dict(src.settings or {})
        s['sync_repo'] = s['signup_default'] = False
        src.settings = s
    for q in db.scalars(select(Quiz).where(Quiz.course_id == src.id)):
        db.add(Quiz(course_id=c.id, source=q.source if (q.source != 'repo' or c.settings['sync_repo']) else 'portal', key=q.key, week=q.week, kind=q.kind,
                    set_no=q.set_no, title=q.title, content=q.content, content_hash=q.content_hash, source_path=q.source_path,
                    is_sample=q.is_sample, present=True, locked=True, max_attempts=q.max_attempts, show_results=q.show_results,
                    release_level=q.release_level))
    from .models import CourseResource                     # 2.12.1 (Q-6): files and links go with the course (same stored file)
    for r in db.scalars(select(CourseResource).where(CourseResource.course_id == src.id, CourseResource.active.is_(True))):
        db.add(CourseResource(course_id=c.id, week=r.week, kind=r.kind, title=r.title, url=r.url, original_name=r.original_name,
                              stored_name=r.stored_name, size=r.size, sha256=r.sha256, required=r.required, position=r.position,
                              created_by=r.created_by))
    if keep_faculty:
        for m in db.scalars(select(CourseMember).where(CourseMember.course_id == src.id, CourseMember.role.in_(('faculty', 'ta')))):
            db.add(CourseMember(course_id=c.id, user_id=m.user_id, role=m.role))
    db.flush()
    return c
