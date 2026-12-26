"""The rules of the course: who may open which quiz, attempt limits, grading, tasks and progress.
Every rule is checked here on the server; pages only display the outcome."""
import hashlib
import statistics
import os
import re
import secrets
import uuid
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from . import config, policy, quizfmt
from .models import Answer, Attempt, AttemptGrant, Quiz, Submission, SubmissionFile, Task, User, now

# ---------------- quizzes ----------------


def quiz_state(quiz: Quiz, t=None):
    """open | locked | not_open | closed | removed"""
    t = t or now()
    if not quiz.present:
        return 'removed'
    if quiz.locked:
        return 'locked'
    if quiz.opens_at and t < quiz.opens_at:
        return 'not_open'
    if quiz.closes_at and t > quiz.closes_at:
        return 'closed'
    return 'open'


STATE_TEXT = {'open': 'Open', 'locked': 'Locked', 'not_open': 'Not open yet', 'closed': 'Closed', 'removed': 'Removed'}


def attempts_allowed(db: Session, quiz: Quiz, user: User):
    extra = db.scalar(select(AttemptGrant.extra).where(AttemptGrant.quiz_id == quiz.id, AttemptGrant.user_id == user.id)) or 0
    return quiz.max_attempts + extra


def attempts_of(db: Session, quiz: Quiz, user: User, include_void=False):
    q = select(Attempt).where(Attempt.quiz_id == quiz.id, Attempt.user_id == user.id)
    if not include_void:
        q = q.where(Attempt.status != 'voided')
    return list(db.scalars(q.order_by(Attempt.number)))


def attempt_rules():
    """The course's rules for voided attempts (faculty setting, defaults in settings.DEFAULTS['attempt_rules'])."""
    return policy.get('attempt_rules')


def attempts_used(db: Session, quiz: Quiz, user: User):
    """Attempts that use up the student's allowance. Voided ones do not, unless the course says they do."""
    return len(attempts_of(db, quiz, user, include_void=bool(attempt_rules().get('void_counts_toward_limit'))))


def counts_for_grade(a: Attempt):
    """A submitted attempt counts toward grades; a voided one only if the course chose to keep voided attempts in the grade."""
    if a.status == 'submitted':
        return True
    return a.status == 'voided' and a.void_prev_status == 'submitted' and not attempt_rules().get('void_excluded_from_grade', True)


def graded_attempt_filter():
    """SQL version of counts_for_grade."""
    if attempt_rules().get('void_excluded_from_grade', True):
        return Attempt.status == 'submitted'
    return or_(Attempt.status == 'submitted', (Attempt.status == 'voided') & (Attempt.void_prev_status == 'submitted'))


def may_void(user: User):
    """Faculty and admins void attempts; a TA only when the course allows it."""
    return user.is_staff or (user.has('ta') and bool(attempt_rules().get('ta_may_void')))


def void_attempt(db: Session, attempt_id: int, user: User, reason: str):
    """Void one attempt. Returns (attempt, message); attempt is None when nothing changed. The attempt and its answers are kept."""
    reason = (reason or '').strip()[:2000]
    rules = attempt_rules()
    if rules.get('void_reason_required', True) and len(reason) < 5:
        return None, 'Give a reason of at least 5 characters (it is kept in the audit log).'
    a = db.scalar(select(Attempt).where(Attempt.id == attempt_id).with_for_update())   # two teachers at once: one wins
    if a is None:
        return None, 'This attempt does not exist.'
    if a.status == 'voided':
        return None, 'This attempt was already voided. Nothing changed.'
    a.void_prev_status, a.status = a.status, 'voided'
    a.void_reason, a.voided_by, a.voided_at = reason or None, user.id, now()
    return a, 'Attempt voided.'


def restore_attempt(db: Session, attempt_id: int, user: User):
    """Undo a void: the attempt counts again exactly as before. Refused if it would give the student two attempts in progress."""
    a = db.scalar(select(Attempt).where(Attempt.id == attempt_id).with_for_update())
    if a is None or a.status != 'voided':
        return None, 'Only a voided attempt can be restored.'
    prev = a.void_prev_status or ('submitted' if a.submitted_at else 'in_progress')
    if prev == 'in_progress' and db.scalar(select(func.count()).select_from(Attempt).where(
            Attempt.quiz_id == a.quiz_id, Attempt.user_id == a.user_id, Attempt.status == 'in_progress')):
        return None, 'The student has another attempt in progress, so this one cannot be restored now.'
    if not attempt_rules().get('void_counts_toward_limit'):
        from .models import Quiz as _Q
        q, u = db.get(_Q, a.quiz_id), db.get(User, a.user_id)
        if attempts_used(db, q, u) + 1 > attempts_allowed(db, q, u):
            return None, ('The student has used their attempts since this void, so undoing it would give them more attempts than '
                          'allowed. Grant an extra attempt on the quiz page first if both should count, or void the newer attempt.')
    a.status, a.void_prev_status = prev, None
    a.voided_by = a.voided_at = None
    if prev == 'submitted':
        recompute(a)
    return a, 'Void undone: the attempt counts again.'


def attempt_status_text(a: Attempt, for_student=False):
    """One wording for an attempt's state everywhere (teacher tables, student pages, exports)."""
    if a.status == 'voided':
        return 'Voided'
    if a.status == 'in_progress':
        return 'In progress'
    if a.needs_grading:
        return 'Submitted, awaiting marking'
    return 'Submitted'


def released(quiz: Quiz, t=None):
    """A graded quiz's results are out: released now, or its scheduled release time has passed."""
    return bool(quiz.results_released or (quiz.release_at and (t or now()) >= quiz.release_at))


def results_visible(quiz: Quiz, t=None):
    """Students may see their score. Practice: always. Graded: only when the teacher chose 'immediate' or released it."""
    return quiz.kind == 'practice' or quiz.show_results == 'immediate' or released(quiz, t)


def answers_visible(quiz: Quiz, t=None, attempts_left=0):
    """Students may see correct answers, explanations and per-question marks and feedback. A graded quiz shown 'immediately'
    keeps the answers back while the student may still attempt it (they would see the key before their next attempt)."""
    if quiz.kind == 'practice':
        return True
    if quiz.show_results == 'immediate':
        return attempts_left <= 0 or quiz_state(quiz, t) != 'open'
    return released(quiz, t) and quiz.release_level == 'full'


def _lock_user(db: Session, user: User):
    """Serialise attempt creation for one student (two tabs cannot both start an attempt)."""
    db.execute(select(User.id).where(User.id == user.id).with_for_update())


def state_for(db: Session, quiz: Quiz, user: User, t=None):
    """quiz_state for one student: a personal window end keeps the quiz open for them after it closed for the class."""
    t = t or now()
    s = quiz_state(quiz, t)
    if s == 'closed':
        end = window_end(quiz, accommodation(db, quiz.id, user.id), course_accommodation(db, quiz.course_id, user.id))
        if end is not None and t <= end:
            return 'open'
    return s


def start_attempt(db: Session, quiz: Quiz, user: User):
    """Start (or resume) a graded attempt. Starting counts against the limit."""
    if state_for(db, quiz, user) != 'open':
        raise HTTPException(403, 'This quiz is not open.')
    if not quiz_for(quiz, user.id, db):
        raise HTTPException(404)
    _lock_user(db, user)
    current = attempts_of(db, quiz, user)
    for a in current:
        if a.status == 'in_progress':
            return a
    if attempts_used(db, quiz, user) >= attempts_allowed(db, quiz, user):
        raise HTTPException(403, 'You have used all your attempts for this quiz.')
    number = (db.scalar(select(func.max(Attempt.number)).where(Attempt.quiz_id == quiz.id, Attempt.user_id == user.id)) or 0) + 1
    left = minutes_on_start(quiz, accommodation(db, quiz.id, user.id), cacc=course_accommodation(db, quiz.course_id, user.id))
    if quiz.fixed_window and left is not None and left < 1:
        raise HTTPException(403, 'This exam is about to close: there is no time left to start it.')
    a = Attempt(quiz_id=quiz.id, user_id=user.id, number=number, snapshot=draw(quiz.content, quiz.pool_size), seed=secrets.randbelow(10 ** 6))
    db.add(a)
    db.flush()
    return a


def draw(content, pool_size):
    """2.17.0: a random selection of pool_size questions for one attempt (the attempt keeps it; grading uses the attempt's copy)."""
    qs = list((content or {}).get('questions') or [])
    if not pool_size or pool_size >= len(qs):
        return content
    pick = sorted(secrets.SystemRandom().sample(range(len(qs)), pool_size))
    return dict(content, questions=[qs[i] for i in pick], pool=f'{pool_size} of {len(qs)}')


def quiz_filter(db):
    """2.17.0: one query, then f(quiz, user_id) -> does the quiz count for this student (quiz_for for many students at once)."""
    replaced = {}
    for v in db.scalars(select(Quiz).where(Quiz.course_id == cid(), Quiz.replaces_id.is_not(None), Quiz.present.is_(True))):
        for uid in v.audience or []:
            replaced.setdefault(v.replaces_id, set()).add(uid)
    return lambda q, uid: (uid in q.audience) if q.audience is not None else uid not in replaced.get(q.id, ())


def quiz_for(quiz: Quiz, user_id, db=None):
    """2.17.0: is this quiz this student's? A make-up only for its chosen students, and the quiz it replaces not for them."""
    if quiz.audience is not None:
        return user_id in quiz.audience
    if db is not None:
        for v in db.scalars(select(Quiz).where(Quiz.replaces_id == quiz.id, Quiz.present.is_(True))):
            if user_id in (v.audience or []):
                return False
    return True


def can_submit(attempt: Attempt, quiz: Quiz, t=None):
    t = t or now()
    if attempt.status != 'in_progress':
        return False, 'This attempt was already submitted or was voided.'
    state = quiz_state(quiz, t)
    grace = timedelta(minutes=config.SUBMIT_GRACE_MIN)
    end = window_end(quiz, _acc_of(attempt), attempt.__dict__.get('_cacc'))   # 2.17/2.18: personal and course-wide windows count
    if state == 'closed' and end and t <= end + grace:
        state = 'open'
    # locked while the student was writing (the teacher pressed Lock at the end of class): the attempt may still be handed in
    if state == 'locked' and quiz.updated_at and attempt.started_at <= quiz.updated_at and t <= quiz.updated_at + grace:
        state = 'open'
    if state != 'open':
        return False, 'This quiz is no longer open, so the attempt cannot be submitted.'
    return True, ''


def accommodation(db, quiz_id, user_id):
    """2.17.0: the student's extra minutes / personal window end on this quiz, or None."""
    from .models import QuizAccommodation
    if db is None:
        return None
    return db.scalar(select(QuizAccommodation).where(QuizAccommodation.quiz_id == quiz_id, QuizAccommodation.user_id == user_id))


def course_accommodation(db, course_id, user_id):
    """2.18.0: (multiplier, extra minutes, reason) of the student's course-wide exam accommodation, or None."""
    from .models import CourseMember
    if db is None:
        return None
    m = db.scalar(select(CourseMember).where(CourseMember.course_id == course_id, CourseMember.user_id == user_id, CourseMember.role == 'student'))
    if m is None or not (m.exam_multiplier or m.exam_extra_minutes):
        return None
    return (float(m.exam_multiplier or 1), int(m.exam_extra_minutes or 0), m.exam_reason or '')


def timing(quiz: Quiz, limit, acc=None, cacc=None):
    """2.18.0: (limit in minutes for this student or None, window end for this student or None).

    The course-wide accommodation applies first: limit x multiplier + its extra minutes; the per-quiz grant's extra minutes add
    on top. The window is extended by the same amount, so the extra time is never cut off by the close (with no time limit, by
    the window's length x (multiplier - 1) + the extra minutes). A per-quiz personal window end applies when it is later."""
    mult, cext = (cacc[0], cacc[1]) if cacc else (1.0, 0)
    qext = acc.extra_minutes if acc is not None else 0
    eff = (limit * mult + cext + qext) if limit else None
    end = quiz.closes_at
    if end is not None and cacc:
        base = limit if limit else ((quiz.closes_at - quiz.opens_at).total_seconds() / 60 if quiz.opens_at else 0)
        end = end + timedelta(minutes=base * (mult - 1) + cext)
    if acc is not None and acc.until and (end is None or acc.until > end):
        end = acc.until
    return eff, end


def window_end(quiz: Quiz, acc=None, cacc=None):
    """When the quiz closes for this student (None: no end)."""
    return timing(quiz, (quiz.content or {}).get('time_limit_minutes'), acc, cacc)[1]


def _acc_of(attempt):
    from sqlalchemy.orm import object_session
    if '_acc' not in attempt.__dict__:
        db = object_session(attempt)
        attempt.__dict__['_acc'] = accommodation(db, attempt.quiz_id, attempt.user_id)
        attempt.__dict__['_cacc'] = course_accommodation(db, attempt.quiz.course_id, attempt.user_id) if attempt.quiz is not None else None
    return attempt.__dict__['_acc']


def deadline_of(attempt: Attempt, grace=True):
    """2.17.0: when the attempt must be handed in: the time limit for this student from the start, but never after the quiz
    closes for the student. A central exam (fixed window) or a personal window ends exactly then; an ordinary quiz keeps the
    SUBMIT_GRACE_MIN after closing. grace=False gives the time shown to the student. 2.18.0: the course-wide accommodation counts,
    also for an attempt already in progress (worked out each time, never stored)."""
    quiz, acc = attempt.quiz, _acc_of(attempt)
    cacc = attempt.__dict__.get('_cacc')
    eff, end = timing(quiz, (attempt.snapshot or {}).get('time_limit_minutes'), acc, cacc) if quiz is not None else (None, None)
    dl = attempt.started_at + timedelta(minutes=eff) if eff else None
    if end is not None:
        exact = quiz.fixed_window or (acc is not None and acc.until is not None) or not grace
        cap = end if exact else end + timedelta(minutes=config.SUBMIT_GRACE_MIN)
        dl = min(dl, cap) if dl else cap
    return dl


def minutes_on_start(quiz: Quiz, acc=None, t=None, cacc=None):
    """What a student starting now would get, in whole minutes (None: no limit and no end)."""
    t = t or now()
    eff, end = timing(quiz, (quiz.content or {}).get('time_limit_minutes'), acc, cacc)
    dl = t + timedelta(minutes=eff) if eff else None
    if end is not None:
        dl = min(dl, end) if dl else end
    return max(0, int((dl - t).total_seconds() // 60)) if dl else None


TIME_GRACE = timedelta(seconds=30)      # LMS-019: network grace after the time limit; then the saved answers are submitted


def time_up(attempt: Attempt, t=None):
    """The time limit has run out (with the 30-second network grace): the attempt can only be finalised from saved answers."""
    dl = deadline_of(attempt)
    return bool(dl and (t or now()) > dl + TIME_GRACE)


def save_draft(db: Session, attempt: Attempt, form):
    """Autosave (LMS-019): keep the answers as they are now. Refused once the time is up."""
    if attempt.status != 'in_progress' or time_up(attempt):
        return False
    attempt.draft = {k: [str(x)[:2000] for x in v][:50] for k, v in form.items() if k.startswith('q_')}
    attempt.saved_at = now()
    return True


def _record(db: Session, attempt: Attempt, form, t):
    content = attempt.snapshot
    responses = {q['id']: quizfmt.response_from_form(q, form) for q in content['questions']}
    result = quizfmt.grade(content, responses)
    attempt.answers.clear()
    db.flush()
    for i, q in enumerate(content['questions']):
        r = result['results'][q['id']]
        attempt.answers.append(Answer(question_id=q['id'], position=i, response=responses[q['id']], status=r['status'],
                                      auto_points=r['points'], max_points=r['max']))
    attempt.status = 'submitted'
    attempt.submitted_at = t
    attempt.auto_points = result['points']
    attempt.max_score = result['max']
    recompute(attempt)
    return attempt


def record_answers(db: Session, attempt: Attempt, form):
    """Submit. If the time limit has run out (beyond the 30-second grace), what arrives now does not count: the answers
    saved before the limit are submitted instead (LMS-019)."""
    t = now()
    if time_up(attempt, t):
        return finalize_expired(db, attempt, t)
    _record(db, attempt, form, t)
    attempt.over_time = False
    return attempt


def finalize_expired(db: Session, attempt: Attempt, t=None):
    """Time is up: submit the attempt with the answers saved so far (unanswered questions score nothing). Idempotent."""
    if attempt.status != 'in_progress' or not time_up(attempt, t):
        return attempt
    _record(db, attempt, attempt.draft or {}, min(t or now(), deadline_of(attempt, grace=False)))
    attempt.auto_submitted = True
    attempt.over_time = False
    return attempt


def finalize_all_expired(db: Session, quiz=None):
    """Sweep (worker, quiz and grading pages): finalise every timed attempt whose time ran out. Returns how many."""
    q = select(Attempt).where(Attempt.status == 'in_progress')
    if quiz is not None:
        q = q.where(Attempt.quiz_id == quiz.id)
    n = 0
    for a in db.scalars(q):
        if time_up(a):
            finalize_expired(db, a)
            n += 1
    return n


def recompute(attempt: Attempt):
    attempt.score = round(sum(a.points for a in attempt.answers), 2)
    attempt.needs_grading = any(a.status == 'manual' and a.manual_points is None for a in attempt.answers)


def submit_practice(db: Session, quiz: Quiz, user: User, form):
    if quiz.kind != 'practice':
        raise HTTPException(400, 'Not a practice set.')
    if quiz_state(quiz) != 'open':
        raise HTTPException(403, 'This practice set is not open.')
    _lock_user(db, user)
    if attempts_used(db, quiz, user) >= attempts_allowed(db, quiz, user):
        raise HTTPException(403, 'You have used all your practice attempts for this set.')
    number = (db.scalar(select(func.max(Attempt.number)).where(Attempt.quiz_id == quiz.id, Attempt.user_id == user.id)) or 0) + 1
    a = Attempt(quiz_id=quiz.id, user_id=user.id, number=number, snapshot=quiz.content)
    db.add(a)
    db.flush()
    return record_answers(db, a, form)
    # note: a practice set is answered on one page, so its questions come from quiz.content (a pool applies to graded attempts)


def best_for_grade(attempts):
    """THE attempt that counts for a graded quiz (grade book, CSV, record, release email): the best fully marked attempt.
    If none is fully marked yet, the best attempt so far is returned with pending=True. Returns (attempt or None, pending)."""
    done = [a for a in attempts if counts_for_grade(a)]
    marked = [a for a in done if not a.needs_grading]
    pick = lambda xs: max(xs, key=lambda a: (a.percent, -a.number))
    if marked:
        return pick(marked), False
    return (pick(done), True) if done else (None, False)


def best_attempt(attempts):
    done = [a for a in attempts if counts_for_grade(a)]
    return max(done, key=lambda a: (a.score / a.max_score if a.max_score else 0, -a.number)) if done else None


# ---------------- tasks and submissions ----------------

def cid():
    from . import ctx
    return ctx.course_id()


def tasks_for(db: Session, user: User):
    from .models import now
    q = select(Task).where(Task.course_id == cid(), Task.active.is_(True), or_(Task.opens_at.is_(None), Task.opens_at <= now()), or_(
        Task.target == 'all',
        (Task.target == 'team') & (Task.target_team == user.team) & (Task.target_team.is_not(None)),
        (Task.target == 'student') & (Task.target_user_id == user.id)))
    return list(db.scalars(q.order_by(Task.due_at.is_(None), Task.due_at, Task.id)))


def task_visible(task: Task, user: User):
    from .models import now
    if task.opens_at and task.opens_at > now():                # 2.16.0: not released yet
        return False
    return task.active and task.course_id == cid() and (task.target == 'all' or (task.target == 'team' and task.target_team and task.target_team == user.team)
                            or (task.target == 'student' and task.target_user_id == user.id))


def students_for_task(db: Session, task: Task, include_preview=False):
    q = select(User).where(User.class_member() if not include_preview else User.with_role('student'), User.active.is_(True))
    if task.target == 'team':
        q = q.where(User.in_team(task.target_team))
    elif task.target == 'student':
        q = q.where(User.id == task.target_user_id)
    return list(db.scalars(q.order_by(User.student_id, User.username)))


def due_for(task: Task, sub: Submission | None):
    """2.12.2 (Q-4): the deadline that counts for this student: the individual one after a return for revision, else the task's."""
    return sub.revision_due_at if sub is not None and sub.revision_due_at else task.due_at


def submission_blocked(task: Task, sub: Submission | None, t=None):
    t = t or now()
    if sub and sub.graded_at:
        return 'This work has been graded, so it cannot be changed.'
    due = due_for(task, sub)
    if due and t > due and task.late_policy == 'block':
        return 'The deadline has passed and this task does not accept late work.'
    if due and task.late_policy == 'daily' and task.late_max_days is not None and t > due + timedelta(days=task.late_max_days):
        return f'Late work was accepted up to {task.late_max_days} day{"s" if task.late_max_days != 1 else ""} after the deadline; that time has passed.'
    return None


def days_late(task: Task, sub: Submission):
    """2.19.0: started days after the deadline that counts for this student (their revision due date after a return)."""
    due = due_for(task, sub)
    if not (sub and sub.is_late and due and sub.submitted_at and sub.submitted_at > due):
        return 0
    import math
    return max(1, math.ceil((sub.submitted_at - due).total_seconds() / 86400))


def late_pct(sub: Submission):
    """2.19.0: the late penalty in percent for this submission (0 when on time, not penalised, or waived)."""
    t = sub.task
    if not sub.is_late or sub.late_waiver:
        return 0
    if t.late_policy == 'penalty':
        return t.late_penalty or 0
    if t.late_policy == 'daily':
        d = days_late(t, sub)
        if t.late_max_days is not None:
            d = min(d, t.late_max_days)
        return min(100, (t.late_penalty or 0) * d)
    return 0


def late_rule_text(task: Task):
    """The late rule in words, for students before the deadline and for teachers."""
    p = task.late_policy
    if p == 'block':
        return 'not accepted after the deadline'
    if p == 'penalty':
        return f'accepted with {task.late_penalty}% off' if task.late_penalty else 'accepted, marked late'
    if p == 'daily':
        cap = f', up to {task.late_max_days} day{"s" if task.late_max_days != 1 else ""}; after that it is not accepted' if task.late_max_days is not None else ''
        return f'minus {task.late_penalty}% for each day late{cap}'
    return 'accepted, marked late'


# ---------------- 2.12.2 (Q-4): versions and return for revision ----------------

def awaiting_marking():
    """SQL filter: submitted work a teacher can mark now (not returned and waiting for the student's new version)."""
    return or_(Submission.revision_state.is_(None), Submission.revision_state != 'returned')


def versions(db: Session, sub: Submission):
    from .models import SubmissionVersion
    return list(db.scalars(select(SubmissionVersion).where(SubmissionVersion.submission_id == sub.id).order_by(SubmissionVersion.number)))


def kept_files(db: Session, sub: Submission):
    """Stored file names that an earlier version still names (never deleted from disk)."""
    return {f.get('stored_name') for v in versions(db, sub) for f in (v.files or [])}


def snapshot(db: Session, sub: Submission, **extra):
    """Keep the submission as it is now as version sub.version (once). Returns the version row."""
    from .models import SubmissionVersion
    v = db.scalar(select(SubmissionVersion).where(SubmissionVersion.submission_id == sub.id, SubmissionVersion.number == sub.version))
    if v is None:
        v = SubmissionVersion(submission_id=sub.id, number=sub.version, text=sub.text or '', submitted_at=sub.submitted_at, is_late=bool(sub.is_late),
                              grade=sub.grade, feedback=sub.feedback, graded_by=sub.graded_by, graded_at=sub.graded_at, rubric_marks=sub.rubric_marks,
                              files=[{'original_name': f.original_name, 'stored_name': f.stored_name, 'size': f.size, 'sha256': f.sha256}
                                     for f in sub.files])
        db.add(v)
    for k, val in extra.items():
        setattr(v, k, val)
    db.flush()
    return v


def clear_marking(sub: Submission):
    """The latest version starts unmarked: grade, provisional mark and AI results belong to the version they were made for."""
    sub.grade = sub.feedback = sub.graded_by = sub.graded_at = None
    sub.prov_grade = sub.prov_feedback = sub.prov_by = sub.prov_at = None
    sub.ai_score = sub.ai_feedback = sub.ai_model = sub.ai_at = None
    sub.embedding = sub.embedding_model = None
    sub.rubric_marks = None


def return_for_revision(db: Session, actor, sub: Submission, note, due):
    v = snapshot(db, sub, returned_by=actor.id, returned_at=now(), return_note=note, new_due_at=due)
    clear_marking(sub)
    sub.revision_state, sub.revision_due_at = 'returned', due
    return v


def use_version_grade(db: Session, actor, sub: Submission, number):
    from .models import SubmissionVersion
    v = db.scalar(select(SubmissionVersion).where(SubmissionVersion.submission_id == sub.id, SubmissionVersion.number == number))
    if v is None or v.grade is None:
        return None
    sub.grade, sub.feedback, sub.rubric_marks = v.grade, v.feedback, v.rubric_marks
    sub.graded_by, sub.graded_at = actor.id, now()
    sub.revision_state = None
    return v


def effective_grade(sub: Submission):
    """The mark that counts: the grade less the late penalty (flat or per day; none when waived). 2.19.0."""
    if sub.grade is None:
        return None
    pct = late_pct(sub)
    return round(sub.grade * (100 - pct) / 100, 2) if pct else sub.grade


SAFE_NAME = re.compile(r'[^A-Za-z0-9._ -]+')


def clean_filename(name):
    name = os.path.basename((name or '').replace('\\', '/')).strip()
    name = SAFE_NAME.sub('_', name)[:200].strip(' .')
    return name or 'file'


def check_upload(name, size):
    ext = name.rsplit('.', 1)[-1].lower() if '.' in name else ''
    from . import policy
    if ext not in policy.allowed_ext():
        return f'{name}: this file type is not allowed. Allowed: {", ".join(policy.allowed_ext())}.'
    if size > policy.max_file_bytes():
        return f'{name}: the file is larger than {policy.max_file_bytes() // (1024 * 1024)} MB.'
    if size == 0:
        return f'{name}: the file is empty.'
    return None


async def read_uploads(files):
    """Read uploaded files with size and type checks. Returns ([(name, bytes)], [errors])."""
    out, errors = [], []
    files = [f for f in files if getattr(f, 'filename', None)]
    from . import policy
    if len(files) > policy.max_files():
        return [], [f'You can attach at most {policy.max_files()} files.']
    for f in files:
        name = clean_filename(f.filename)
        data = await f.read(policy.max_file_bytes() + 1)
        err = check_upload(name, len(data))
        if err:
            errors.append(err)
        else:
            out.append((name, data))
    return out, errors


def store_file(sub: Submission, name, data):
    folder = os.path.join(config.UPLOAD_DIR, str(sub.task_id), str(sub.user_id))
    os.makedirs(folder, exist_ok=True)
    ext = name.rsplit('.', 1)[-1].lower()
    stored = f'{sub.task_id}/{sub.user_id}/{uuid.uuid4().hex}.{ext}'
    with open(os.path.join(config.UPLOAD_DIR, stored), 'wb') as fh:
        fh.write(data)
    sub.files.append(SubmissionFile(original_name=name, stored_name=stored, size=len(data), sha256=hashlib.sha256(data).hexdigest()))


def file_path(f: SubmissionFile):
    path = os.path.abspath(os.path.join(config.UPLOAD_DIR, f.stored_name))
    if not path.startswith(os.path.abspath(config.UPLOAD_DIR) + os.sep):
        raise HTTPException(404)
    return path


def remove_files(sub: Submission, keep=()):
    for f in list(sub.files):
        if f.stored_name not in keep:                       # 2.12.2 (Q-4): an earlier version still needs it
            try:
                os.remove(file_path(f))
            except OSError:
                pass
        sub.files.remove(f)


def storage_used(db: Session):
    return db.scalar(select(func.coalesce(func.sum(SubmissionFile.size), 0)))


def human_size(n):
    n = float(n or 0)
    for unit in ('bytes', 'KB', 'MB', 'GB'):
        if n < 1024 or unit == 'GB':
            return f'{n:,.0f} {unit}' if unit == 'bytes' else f'{n:,.1f} {unit}'
        n /= 1024


# ---------------- progress across the semester ----------------

def progress(db: Session, students, for_student=False):
    """{student id: {week: {...}}} for the class overview and the student dashboard."""
    ids = [s.id for s in students]
    if not ids:
        return {}
    quizzes = {q.id: q for q in db.scalars(select(Quiz).where(Quiz.course_id == cid(), Quiz.present.is_(True)))}
    attempts = [a for a in db.scalars(select(Attempt).where(Attempt.user_id.in_(ids), graded_attempt_filter(),
                                                            Attempt.quiz_id.in_(list(quizzes) or [-1])))]
    tasks = list(db.scalars(select(Task).where(Task.course_id == cid(), Task.active.is_(True))))
    subs = list(db.scalars(select(Submission).where(Submission.user_id.in_(ids), Submission.task_id.in_([t.id for t in tasks] or [-1]))))
    out = {s.id: {w: {'graded': None, 'graded_pending': False, 'practice_best': None, 'practice_n': 0,
                      'tasks': 0, 'submitted': 0, 'graded_hidden': False} for w in policy.units()} for s in students}
    for a in attempts:
        qz = quizzes.get(a.quiz_id)
        if not qz or not 1 <= qz.week <= policy.n_units():
            continue
        cell = out[a.user_id][qz.week]
        pct = a.percent
        if qz.kind == 'graded' and for_student and not results_visible(qz):
            cell['graded_hidden'] = True
        elif qz.kind == 'graded':
            if cell['graded'] is None or pct > cell['graded']:
                cell['graded'] = pct
            cell['graded_pending'] |= a.needs_grading
        else:
            cell['practice_n'] += 1
            if cell['practice_best'] is None or pct > cell['practice_best']:
                cell['practice_best'] = pct
    by_student = {s.id: s for s in students}
    for t in tasks:
        if not t.week or not 1 <= t.week <= policy.n_units():
            continue
        for sid, s in by_student.items():
            if task_visible(t, s):
                out[sid][t.week]['tasks'] += 1
    task_week = {t.id: t.week for t in tasks}
    for sub in subs:
        w = task_week.get(sub.task_id)
        if w and 1 <= w <= policy.n_units():
            out[sub.user_id][w]['submitted'] += 1
    return out


def quiz_stats(db: Session, quiz: Quiz):
    attempts = list(db.scalars(select(Attempt).join(User, User.id == Attempt.user_id)
                               .where(Attempt.quiz_id == quiz.id, graded_attempt_filter(), User.is_preview.is_(False))))
    pcts = sorted(a.percent for a in attempts)
    per_q = {}
    for a in attempts:
        for ans in a.answers:
            d = per_q.setdefault(ans.question_id, [0.0, 0.0])
            d[0] += ans.points
            d[1] += ans.max_points
    return {
        'n': len(attempts), 'students': len({a.user_id for a in attempts}),
        'mean': round(sum(pcts) / len(pcts)) if pcts else None,
        'median': round(statistics.median(pcts), 1) if pcts else None,     # the same median students see
        'pending': sum(1 for a in attempts if a.needs_grading),
        'per_question': {k: round(100 * v[0] / v[1]) if v[1] else 0 for k, v in per_q.items()},
    }


# ---------------- students who may need help ----------------

AT_RISK_RULES = ('a graded quiz below 50%', 'two or more assignments missing after their deadline', 'no login for 7 days')


def at_risk(db: Session, students, t=None):
    """[{'user', 'name', 'reasons'}] for active class students; simple, explainable rules (AT_RISK_RULES)."""
    t = t or now()
    out = []
    if not students:
        return out
    ids = [s.id for s in students]
    tasks = [x for x in db.scalars(select(Task).where(Task.course_id == cid(), Task.active.is_(True), Task.due_at.is_not(None), Task.due_at < t))]
    subs = {(x.task_id, x.user_id) for x in db.scalars(select(Submission).where(Submission.user_id.in_(ids)))}
    low = {}
    for a in db.scalars(select(Attempt).join(Quiz, Quiz.id == Attempt.quiz_id).where(
            Attempt.user_id.in_(ids), graded_attempt_filter(), Quiz.kind == 'graded', Quiz.course_id == cid(),
            Attempt.needs_grading.is_(False))):
        if a.percent < 50:
            low.setdefault(a.user_id, []).append(f'{a.quiz.title.split(":")[0]} {a.percent}%')
    for s in students:
        if not s.active:
            continue
        reasons = []
        if s.id in low:
            reasons.append('low graded quiz: ' + ', '.join(low[s.id]))
        missing = [x.title for x in tasks if task_visible(x, s) and (x.id, s.id) not in subs]
        if len(missing) >= 2:
            reasons.append(f'{len(missing)} assignments missing after the deadline')
        if not s.last_login_at or s.last_login_at < t - timedelta(days=7):
            reasons.append('no login for 7 days' if s.last_login_at else 'has never logged in')
        if reasons:
            out.append({'user': s, 'name': f'{s.full_name} ({s.student_id or s.username})', 'reasons': reasons})
    return out
