"""Database tables. Content (questions) comes from the repo; the database keeps people, lock state,
attempts, grades, tasks, submissions, feedback and the audit log."""
from datetime import datetime, timezone

from sqlalchemy import (JSON, Boolean, Date, DateTime, Float, ForeignKey, Integer, LargeBinary, String, Text, UniqueConstraint, Index, BigInteger, or_)
from datetime import date
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.ext.hybrid import hybrid_property
from sqlalchemy.orm import Mapped, mapped_column, object_session, relationship

from .db import Base


def now():
    return datetime.now(timezone.utc)


ROLES = ('admin', 'faculty', 'ta', 'student')


GRADING_DAYS = 14          # LMS-042: the default grading window after a term ends


class Term(Base):
    """A semester or term, e.g. "Spring 2027". Every course offering belongs to one."""
    __tablename__ = 'terms'
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(60), unique=True)
    start: Mapped[date | None] = mapped_column(Date)
    end: Mapped[date | None] = mapped_column(Date)
    position: Mapped[int] = mapped_column(Integer, default=0)
    archived: Mapped[bool] = mapped_column(Boolean, default=False)        # archived: its courses are read-only
    grading_until: Mapped[date | None] = mapped_column(Date)              # 2.4 (LMS-042): staff may still mark until this date
    demo_env_id: Mapped[int | None] = mapped_column(ForeignKey('demo_envs.id', ondelete='RESTRICT'), index=True)   # 2.4

    def phase(self, today=None):
        """current | past | upcoming"""
        today = today or date.today()
        if self.archived or (self.end and today > self.end):
            return 'past'
        if self.start and today < self.start:
            return 'upcoming'
        return 'current'

    def grading_end(self):
        """LMS-042: the last day staff may still mark: grading_until, else the term end + 14 days."""
        from datetime import timedelta
        return self.grading_until or (self.end + timedelta(days=GRADING_DAYS) if self.end else None)

    def grading_open(self, today=None):
        """After the term: students are read-only, staff may still mark until grading_end()."""
        today = today or date.today()
        g = self.grading_end()
        return not self.archived and self.phase(today) == 'past' and g is not None and today <= g


class Course(Base):
    """One course offering (a course in a term)."""
    __tablename__ = 'courses'
    __table_args__ = (UniqueConstraint('code', 'term_id', name='uq_course_code_term'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(200))
    department: Mapped[str | None] = mapped_column(String(120))
    institution: Mapped[str | None] = mapped_column(String(120))
    term_id: Mapped[int] = mapped_column(ForeignKey('terms.id'))
    status: Mapped[str] = mapped_column(String(10), default='active')     # draft | active | archived
    join_code: Mapped[str | None] = mapped_column(String(16), unique=True)
    settings: Mapped[dict | None] = mapped_column(JSON)                    # weighting, weeks, teams, digest, insights, defaults, AI
    branding: Mapped[dict | None] = mapped_column(JSON)                    # logos shown inside the course
    cloned_from: Mapped[int | None] = mapped_column(ForeignKey('courses.id', ondelete='SET NULL'))
    demo_env_id: Mapped[int | None] = mapped_column(ForeignKey('demo_envs.id', ondelete='RESTRICT'), index=True)   # 2.4: a demo course
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    term: Mapped[Term] = relationship(foreign_keys=[term_id])

    def read_only(self, today=None):
        return self.status == 'archived' or self.term.phase(today) == 'past'


class CourseMember(Base):
    """A person's place in a course. One account, many courses; the same person can be a student in one and faculty in another."""
    __tablename__ = 'course_members'
    __table_args__ = (UniqueConstraint('course_id', 'user_id', 'role', name='uq_member_course_user_role'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey('courses.id', ondelete='CASCADE'), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'), index=True)
    role: Mapped[str] = mapped_column(String(10))                          # faculty | ta | student
    student_id: Mapped[str | None] = mapped_column(String(40))             # per-course ID; the account's ID is the default
    team: Mapped[str | None] = mapped_column(String(60))
    section: Mapped[str | None] = mapped_column(String(60))
    team_role: Mapped[str | None] = mapped_column(String(60))              # 2.2: the student's role in their team (course roles, rotating)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    # 2.12.14 (S6): a teacher linked an account that already existed (enrol by email): that never gives the teacher control of
    # the account itself (password, email, name)
    linked: Mapped[bool] = mapped_column(Boolean, default=False, server_default='false')
    # 2.18.0: a course-wide exam accommodation: every timed quiz of this course, and its window, for this student
    exam_multiplier: Mapped[float | None] = mapped_column(Float)          # 1.25, 1.5, 2
    exam_extra_minutes: Mapped[int | None] = mapped_column(Integer)
    exam_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    course: Mapped['Course'] = relationship()
    user: Mapped['User'] = relationship()


class User(Base):
    __tablename__ = 'users'
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(200), unique=True)
    email: Mapped[str | None] = mapped_column(String(200), unique=True)
    full_name: Mapped[str] = mapped_column(String(200))
    student_id_default: Mapped[str | None] = mapped_column('student_id', String(40), unique=True)   # the account's ID
    role: Mapped[str] = mapped_column(String(10), default='student')      # primary role (shown first)
    roles: Mapped[list[str]] = mapped_column(ARRAY(String(10)), default=lambda: ['student'])   # every role the user holds
    is_preview: Mapped[bool] = mapped_column(Boolean, default=False)   # staff member's own student record: left out of all class statistics
    email_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    approval: Mapped[str] = mapped_column(String(10), default='approved')   # approved | pending (self sign-up waiting for a teacher)
    team_default: Mapped[str | None] = mapped_column('team', String(60))
    section_default: Mapped[str | None] = mapped_column('section', String(60))
    password_hash: Mapped[str] = mapped_column(String(200))
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=True)
    session_version: Mapped[int] = mapped_column(Integer, default=1)
    calendar_version: Mapped[int] = mapped_column(Integer, default=0)
    ui_lang: Mapped[str] = mapped_column(String(2), default='en', server_default='en')   # 2.12.6 (Q-5): en | bn     # 2.11.9 (QW-9): raised to reset the calendar link
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    prev_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))      # 2.3: the sign-in before this one
    email_prefs: Mapped[dict | None] = mapped_column(JSON)   # 2.8: {category: False} to stop non-essential notices
    demo_env_id: Mapped[int | None] = mapped_column(ForeignKey('demo_envs.id', ondelete='RESTRICT'), index=True)   # 2.4: a demo persona
    # 2.12.15 (S22): TOTP second factor. The secret is sealed with the key-encryption key and bound to this id (app/mfa.py);
    # mfa_pending holds a secret being set up until a first code confirms it; mfa_last_step blocks replaying a used code.
    mfa_secret: Mapped[bytes | None] = mapped_column(LargeBinary)
    mfa_pending: Mapped[bytes | None] = mapped_column(LargeBinary)
    mfa_enabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    mfa_last_step: Mapped[int | None] = mapped_column(BigInteger)
    # 2.12.17 (M-1): wrong second-step codes in a row, and until when the second step is locked after too many
    mfa_failures: Mapped[int] = mapped_column(Integer, default=0, server_default='0')
    mfa_locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    @property
    def mfa_enabled(self):
        return self.mfa_secret is not None and self.mfa_enabled_at is not None

    # ---- course-aware values: inside a course they come from the person's membership, else from the account ----
    def membership(self, role=None, cid=None):
        from . import ctx
        cid = cid or ctx.course_id()
        if not cid or not self.id:
            return None
        cache = self.__dict__.setdefault('_mcache', {})
        key = (cid, role)
        if key not in cache:
            s = object_session(self)
            q = s.query(CourseMember).filter(CourseMember.course_id == cid, CourseMember.user_id == self.id) if s else None
            if q is not None and role:
                q = q.filter(CourseMember.role == role)
            rows = q.all() if q is not None else []
            rows.sort(key=lambda m: {'student': 0, 'ta': 1, 'faculty': 2}.get(m.role, 3))
            cache[key] = rows[0] if rows else None
        return cache[key]

    def _set_default(self, col, v):
        """Outside a course: change the account value, and every enrolment that still carried the old account value."""
        old = getattr(self, col + '_default')
        setattr(self, col + '_default', v)
        s = object_session(self)
        if s is not None and self.id:
            for m in s.query(CourseMember).filter(CourseMember.user_id == self.id, CourseMember.role == 'student'):
                if getattr(m, col) == old:
                    setattr(m, col, v)
        self.__dict__.pop('_mcache', None)

    def course_roles(self, cid=None):
        from . import ctx
        cid = cid or ctx.course_id()
        s = object_session(self)
        if not cid or not s:
            return set()
        return {m.role for m in s.query(CourseMember).filter(CourseMember.course_id == cid, CourseMember.user_id == self.id,
                                                             CourseMember.active.is_(True))}

    @hybrid_property
    def student_id(self):
        m = self.membership('student')
        return m.student_id if m else self.student_id_default

    @student_id.inplace.setter
    def _student_id_set(self, v):
        m = self.membership('student')
        if m:
            m.student_id = v
        else:
            self._set_default('student_id', v)

    @student_id.inplace.expression
    @classmethod
    def _student_id_expr(cls):
        return cls._member_col('student_id', cls.student_id_default)

    @classmethod
    def _member_col(cls, col, default):
        """SQL: the value on the person's student enrolment in the current course (the account value outside a course)."""
        from sqlalchemy import select as _select, func as _func
        from . import ctx
        cid = ctx.course_id()
        if not cid:
            return default
        sub = (_select(getattr(CourseMember, col)).where(CourseMember.user_id == cls.id, CourseMember.course_id == cid,
                                                         CourseMember.role == 'student').limit(1).scalar_subquery())
        return sub

    @hybrid_property
    def team(self):
        m = self.membership('student')
        return m.team if m else self.team_default

    @team.inplace.setter
    def _team_set(self, v):
        m = self.membership('student')
        if m:
            m.team = v
        else:
            self._set_default('team', v)

    @team.inplace.expression
    @classmethod
    def _team_expr(cls):
        return cls._member_col('team', cls.team_default)

    @hybrid_property
    def section(self):
        m = self.membership('student')
        return m.section if m else self.section_default

    @section.inplace.setter
    def _section_set(self, v):
        m = self.membership('student')
        if m:
            m.section = v
        else:
            self._set_default('section', v)

    @section.inplace.expression
    @classmethod
    def _section_expr(cls):
        return cls._member_col('section', cls.section_default)

    def has(self, role):
        """admin is global; faculty, ta and student are per course (the current course when there is one)."""
        from . import ctx
        if role == 'admin' or not ctx.course_id() or not self.id:
            return role in (self.roles or [self.role])
        return role in self.course_roles()

    @property
    def is_staff(self):
        return self.has('admin') or self.has('faculty')

    @property
    def is_grader(self):
        """Can open the teacher portal: faculty, admins and TAs (TAs read and mark only)."""
        return self.is_staff or self.has('ta')

    @property
    def is_student(self):
        return self.has('student')

    @classmethod
    def with_role(cls, role):
        """SQL: people with this role in the current course (admin: anywhere)."""
        from sqlalchemy import select as _select
        from . import ctx
        cid = ctx.course_id()
        if role == 'admin' or not cid:
            return cls.roles.any(role)
        return cls.id.in_(_select(CourseMember.user_id).where(CourseMember.course_id == cid, CourseMember.role == role,
                                                             CourseMember.active.is_(True)))

    @classmethod
    def in_team(cls, team):
        from sqlalchemy import select as _select
        from . import ctx
        return cls.id.in_(_select(CourseMember.user_id).where(CourseMember.course_id == ctx.course_id(), CourseMember.role == 'student',
                                                             CourseMember.team == team, CourseMember.active.is_(True)))

    @classmethod
    def staff_expr(cls):
        return or_(cls.roles.any('admin'), cls.with_role('faculty'))

    @classmethod
    def class_member(cls):
        """Students who count in class statistics, grade books and digests (not staff preview records)."""
        return cls.with_role('student') & cls.is_preview.is_(False)


class Quiz(Base):
    """One graded quiz or one practice set of a course: imported from the repo by `sync` (course 1), written in the portal or imported."""
    __tablename__ = 'quizzes'
    __table_args__ = (UniqueConstraint('course_id', 'key', name='uq_quiz_course_key'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey('courses.id', ondelete='CASCADE'), index=True)
    source: Mapped[str] = mapped_column(String(10), default='repo')      # repo | portal | import
    key: Mapped[str] = mapped_column(String(40))                         # week-01/graded, week-01/practice-1
    week: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(10))                      # graded | practice
    set_no: Mapped[int] = mapped_column(Integer, default=0)
    title: Mapped[str] = mapped_column(String(300))
    content: Mapped[dict] = mapped_column(JSON)                        # the full file, answer key included
    content_hash: Mapped[str] = mapped_column(String(64))
    source_path: Mapped[str] = mapped_column(String(300))
    is_sample: Mapped[bool] = mapped_column(Boolean, default=False)
    present: Mapped[bool] = mapped_column(Boolean, default=True)       # false when the file left the repo
    locked: Mapped[bool] = mapped_column(Boolean, default=True)
    opens_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closes_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    max_attempts: Mapped[int] = mapped_column(Integer, default=1)
    show_results: Mapped[str] = mapped_column(String(15), default='after_release')   # graded: after_release (default) | immediate
    results_released: Mapped[bool] = mapped_column(Boolean, default=False)
    release_level: Mapped[str] = mapped_column(String(6), default='full')    # score (score only) | full (score + answers + explanations)
    release_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))   # scheduled release
    notify_on_release: Mapped[bool] = mapped_column(Boolean, default=False)
    release_notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ai_enabled: Mapped[bool] = mapped_column(Boolean, default=False)       # AI assessment of written answers
    ai_mode: Mapped[str] = mapped_column(String(6), default='draft')
    # 2.17.0: a central exam: every attempt ends at closes_at (a late starter gets only the time left)
    fixed_window: Mapped[bool] = mapped_column(Boolean, default=False, server_default='false')
    audience: Mapped[list | None] = mapped_column(JSON)                  # 2.17.0: only these students (user ids); None = the class
    replaces_id: Mapped[int | None] = mapped_column(ForeignKey('quizzes.id', ondelete='SET NULL'))   # a make-up for that quiz
    pool_size: Mapped[int | None] = mapped_column(Integer)               # 2.17.0: each attempt draws this many questions at random
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class QuizAccommodation(Base):
    """2.17.0: extra minutes and/or a personal window end for one student on one quiz (separate from extra attempts)."""
    __tablename__ = 'quiz_accommodations'
    __table_args__ = (UniqueConstraint('quiz_id', 'user_id', name='uq_quiz_accommodation'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    quiz_id: Mapped[int] = mapped_column(ForeignKey('quizzes.id', ondelete='CASCADE'), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'))
    extra_minutes: Mapped[int] = mapped_column(Integer, default=0, server_default='0')
    until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str] = mapped_column(Text, default='', server_default='')
    advice: Mapped[str | None] = mapped_column(String(10))               # the integrity advisor's choice: bank | ai | same
    granted_by: Mapped[int | None] = mapped_column(ForeignKey('users.id', ondelete='SET NULL'))
    granted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=now)
    user: Mapped['User'] = relationship(foreign_keys=[user_id])


class ReleaseRule(Base):
    """2.19.0: an item (quiz, assignment, week, form) opens for a student when every condition holds (AND only).
    conditions: [{'type': 'done', 'kind': 'task'|'quiz'|'resource'|'form', 'id': n}, {'type': 'score', 'kind': 'quiz'|'task', 'id': n,
    'min': 50}, {'type': 'date', 'at': ISO}, {'type': 'team', 'team': 'Team 02'}]"""
    __tablename__ = 'release_rules'
    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey('courses.id', ondelete='CASCADE'), index=True)
    item_kind: Mapped[str] = mapped_column(String(10))                    # quiz | task | week | form
    item_id: Mapped[int] = mapped_column(Integer)                         # the week number for a week
    conditions: Mapped[list] = mapped_column(JSON, default=list)
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default='true')
    created_by: Mapped[int | None] = mapped_column(ForeignKey('users.id', ondelete='SET NULL'))
    created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=now)


class AttemptGrant(Base):
    """Extra attempts on one quiz for one student."""
    __tablename__ = 'attempt_grants'
    __table_args__ = (UniqueConstraint('quiz_id', 'user_id'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    quiz_id: Mapped[int] = mapped_column(ForeignKey('quizzes.id', ondelete='CASCADE'))
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'))
    extra: Mapped[int] = mapped_column(Integer, default=1)
    granted_by: Mapped[int | None] = mapped_column(ForeignKey('users.id'))
    granted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Attempt(Base):
    __tablename__ = 'attempts'
    __table_args__ = (Index('ix_attempts_quiz_user', 'quiz_id', 'user_id'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    quiz_id: Mapped[int] = mapped_column(ForeignKey('quizzes.id', ondelete='CASCADE'))
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'))
    number: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(12), default='in_progress')   # in_progress | submitted | voided
    snapshot: Mapped[dict] = mapped_column(JSON)                  # the quiz content as it was when the attempt started
    seed: Mapped[int] = mapped_column(Integer, default=0)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    over_time: Mapped[bool] = mapped_column(Boolean, default=False)
    draft: Mapped[dict | None] = mapped_column(JSON)                      # 2.4 (LMS-019): answers saved while working
    saved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    auto_submitted: Mapped[bool] = mapped_column(Boolean, default=False)  # the time ran out: submitted with the saved answers
    auto_points: Mapped[float] = mapped_column(Float, default=0)
    score: Mapped[float] = mapped_column(Float, default=0)
    max_score: Mapped[float] = mapped_column(Float, default=0)
    needs_grading: Mapped[bool] = mapped_column(Boolean, default=False)
    graded_by: Mapped[int | None] = mapped_column(ForeignKey('users.id'))
    graded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    feedback: Mapped[str | None] = mapped_column(Text)
    void_reason: Mapped[str | None] = mapped_column(Text)                # staff note: why it was voided (students do not see it by default)
    voided_by: Mapped[int | None] = mapped_column(ForeignKey('users.id', ondelete='SET NULL'))
    voided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    void_prev_status: Mapped[str | None] = mapped_column(String(12))     # the status before voiding, so a void can be undone
    ai_summary: Mapped[str | None] = mapped_column(Text)          # AI draft of the overall feedback (teacher reviews it)
    ai_summary_model: Mapped[str | None] = mapped_column(String(120))

    quiz: Mapped[Quiz] = relationship(foreign_keys=[quiz_id])
    user: Mapped[User] = relationship(foreign_keys=[user_id])
    answers: Mapped[list['Answer']] = relationship(back_populates='attempt', cascade='all, delete-orphan', order_by='Answer.position')

    @property
    def percent(self):
        return round(100 * self.score / self.max_score) if self.max_score else 0


class Answer(Base):
    __tablename__ = 'answers'
    __table_args__ = (UniqueConstraint('attempt_id', 'question_id'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    attempt_id: Mapped[int] = mapped_column(ForeignKey('attempts.id', ondelete='CASCADE'))
    question_id: Mapped[str] = mapped_column(String(40))
    position: Mapped[int] = mapped_column(Integer, default=0)
    response: Mapped[object] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String(10))               # correct | partial | wrong | blank | manual | graded
    auto_points: Mapped[float] = mapped_column(Float, default=0)
    manual_points: Mapped[float | None] = mapped_column(Float)    # teacher's mark; overrides auto_points when set
    max_points: Mapped[float] = mapped_column(Float, default=1)
    feedback: Mapped[str | None] = mapped_column(Text)
    ai_points: Mapped[float | None] = mapped_column(Float)
    ai_feedback: Mapped[str | None] = mapped_column(Text)
    ai_model: Mapped[str | None] = mapped_column(String(120))
    ai_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempt: Mapped[Attempt] = relationship(back_populates='answers')

    @property
    def points(self):
        return self.manual_points if self.manual_points is not None else self.auto_points


class Task(Base):
    __tablename__ = 'tasks'
    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey('courses.id', ondelete='CASCADE'), index=True)
    category: Mapped[str] = mapped_column(String(30), default='other')     # a key of the course weighting
    rubric: Mapped[str | None] = mapped_column(Text)
    rubric_hidden: Mapped[bool] = mapped_column(Boolean, default=False)    # 2.11.8 (QW-8): students see the rubric unless hidden
    rubric_data: Mapped[dict | None] = mapped_column(JSON)                  # 2.12.4 (Q-2): structured rubric (app/rubrics.py)
    ai_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    ai_mode: Mapped[str] = mapped_column(String(6), default='draft')       # draft (teacher confirms) | final
    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str] = mapped_column(Text, default='')
    week: Mapped[int | None] = mapped_column(Integer)
    target: Mapped[str] = mapped_column(String(10), default='all')        # all | team | student
    target_team: Mapped[str | None] = mapped_column(String(60))
    target_user_id: Mapped[int | None] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'))
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    opens_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))   # 2.16.0: students see it from this time (empty: now)
    work: Mapped[str] = mapped_column(String(10), default='individual', server_default='individual')   # 2.16.0: individual | team
    late_policy: Mapped[str] = mapped_column(String(10), default='allow')  # allow | penalty (flat) | daily (2.19.0) | block
    late_penalty: Mapped[int] = mapped_column(Integer, default=0)          # percent off (penalty), or percent off per day (daily)
    late_max_days: Mapped[int | None] = mapped_column(Integer)             # daily: accepted up to this many days late, then not
    max_points: Mapped[float] = mapped_column(Float, default=10)
    allow_files: Mapped[bool] = mapped_column(Boolean, default=True)
    ai_policy: Mapped[str] = mapped_column(String(20), default='course')   # 2.5: course | prohibited | clarify | brainstorm | language | disclose | open
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey('users.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    target_user: Mapped[User | None] = relationship(foreign_keys=[target_user_id])


class Submission(Base):
    __tablename__ = 'submissions'
    __table_args__ = (UniqueConstraint('task_id', 'user_id'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey('tasks.id', ondelete='CASCADE'))
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'))
    text: Mapped[str] = mapped_column(Text, default='')
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    is_late: Mapped[bool] = mapped_column(Boolean, default=False)
    late_waiver: Mapped[str | None] = mapped_column(Text)                 # 2.19.0: the teacher waived the late penalty (the reason)
    grade: Mapped[float | None] = mapped_column(Float)
    feedback: Mapped[str | None] = mapped_column(Text)
    graded_by: Mapped[int | None] = mapped_column(ForeignKey('users.id'))
    graded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ai_score: Mapped[float | None] = mapped_column(Float)
    ai_feedback: Mapped[str | None] = mapped_column(Text)
    ai_model: Mapped[str | None] = mapped_column(String(120))
    ai_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    embedding: Mapped[list | None] = mapped_column(JSON)                   # for the similarity check
    # 2.4: a teaching assistant's provisional mark; the student sees nothing until faculty approve and release it
    prov_grade: Mapped[float | None] = mapped_column(Float)
    prov_feedback: Mapped[str | None] = mapped_column(Text)
    prov_by: Mapped[int | None] = mapped_column(ForeignKey('users.id', ondelete='SET NULL'))
    prov_user: Mapped['User | None'] = relationship(foreign_keys=[prov_by], viewonly=True)
    prov_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    embedding_model: Mapped[str | None] = mapped_column(String(120))
    # 2.12.2 (Q-4): the number of the version shown here (the latest); a teacher may return it for revision with a due date
    # for this student only. returned -> the student may resubmit; earlier versions live in submission_versions.
    version: Mapped[int] = mapped_column(Integer, default=1, server_default='1')
    revision_state: Mapped[str | None] = mapped_column(String(12))            # None | returned | resubmitted
    revision_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # 2.12.4 (Q-2): {'rubric': the rubric as marked, 'version', 'picks': {criterion id: level index}, 'raw', 'max'}
    rubric_marks: Mapped[dict | None] = mapped_column(JSON)
    task: Mapped[Task] = relationship()
    user: Mapped[User] = relationship(foreign_keys=[user_id])
    files: Mapped[list['SubmissionFile']] = relationship(back_populates='submission', cascade='all, delete-orphan', order_by='SubmissionFile.id')


class SubmissionVersion(Base):
    """2.12.2 (Q-4): an earlier version of a submission, kept when the student submits again (numbered from 1). Holds what
    the student sent then, the grade and feedback it had, and, when a teacher returned it for revision, the note and the new
    due date. files: [{original_name, stored_name, size, sha256}] (the stored files are never deleted while a version names them)."""
    __tablename__ = 'submission_versions'
    __table_args__ = (UniqueConstraint('submission_id', 'number', name='uq_submission_version'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    submission_id: Mapped[int] = mapped_column(ForeignKey('submissions.id', ondelete='CASCADE'), index=True)
    number: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text, default='')
    files: Mapped[list] = mapped_column(JSON, default=list)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_late: Mapped[bool] = mapped_column(Boolean, default=False)
    grade: Mapped[float | None] = mapped_column(Float)
    feedback: Mapped[str | None] = mapped_column(Text)
    graded_by: Mapped[int | None] = mapped_column(ForeignKey('users.id', ondelete='SET NULL'))
    graded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    returned_by: Mapped[int | None] = mapped_column(ForeignKey('users.id', ondelete='SET NULL'))
    returned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    return_note: Mapped[str | None] = mapped_column(Text)
    new_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rubric_marks: Mapped[dict | None] = mapped_column(JSON)                 # 2.12.4 (Q-2)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class SubmissionFile(Base):
    __tablename__ = 'submission_files'
    id: Mapped[int] = mapped_column(primary_key=True)
    submission_id: Mapped[int] = mapped_column(ForeignKey('submissions.id', ondelete='CASCADE'))
    original_name: Mapped[str] = mapped_column(String(255))
    stored_name: Mapped[str] = mapped_column(String(255))
    size: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(String(64))
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    submission: Mapped[Submission] = relationship(back_populates='files')


class Feedback(Base):
    """A note from a teacher to one student (not tied to a submission)."""
    __tablename__ = 'feedback'
    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int | None] = mapped_column(ForeignKey('courses.id', ondelete='CASCADE'), index=True)
    student_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'))
    author_id: Mapped[int | None] = mapped_column(ForeignKey('users.id'))
    week: Mapped[int | None] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    author: Mapped[User | None] = relationship(foreign_keys=[author_id])


class AuditLog(Base):
    __tablename__ = 'audit_log'
    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int | None] = mapped_column(ForeignKey('courses.id', ondelete='SET NULL'), index=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    actor_id: Mapped[int | None] = mapped_column(ForeignKey('users.id', ondelete='SET NULL'))
    action: Mapped[str] = mapped_column(String(60))
    target: Mapped[str | None] = mapped_column(String(120))
    detail: Mapped[dict | None] = mapped_column(JSON)
    ip: Mapped[str | None] = mapped_column(String(64))
    actor: Mapped[User | None] = relationship()


class LoginFailure(Base):
    __tablename__ = 'login_failures'
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    username: Mapped[str] = mapped_column(String(200), index=True)
    ip: Mapped[str] = mapped_column(String(64), index=True)


class MfaRecoveryCode(Base):
    """2.12.15 (S22): one single-use recovery code (only its hash is stored); ten are made at enrolment or regeneration."""
    __tablename__ = 'mfa_recovery_codes'
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'), index=True)
    code_hash: Mapped[str] = mapped_column(String(64))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class UserSession(Base):
    """2.12.14 (S4): one signed-in browser. The cookie carries a random id; only its hash is stored. Logging out deletes the
    row, so a copied cookie stops working; a session also ends after SESSION_MAX_HOURS however active it is."""
    __tablename__ = 'user_sessions'
    id: Mapped[str] = mapped_column(String(64), primary_key=True)           # sha256 of the cookie's session id
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class EmailToken(Base):
    """One-time links for email verification and password reset (only a hash of the token is stored)."""
    __tablename__ = 'email_tokens'
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'), index=True)
    purpose: Mapped[str] = mapped_column(String(10))          # verify | reset
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    payload: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    user: Mapped[User] = relationship()


class Setting(Base):
    __tablename__ = 'settings'
    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    value: Mapped[object] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_by: Mapped[int | None] = mapped_column(ForeignKey('users.id', ondelete='SET NULL'))


class Announcement(Base):
    __tablename__ = 'announcements'
    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey('courses.id', ondelete='CASCADE'), index=True)
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    target: Mapped[str] = mapped_column(String(10), default='all')        # all | team
    target_team: Mapped[str | None] = mapped_column(String(60))
    send_email: Mapped[bool] = mapped_column(Boolean, default=False)
    emailed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey('users.id', ondelete='SET NULL'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    author: Mapped[User | None] = relationship()


class AIJob(Base):
    """Every AI request: what was asked, which model answered, and the result. Advisory unless a teacher says otherwise."""
    __tablename__ = 'ai_jobs'
    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int | None] = mapped_column(ForeignKey('courses.id', ondelete='CASCADE'), index=True)
    kind: Mapped[str] = mapped_column(String(30))       # assess_answer, assess_submission, explain, draft_feedback, questions, digest, at_risk, similarity
    target: Mapped[str | None] = mapped_column(String(60))
    status: Mapped[str] = mapped_column(String(10), default='queued', index=True)   # queued | running | done | failed
    requested_by: Mapped[int | None] = mapped_column(ForeignKey('users.id', ondelete='SET NULL'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    model: Mapped[str | None] = mapped_column(String(120))
    params: Mapped[dict | None] = mapped_column(JSON)
    result: Mapped[dict | None] = mapped_column(JSON)
    error: Mapped[str | None] = mapped_column(Text)


class EmailLog(Base):
    """Every email the portal tried to send: who, what, result. Never the body (it may hold links)."""
    __tablename__ = 'email_log'
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    to: Mapped[str] = mapped_column(String(200))
    subject: Mapped[str] = mapped_column(String(300))
    template: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(10))           # sent | skipped | failed
    error: Mapped[str | None] = mapped_column(String(500))


class Archive(Base):
    """A finished semester: a read-only ZIP of every grade, script and submission, made by the rollover."""
    __tablename__ = 'archives'
    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int | None] = mapped_column(ForeignKey('courses.id', ondelete='SET NULL'))
    label: Mapped[str] = mapped_column(String(60))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    created_by: Mapped[int | None] = mapped_column(ForeignKey('users.id', ondelete='SET NULL'))
    path: Mapped[str] = mapped_column(String(300))
    size: Mapped[int] = mapped_column(BigInteger, default=0)
    counts: Mapped[dict | None] = mapped_column(JSON)


class TeamInvite(Base):
    """A student's invitation to a classmate to join their team (LMS-native team forming, 2.1)."""
    __tablename__ = 'team_invites'
    __table_args__ = (Index('ix_team_invites_course_to', 'course_id', 'to_user_id'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey('courses.id', ondelete='CASCADE'))
    team: Mapped[str] = mapped_column(String(60))
    from_user_id: Mapped[int | None] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'))
    to_user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'))
    kind: Mapped[str] = mapped_column(String(8), default='invite')       # invite (a member asks a classmate) | request (a student asks to join)
    status: Mapped[str] = mapped_column(String(10), default='pending')    # pending | accepted | declined | cancelled | expired
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # 2.3: an optional note, an expiry, and the email copy's delivery state, kept apart from the invitation itself.
    # email_status: none (no email) | queued | sent (handed to the mail server; Gmail reports no delivery) | failed | skipped
    message: Mapped[str | None] = mapped_column(String(500))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    email_status: Mapped[str] = mapped_column(String(10), default='none')
    email_attempts: Mapped[int] = mapped_column(Integer, default=0)
    email_error: Mapped[str | None] = mapped_column(String(300))
    email_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    share_email: Mapped[bool] = mapped_column(Boolean, default=False)     # the inviter chose to let replies reach them
    from_user: Mapped[User | None] = relationship(foreign_keys=[from_user_id])
    to_user: Mapped[User] = relationship(foreign_keys=[to_user_id])


class Thread(Base):
    """A discussion topic or question in a course (LMS-native discussions, 2.1)."""
    __tablename__ = 'threads'
    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey('courses.id', ondelete='CASCADE'), index=True)
    author_id: Mapped[int | None] = mapped_column(ForeignKey('users.id', ondelete='SET NULL'))
    kind: Mapped[str] = mapped_column(String(10), default='question')    # question | discussion
    title: Mapped[str] = mapped_column(String(200))
    week: Mapped[int | None] = mapped_column(Integer)
    team: Mapped[str | None] = mapped_column(String(60))                 # set: only that team and the teachers see it
    pinned: Mapped[bool] = mapped_column(Boolean, default=False)
    locked: Mapped[bool] = mapped_column(Boolean, default=False)
    hidden: Mapped[bool] = mapped_column(Boolean, default=False)
    answered: Mapped[bool] = mapped_column(Boolean, default=False)       # a teacher answered (or marked it answered)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    last_post_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    author: Mapped[User | None] = relationship()
    posts: Mapped[list['Post']] = relationship(back_populates='thread', cascade='all, delete-orphan', order_by='Post.id')


class Post(Base):
    __tablename__ = 'posts'
    id: Mapped[int] = mapped_column(primary_key=True)
    thread_id: Mapped[int] = mapped_column(ForeignKey('threads.id', ondelete='CASCADE'), index=True)
    author_id: Mapped[int | None] = mapped_column(ForeignKey('users.id', ondelete='SET NULL'))
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    edited_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    hidden: Mapped[bool] = mapped_column(Boolean, default=False)         # hidden by a teacher (kept for the record)
    anonymous: Mapped[bool] = mapped_column(Boolean, default=False)      # 2.11.6: "Anonymous classmate" to students; staff see the name
    endorsed_by: Mapped[int | None] = mapped_column(ForeignKey('users.id', ondelete='SET NULL'))
    endorsed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    thread: Mapped[Thread] = relationship(back_populates='posts')
    author: Mapped[User | None] = relationship(foreign_keys=[author_id])


class BankComment(Base):
    """2.11.8 (QW-8): one saved feedback comment in a teacher's own comment bank (private to that teacher, every course)."""
    __tablename__ = 'bank_comments'
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'), index=True)
    text: Mapped[str] = mapped_column(String(2000))
    used: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Conversation(Base):
    """2.12.0 (Q-1): a private thread between one student and the course's teaching team ("Ask your teacher"), optionally about
    one item (task | quiz | week). state: open (waits for staff) | answered | closed. Kept with the course (rollover archives it)."""
    __tablename__ = 'conversations'
    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey('courses.id', ondelete='CASCADE'), index=True)
    student_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'), index=True)
    subject: Mapped[str] = mapped_column(String(200))
    about_kind: Mapped[str | None] = mapped_column(String(8))
    about_id: Mapped[int | None] = mapped_column(Integer)
    about_label: Mapped[str | None] = mapped_column(String(200))
    state: Mapped[str] = mapped_column(String(10), default='open')
    started_by: Mapped[int | None] = mapped_column(ForeignKey('users.id', ondelete='SET NULL'))
    source: Mapped[str | None] = mapped_column(String(80))                   # e.g. QW-1 group key when a teacher started it
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    last_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    waiting_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))   # first unanswered student message
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    student: Mapped[User] = relationship(foreign_keys=[student_id])


class ConversationMessage(Base):
    __tablename__ = 'conversation_messages'
    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[int] = mapped_column(ForeignKey('conversations.id', ondelete='CASCADE'), index=True)
    author_id: Mapped[int | None] = mapped_column(ForeignKey('users.id', ondelete='SET NULL'))
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    author: Mapped[User | None] = relationship(foreign_keys=[author_id])


class CourseResource(Base):
    """2.12.1 (Q-6): a file or a link a teacher adds to a week (no Git needed). kind: file | link | video (YouTube) | drive.
    Files live under UPLOAD_DIR/_materials/<course>/; only pdf, pptx, docx, images and zip, checked by content. Students mark
    them done (ProgressMark key res:<id>); required ones are in the week's steps and the To-do list. Removing hides (active)."""
    __tablename__ = 'course_resources'
    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey('courses.id', ondelete='CASCADE'), index=True)
    week: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(8))
    title: Mapped[str] = mapped_column(String(200))
    url: Mapped[str | None] = mapped_column(String(500))
    original_name: Mapped[str | None] = mapped_column(String(255))
    stored_name: Mapped[str | None] = mapped_column(String(255))
    size: Mapped[int | None] = mapped_column(Integer)
    sha256: Mapped[str | None] = mapped_column(String(64))
    required: Mapped[bool] = mapped_column(Boolean, default=False)
    position: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey('users.id', ondelete='SET NULL'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class OfficeSlot(Base):
    """2.12.3 (Q-3): an office-hour slot a teacher publishes: when, how long, in person (place) or online (link), capacity."""
    __tablename__ = 'office_slots'
    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey('courses.id', ondelete='CASCADE'), index=True)
    staff_id: Mapped[int | None] = mapped_column(ForeignKey('users.id', ondelete='SET NULL'))
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    minutes: Mapped[int] = mapped_column(Integer, default=15)
    mode: Mapped[str] = mapped_column(String(10), default='in_person')     # in_person | online
    place: Mapped[str | None] = mapped_column(String(300))                 # a room, or an https link for online
    capacity: Mapped[int] = mapped_column(Integer, default=1)
    note: Mapped[str | None] = mapped_column(String(300))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    staff: Mapped[User | None] = relationship(foreign_keys=[staff_id])


class OfficeBooking(Base):
    """2.12.3 (Q-3): one student's place in a slot. status: booked | cancelled | attended | no_show."""
    __tablename__ = 'office_bookings'
    __table_args__ = (UniqueConstraint('slot_id', 'student_id', name='uq_office_booking'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    slot_id: Mapped[int] = mapped_column(ForeignKey('office_slots.id', ondelete='CASCADE'), index=True)
    student_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'), index=True)
    note: Mapped[str | None] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(String(10), default='booked')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    marked_by: Mapped[int | None] = mapped_column(ForeignKey('users.id', ondelete='SET NULL'))
    slot: Mapped[OfficeSlot] = relationship()
    student: Mapped[User] = relationship(foreign_keys=[student_id])


class ClassSession(Base):
    """2.12.5 (Q-7): one class meeting for attendance. code: an optional 4-digit code students type within 10 minutes."""
    __tablename__ = 'class_sessions'
    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey('courses.id', ondelete='CASCADE'), index=True)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    title: Mapped[str] = mapped_column(String(120), default='Class')
    code: Mapped[str | None] = mapped_column(String(4))
    code_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    taken: Mapped[bool] = mapped_column(Boolean, default=False)          # attendance was saved at least once
    created_by: Mapped[int | None] = mapped_column(ForeignKey('users.id', ondelete='SET NULL'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class AttendanceMark(Base):
    """2.12.5 (Q-7): present | absent | late for one student in one session (one row each)."""
    __tablename__ = 'attendance'
    __table_args__ = (UniqueConstraint('session_id', 'student_id', name='uq_attendance_once'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey('class_sessions.id', ondelete='CASCADE'), index=True)
    student_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'), index=True)
    status: Mapped[str] = mapped_column(String(8), default='present')
    source: Mapped[str] = mapped_column(String(8), default='teacher')       # teacher | code
    marked_by: Mapped[int | None] = mapped_column(ForeignKey('users.id', ondelete='SET NULL'))
    marked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class CheckIn(Base):
    """2.12.8 (Q-10): the optional weekly check-in inside the weekly reflection: mood 1 (very bad) to 5 (very good) and an
    optional comment, one per student, course and week. Teachers see only the class total, and only from 3 answers."""
    __tablename__ = 'checkins'
    __table_args__ = (UniqueConstraint('course_id', 'user_id', 'week', name='uq_checkin_once'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey('courses.id', ondelete='CASCADE'), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'))
    week: Mapped[int] = mapped_column(Integer)
    mood: Mapped[int] = mapped_column(Integer)
    comment: Mapped[str | None] = mapped_column(String(500))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    user: Mapped[User] = relationship()


class ThreadMark(Base):
    """2.11.6 (QW-5): one student's "Same question" (+1) or Follow on a thread; one of each per user and thread."""
    __tablename__ = 'thread_marks'
    __table_args__ = (UniqueConstraint('thread_id', 'user_id', 'kind', name='uq_thread_mark_once'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    thread_id: Mapped[int] = mapped_column(ForeignKey('threads.id', ondelete='CASCADE'), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'))
    kind: Mapped[str] = mapped_column(String(8))                          # same | follow
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


# ---------------- 2.2: forms (reflections and fillable templates), peer feedback, team workspace ----------------

class FormTemplate(Base):
    """A fillable activity a teacher sets up once: a reflection (weekly or one-off) or a document template (e.g. team charter).
    owner 'individual' = one response per student; 'team' = one shared response per team."""
    __tablename__ = 'form_templates'
    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey('courses.id', ondelete='CASCADE'), index=True)
    kind: Mapped[str] = mapped_column(String(12), default='reflection')     # reflection | document
    title: Mapped[str] = mapped_column(String(200))
    intro: Mapped[str] = mapped_column(Text, default='')
    owner: Mapped[str] = mapped_column(String(12), default='individual')    # individual | team
    questions: Mapped[list] = mapped_column(JSON)                           # [{id, label, type, required, help, max_words, options}]
    weeks: Mapped[list | None] = mapped_column(JSON)                        # recurring: the weeks it opens in; empty/None = once
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # one-off due date (optional)
    due_days: Mapped[int | None] = mapped_column(Integer)                   # recurring: due N days after the week starts (optional)
    visibility: Mapped[str] = mapped_column(String(10), default='staff')     # staff (student + teachers) | team (+ teammates)
    graded: Mapped[bool] = mapped_column(Boolean, default=False)
    max_points: Mapped[float | None] = mapped_column(Float)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    source: Mapped[str | None] = mapped_column(String(120))                 # repo template it was made from, if any
    created_by: Mapped[int | None] = mapped_column(ForeignKey('users.id', ondelete='SET NULL'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class FormResponse(Base):
    __tablename__ = 'form_responses'
    __table_args__ = (UniqueConstraint('template_id', 'week', 'owner_key', name='uq_form_response_owner'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    template_id: Mapped[int] = mapped_column(ForeignKey('form_templates.id', ondelete='CASCADE'), index=True)
    course_id: Mapped[int] = mapped_column(ForeignKey('courses.id', ondelete='CASCADE'), index=True)
    week: Mapped[int] = mapped_column(Integer, default=0)                   # 0 = not weekly
    owner_key: Mapped[str] = mapped_column(String(80))                      # u:<user id> | t:<team name>
    user_id: Mapped[int | None] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'))   # individual: the author
    team: Mapped[str | None] = mapped_column(String(60))
    answers: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(10), default='draft')        # draft | submitted
    version: Mapped[int] = mapped_column(Integer, default=0)                # optimistic check for shared team documents
    saved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    saved_by: Mapped[int | None] = mapped_column(ForeignKey('users.id', ondelete='SET NULL'))
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    submitted_by: Mapped[int | None] = mapped_column(ForeignKey('users.id', ondelete='SET NULL'))
    feedback: Mapped[str | None] = mapped_column(Text)
    feedback_by: Mapped[int | None] = mapped_column(ForeignKey('users.id', ondelete='SET NULL'))
    feedback_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    feedback_released: Mapped[bool] = mapped_column(Boolean, default=False)
    grade: Mapped[float | None] = mapped_column(Float)
    template: Mapped[FormTemplate] = relationship()
    user: Mapped[User | None] = relationship(foreign_keys=[user_id])


class FormVersion(Base):
    """Every submitted version is kept (submission history)."""
    __tablename__ = 'form_versions'
    id: Mapped[int] = mapped_column(primary_key=True)
    response_id: Mapped[int] = mapped_column(ForeignKey('form_responses.id', ondelete='CASCADE'), index=True)
    answers: Mapped[dict] = mapped_column(JSON)
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    submitted_by: Mapped[int | None] = mapped_column(ForeignKey('users.id', ondelete='SET NULL'))


class PeerForm(Base):
    """Peer, team, course or self feedback a teacher sets up. Ratings never become marks by themselves."""
    __tablename__ = 'peer_forms'
    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey('courses.id', ondelete='CASCADE'), index=True)
    kind: Mapped[str] = mapped_column(String(10), default='peer')           # peer (each teammate) | team | course | self
    title: Mapped[str] = mapped_column(String(200))
    intro: Mapped[str] = mapped_column(Text, default='')
    dimensions: Mapped[list] = mapped_column(JSON, default=list)            # [{id, label}] rated 1..scale
    scale: Mapped[int] = mapped_column(Integer, default=5)
    prompts: Mapped[list] = mapped_column(JSON, default=list)               # [{id, label, required}] written answers
    anonymous: Mapped[bool] = mapped_column(Boolean, default=True)          # anonymous to the recipient; staff always see the author
    recipient_view: Mapped[str] = mapped_column(String(10), default='summary')   # none | summary (averages + unattributed comments)
    opens_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closes_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    week: Mapped[int | None] = mapped_column(Integer)
    released: Mapped[bool] = mapped_column(Boolean, default=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey('users.id', ondelete='SET NULL'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class PeerResponse(Base):
    __tablename__ = 'peer_responses'
    __table_args__ = (UniqueConstraint('form_id', 'from_user_id', 'to_key', name='uq_peer_response'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    form_id: Mapped[int] = mapped_column(ForeignKey('peer_forms.id', ondelete='CASCADE'), index=True)
    course_id: Mapped[int] = mapped_column(ForeignKey('courses.id', ondelete='CASCADE'), index=True)
    from_user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'))
    to_user_id: Mapped[int | None] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'))
    to_key: Mapped[str] = mapped_column(String(80))                         # u:<id> | team:<name> | course | self
    team: Mapped[str | None] = mapped_column(String(60))
    ratings: Mapped[dict] = mapped_column(JSON, default=dict)
    comments: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(10), default='draft')
    saved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    form: Mapped[PeerForm] = relationship()
    from_user: Mapped[User] = relationship(foreign_keys=[from_user_id])
    to_user: Mapped[User | None] = relationship(foreign_keys=[to_user_id])


class Meeting(Base):
    """A team meeting with agenda, attendance and minutes (2.2 team workspace)."""
    __tablename__ = 'meetings'
    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey('courses.id', ondelete='CASCADE'), index=True)
    team: Mapped[str] = mapped_column(String(60), index=True)
    title: Mapped[str] = mapped_column(String(200))
    starts_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_min: Mapped[int | None] = mapped_column(Integer)
    mode: Mapped[str] = mapped_column(String(10), default='online')         # online | in_person | hybrid
    location: Mapped[str | None] = mapped_column(String(300))
    agenda: Mapped[str] = mapped_column(Text, default='')
    facilitator_id: Mapped[int | None] = mapped_column(ForeignKey('users.id', ondelete='SET NULL'))
    recorder_id: Mapped[int | None] = mapped_column(ForeignKey('users.id', ondelete='SET NULL'))
    status: Mapped[str] = mapped_column(String(10), default='scheduled')    # scheduled | held | cancelled
    attendance: Mapped[dict] = mapped_column(JSON, default=dict)            # {user id: present | absent | apology}
    minutes: Mapped[dict] = mapped_column(JSON, default=dict)               # {summary, decisions, issues, next}
    minutes_status: Mapped[str] = mapped_column(String(10), default='none')  # none | draft | submitted
    version: Mapped[int] = mapped_column(Integer, default=0)
    created_by: Mapped[int | None] = mapped_column(ForeignKey('users.id', ondelete='SET NULL'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class TeamTask(Base):
    __tablename__ = 'team_tasks'
    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey('courses.id', ondelete='CASCADE'), index=True)
    team: Mapped[str] = mapped_column(String(60), index=True)
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default='')
    assignee_id: Mapped[int | None] = mapped_column(ForeignKey('users.id', ondelete='SET NULL'))
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(12), default='todo')         # todo | in_progress | review | done
    meeting_id: Mapped[int | None] = mapped_column(ForeignKey('meetings.id', ondelete='SET NULL'))   # an action item from a meeting
    created_by: Mapped[int | None] = mapped_column(ForeignKey('users.id', ondelete='SET NULL'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    assignee: Mapped[User | None] = relationship(foreign_keys=[assignee_id])


class Notification(Base):
    """One automated reminder or notice, at most once per (kind, key, user): reminders are idempotent."""
    __tablename__ = 'notifications'
    __table_args__ = (UniqueConstraint('kind', 'key', 'user_id', name='uq_notification_once'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int | None] = mapped_column(ForeignKey('courses.id', ondelete='CASCADE'), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'))
    kind: Mapped[str] = mapped_column(String(30))
    key: Mapped[str] = mapped_column(String(120))
    text: Mapped[str] = mapped_column(String(300))
    link: Mapped[str | None] = mapped_column(String(200))
    channel: Mapped[str] = mapped_column(String(10), default='inapp')       # inapp | email
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ProgressMark(Base):
    """A student ticks off a reading or step on a week page ('Mark as done')."""
    __tablename__ = 'progress_marks'
    __table_args__ = (UniqueConstraint('course_id', 'user_id', 'key', name='uq_progress_mark'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey('courses.id', ondelete='CASCADE'), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'))
    key: Mapped[str] = mapped_column(String(120))
    done_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class TourProgress(Base):
    """2.3: where a person is in a guided tour (one row per person and tour: student | faculty | admin)."""
    __tablename__ = 'tour_progress'
    __table_args__ = (UniqueConstraint('user_id', 'tour', name='uq_tour_progress_user_tour'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'), index=True)
    tour: Mapped[str] = mapped_column(String(20))
    version: Mapped[int] = mapped_column(Integer, default=1)
    step: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(10), default='started')     # started | completed | skipped
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    skipped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DemoEnv(Base):
    """2.4: one demonstration environment. Everything it owns hangs off this id: its users, course and term carry demo_env_id,
    and every other demo record belongs to those through foreign keys. Reset, snapshots and the demo clock select by this id."""
    __tablename__ = 'demo_envs'
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(40), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    version: Mapped[int] = mapped_column(Integer, default=1)
    stage: Mapped[str] = mapped_column(String(10), default='w06')
    anchor_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(10), default='active')
    generated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class DemoMail(Base):
    """2.4: an email the LMS would have sent to a demo persona. Demo mail never goes to SMTP; it lands here."""
    __tablename__ = 'demo_mail'
    id: Mapped[int] = mapped_column(primary_key=True)
    demo_env_id: Mapped[int] = mapped_column(ForeignKey('demo_envs.id', ondelete='CASCADE'), index=True)
    to_user_id: Mapped[int | None] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'))
    to_addr: Mapped[str] = mapped_column(String(200))
    from_name: Mapped[str | None] = mapped_column(String(200))
    subject: Mapped[str] = mapped_column(String(300))
    text: Mapped[str] = mapped_column(Text)
    template: Mapped[str | None] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    to_user: Mapped[User | None] = relationship(foreign_keys=[to_user_id])


class DemoSnapshot(Base):
    """2.4: a saved copy of everything a demo environment owns (gzip JSON), to restore a presentation state later."""
    __tablename__ = 'demo_snapshots'
    id: Mapped[int] = mapped_column(primary_key=True)
    demo_env_id: Mapped[int] = mapped_column(ForeignKey('demo_envs.id', ondelete='CASCADE'), index=True)
    name: Mapped[str] = mapped_column(String(120))
    stage: Mapped[str | None] = mapped_column(String(10))
    rows: Mapped[int | None] = mapped_column(Integer)
    size: Mapped[int | None] = mapped_column(Integer)
    data: Mapped[bytes] = mapped_column(LargeBinary)
    created_by: Mapped[int | None] = mapped_column(ForeignKey('users.id', ondelete='SET NULL'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


# ---------------- 2.5 the LMS assistant (Master Prompt 05) ----------------

class AIEndpoint(Base):
    """An OpenAI-compatible endpoint an administrator approved (https, public address; checked again on every request)."""
    __tablename__ = 'ai_endpoints'
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    base_url: Mapped[str] = mapped_column(String(300))
    host: Mapped[str] = mapped_column(String(200))
    zero_cost_note: Mapped[str | None] = mapped_column(String(300))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    approved_by: Mapped[int | None] = mapped_column(ForeignKey('users.id', ondelete='SET NULL'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class AIConnection(Base):
    """One user's own AI provider. The key is encrypted (assist.vault); only a masked hint is ever shown."""
    __tablename__ = 'ai_connections'
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'), unique=True)
    provider: Mapped[str] = mapped_column(String(20))                    # openrouter | github | custom
    endpoint_id: Mapped[int | None] = mapped_column(ForeignKey('ai_endpoints.id', ondelete='SET NULL'))
    model: Mapped[str | None] = mapped_column(String(200))
    key_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    key_hint: Mapped[str | None] = mapped_column(String(20))
    language: Mapped[str] = mapped_column(String(8), default='en')       # en | bn
    features: Mapped[dict | None] = mapped_column(JSON)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    strict: Mapped[bool] = mapped_column(Boolean, default=True)          # strict zero-cost: always on in 2.5 (the form cannot turn it off)
    consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(20), default='new')       # new | connected | invalid | quota | unverified | error
    last_error: Mapped[str | None] = mapped_column(String(300))
    price: Mapped[dict | None] = mapped_column(JSON)                     # the pricing the provider reported when last checked
    price_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class AIUsage(Base):
    """One attempted AI request: outcome, tokens, cost evidence. Never the key, never the prompt or the answer."""
    __tablename__ = 'ai_usage'
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'), index=True)
    course_id: Mapped[int | None] = mapped_column(ForeignKey('courses.id', ondelete='CASCADE'))
    provider: Mapped[str] = mapped_column(String(20))
    model: Mapped[str | None] = mapped_column(String(200))
    feature: Mapped[str] = mapped_column(String(30))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    ok: Mapped[bool] = mapped_column(Boolean, default=False)
    outcome: Mapped[str] = mapped_column(String(30))                     # ok | invalid_output | blocked_* | quota | auth | unavailable | timeout
    in_tokens: Mapped[int | None] = mapped_column(Integer)
    out_tokens: Mapped[int | None] = mapped_column(Integer)
    cost_status: Mapped[str] = mapped_column(String(20))                 # verified_zero | priced_zero | unknown | blocked
    reported_cost: Mapped[str | None] = mapped_column(String(20))
    duration_ms: Mapped[int | None] = mapped_column(Integer)


class AICache(Base):
    """An AI-phrased text, reused while the facts it phrased are unchanged (keyed by user, course, feature, data version)."""
    __tablename__ = 'ai_cache'
    __table_args__ = (UniqueConstraint('user_id', 'course_id', 'feature', 'version', name='uq_ai_cache'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'))
    course_id: Mapped[int | None] = mapped_column(ForeignKey('courses.id', ondelete='CASCADE'))
    feature: Mapped[str] = mapped_column(String(30))
    version: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict] = mapped_column(JSON)
    model: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class AIMessage(Base):
    __tablename__ = 'ai_messages'
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'), index=True)
    course_id: Mapped[int | None] = mapped_column(ForeignKey('courses.id', ondelete='CASCADE'))
    role: Mapped[str] = mapped_column(String(10))                        # user | assistant
    text: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(20), default='builtin')   # builtin | ai | blocked
    links: Mapped[list | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class StudyPlan(Base):
    __tablename__ = 'study_plans'
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'), unique=True)
    availability: Mapped[dict | None] = mapped_column(JSON)               # {"mon": 120, ...} minutes
    session_minutes: Mapped[int] = mapped_column(Integer, default=45)
    plan: Mapped[list | None] = mapped_column(JSON)
    done: Mapped[list | None] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class AIModelHealth(Base):
    """2.5.6: shared health of one free model, from real requests only (no user data, no keys)."""
    __tablename__ = 'ai_model_health'
    model: Mapped[str] = mapped_column(String(200), primary_key=True)
    ok: Mapped[int] = mapped_column(Integer, default=0)
    fail: Mapped[int] = mapped_column(Integer, default=0)
    empty: Mapped[int] = mapped_column(Integer, default=0)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    last_ok_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_busy_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_policy_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cooldown_s: Mapped[int] = mapped_column(Integer, default=0)
    cooldown_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Notice(Base):
    """2.8: a message an administrator sent through Admin › Notify (one email per recipient, never a shared To/Cc)."""
    __tablename__ = 'notices'
    id: Mapped[int] = mapped_column(primary_key=True)
    category: Mapped[str] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    link: Mapped[str | None] = mapped_column(String(500))
    link_label: Mapped[str | None] = mapped_column(String(80))
    audience: Mapped[dict] = mapped_column(JSON)
    course_id: Mapped[int | None] = mapped_column(ForeignKey('courses.id', ondelete='SET NULL'))
    status: Mapped[str] = mapped_column(String(12), default='draft')        # draft | sending | done
    ai_draft: Mapped[dict | None] = mapped_column(JSON)
    created_by: Mapped[int | None] = mapped_column(ForeignKey('users.id', ondelete='SET NULL'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class NoticeRecipient(Base):
    __tablename__ = 'notice_recipients'
    id: Mapped[int] = mapped_column(primary_key=True)
    notice_id: Mapped[int] = mapped_column(ForeignKey('notices.id', ondelete='CASCADE'), index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey('users.id', ondelete='SET NULL'))
    email: Mapped[str | None] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(10), default='queued')        # queued | sent | failed | skipped
    error: Mapped[str | None] = mapped_column(String(300))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class FeedbackReply(Base):
    """2.11 (QW-2): one message in the thread on a feedback item (note | submission | attempt | response). Private to the
    student and the course staff. seen_at: when the other side opened the thread after it was written."""
    __tablename__ = 'feedback_replies'
    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey('courses.id', ondelete='CASCADE'))
    item: Mapped[str] = mapped_column(String(12))
    item_id: Mapped[int] = mapped_column(Integer)
    student_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'))
    author_id: Mapped[int | None] = mapped_column(ForeignKey('users.id', ondelete='SET NULL'))
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    author: Mapped[User | None] = relationship(foreign_keys=[author_id])


class AnswerVote(Base):
    """2.11.2: 👍/👎 on one assistant answer (one per user per answer; it can be changed). No personal data beyond the vote."""
    __tablename__ = 'answer_votes'
    __table_args__ = (UniqueConstraint('message_id', 'user_id', name='uq_answer_vote_once'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    message_id: Mapped[int] = mapped_column(ForeignKey('ai_messages.id', ondelete='CASCADE'))
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'))
    vote: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str | None] = mapped_column(String(20))
    comment: Mapped[str | None] = mapped_column(String(1000))
    qhash: Mapped[str | None] = mapped_column(String(32))
    source: Mapped[str | None] = mapped_column(String(12))
    model: Mapped[str | None] = mapped_column(String(200))
    role: Mapped[str | None] = mapped_column(String(24))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PageFeedback(Base):
    """2.11.2: "Was this page helpful?" from the Feedback tab on every page."""
    __tablename__ = 'page_feedback'
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey('users.id', ondelete='SET NULL'))
    role: Mapped[str | None] = mapped_column(String(24))
    path: Mapped[str | None] = mapped_column(String(200))
    helpful: Mapped[bool] = mapped_column(Boolean)
    comment: Mapped[str | None] = mapped_column(String(1000))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# 2.12.17 (M-2): whenever an account's session_version changes (password change or reset, sign out everywhere, role or
# account changes, an admin reset), a second-factor secret that was being set up is thrown away: whoever saw it must not
# be able to wait for the owner to scan it.
from sqlalchemy import event as _event  # noqa: E402
from sqlalchemy.orm import Session as _OrmSession  # noqa: E402
from sqlalchemy.orm.attributes import get_history as _history  # noqa: E402


@_event.listens_for(_OrmSession, 'before_flush')
def _drop_pending_mfa(session, flush_context, instances):
    for obj in list(session.dirty):
        if isinstance(obj, User) and obj.mfa_pending is not None and _history(obj, 'session_version').has_changes():
            obj.mfa_pending = None
