"""2.17.0: timed quizzes and central exams (teacher side).

- Exam settings: a fixed window (every attempt ends when the quiz closes; a late starter gets only the time left) and a random
  question pool (each attempt draws N of the quiz's questions).
- Accommodations: extra minutes and/or a personal window end for one student, with a required reason (audited, shown with the
  attempts). Separate from extra attempts.
- The integrity advisor: an accommodation that runs after classmates have finished (or after the window closed) is shown first
  with the number of students who already finished, plain LMS counting, and three choices: a different set from the course's
  questions, AI drafts of equivalent questions (the existing question-draft flow; the teacher reviews them), or the same questions.
- Make-ups: a copy of a quiz for chosen students, with the same questions to change, or a set drawn from the course's questions by
  course outcome or topic. Only those students see it, and it counts in place of the original for them (logic.quiz_filter).
"""
import random
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import logic, policy
from ..ctx import course_id as cid
from ..db import get_db
from ..models import Attempt, Quiz, QuizAccommodation, User, now
from ..security import audit, csrf_protect, flash, require_staff
from ..web import fmt_dt, parse_local, render

router = APIRouter(prefix='/teacher', dependencies=[Depends(csrf_protect)])
REASON_MIN = 5


def _quiz(db, qid):
    from ..scope import scoped
    q = scoped(db, Quiz, qid)
    if not q:
        raise HTTPException(404)
    return q


def back(url, request, msg=None, kind='ok'):
    if msg:
        flash(request, msg, kind)
    return RedirectResponse(url, status_code=303)


# ---------------------------------------------------------------- exam settings
@router.post('/quiz/{qid}/exam')
def exam_settings(qid: int, request: Request, fixed_window: str = Form(''), pool_size: str = Form(''), user=Depends(require_staff),
                  db: Session = Depends(get_db)):
    q = _quiz(db, qid)
    n = len((q.content or {}).get('questions') or [])
    pool = int(pool_size) if pool_size.strip().isdigit() else None
    if pool is not None and not 1 <= pool <= n:
        return back(f'/teacher/quiz/{qid}', request, f'The pool must draw 1 to {n} questions (or leave it empty for all).', 'error')
    if fixed_window and not q.closes_at:
        return back(f'/teacher/quiz/{qid}', request, 'A fixed window needs a closing time: set "Closes" in Settings first.', 'error')
    before = dict(fixed_window=q.fixed_window, pool_size=q.pool_size)
    q.fixed_window, q.pool_size = bool(fixed_window), (pool if pool and pool < n else None)
    q.updated_at = now()
    audit(db, request, user, 'quiz_exam_settings', f'quiz:{q.key}', before=before, after=dict(fixed_window=q.fixed_window, pool_size=q.pool_size))
    db.commit()
    return back(f'/teacher/quiz/{qid}', request, 'Exam settings saved.' + (f' Every attempt ends at {fmt_dt(q.closes_at)}.' if q.fixed_window else '')
                + (f' Each attempt draws {q.pool_size} of {n} questions.' if q.pool_size else ''))


# ---------------------------------------------------------------- accommodations and the integrity advisor
def finished_count(db, q, user_id):
    """Other students who have already handed in this quiz (they could help): plain counting, no AI."""
    return db.scalar(select(func.count(func.distinct(Attempt.user_id))).where(Attempt.quiz_id == q.id, Attempt.user_id != user_id,
                                                                            Attempt.status == 'submitted')) or 0


def needs_advice(db, q, user_id, t=None):
    """(advice needed?, finished count, window closed?) for an accommodation that runs after classmates finished."""
    t = t or now()
    n = finished_count(db, q, user_id)
    closed = bool(q.closes_at and t > q.closes_at)
    return (n > 0 or closed), n, closed


@router.post('/quiz/{qid}/accommodation')
async def accommodation(qid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    from .teacher import find_student
    q = _quiz(db, qid)
    form = await request.form()
    s = find_student(db, form.get('student'))
    if not s:
        return back(f'/teacher/quiz/{qid}#accommodations', request, f'No student with username or ID "{form.get("student") or ""}".', 'error')
    acc = logic.accommodation(db, q.id, s.id)
    if form.get('remove'):
        if acc is not None:
            db.delete(acc)
            audit(db, request, user, 'quiz_accommodation_remove', f'quiz:{q.key}', student=s.username)
            db.commit()
        return back(f'/teacher/quiz/{qid}#accommodations', request, f'The accommodation for {s.full_name} is removed.')
    try:
        extra = int(form.get('extra_minutes') or 0)
        assert 0 <= extra <= 600
    except (ValueError, AssertionError):
        return back(f'/teacher/quiz/{qid}#accommodations', request, 'Extra minutes must be 0 to 600.', 'error')
    until = parse_local(form.get('until') or '')
    if (form.get('until') or '').strip() and not until:
        return back(f'/teacher/quiz/{qid}#accommodations', request, 'The personal window end is not a valid date and time.', 'error')
    reason = (form.get('reason') or '').strip()[:500]
    if len(reason) < REASON_MIN:
        return back(f'/teacher/quiz/{qid}#accommodations', request, 'Give the reason (at least 5 characters): it is kept with the accommodation.', 'error')
    if not extra and not until:
        return back(f'/teacher/quiz/{qid}#accommodations', request, 'Give extra minutes, a personal window end, or both.', 'error')
    late, n, closed = needs_advice(db, q, s.id)
    choice = form.get('choice') or ''
    if late and choice not in ('bank', 'ai', 'same'):
        return render(request, 'teacher/quiz_advisor.html', user=user, q=q, s=s, n=n, closed=closed, extra=extra, until=until,
                      until_raw=form.get('until') or '', reason=reason)
    if acc is None:
        acc = QuizAccommodation(quiz_id=q.id, user_id=s.id)
        db.add(acc)
    acc.extra_minutes, acc.until, acc.reason = extra, until, reason
    acc.advice, acc.granted_by, acc.granted_at = (choice or None), user.id, now()
    audit(db, request, user, 'quiz_accommodation', f'quiz:{q.key}', student=s.username, extra_minutes=extra, until=str(until) if until else None,
          reason=reason, finished_before=n, advice=choice or None)
    db.commit()
    what = ' and '.join(x for x in (f'{extra} extra minutes' if extra else '', f'until {fmt_dt(until)}' if until else '') if x)
    msg = f'{s.full_name}: {what} on this quiz.'
    if choice == 'bank':
        return back(f'/teacher/quiz/{qid}/makeup?students={s.id}&mode=bank', request, msg + ' Now make a different set for them.')
    if choice == 'ai':
        return back(f'/teacher/ai/questions?week={q.week}', request, msg + ' Draft equivalent questions with AI; you review them before anything is used.')
    return back(f'/teacher/quiz/{qid}#accommodations', request, msg)


# ---------------------------------------------------------------- make-up and variant quizzes
def _students(db):
    return list(db.scalars(select(User).where(User.class_member(), User.active.is_(True)).order_by(User.full_name)))


def course_questions(db, exclude_quiz=None, co='', topic=''):
    """Questions of the course's quizzes, by course outcome and/or topic, without the excluded quiz's own questions."""
    seen = {(x.get('question') or '').strip().lower() for x in ((exclude_quiz.content or {}).get('questions') or [])} if exclude_quiz else set()
    co, topic, out = co.strip().upper(), topic.strip().lower(), []
    for z in db.scalars(select(Quiz).where(Quiz.course_id == cid(), Quiz.present.is_(True)).order_by(Quiz.week, Quiz.id)):
        if exclude_quiz is not None and z.id == exclude_quiz.id:
            continue
        for x in (z.content or {}).get('questions') or []:
            if not isinstance(x, dict):
                continue
            text = (x.get('question') or '').strip().lower()
            if not text or text in seen:
                continue
            if co and co not in str(x.get('co') or '').upper():
                continue
            if topic and topic not in str(x.get('topic') or '').lower():
                continue
            seen.add(text)
            out.append(x)
    return out


@router.get('/quiz/{qid}/makeup')
def makeup_page(qid: int, request: Request, students: str = '', mode: str = 'copy', user=Depends(require_staff), db: Session = Depends(get_db)):
    q = _quiz(db, qid)
    chosen = {int(x) for x in students.split(',') if x.strip().isdigit()}
    took = set(db.scalars(select(Attempt.user_id).where(Attempt.quiz_id == q.id, Attempt.status == 'submitted')))
    cos = sorted({str(x.get('co')) for z in db.scalars(select(Quiz).where(Quiz.course_id == cid())) for x in (z.content or {}).get('questions') or []
                  if isinstance(x, dict) and x.get('co')})
    return render(request, 'teacher/quiz_makeup.html', user=user, q=q, studs=_students(db), chosen=chosen, took=took, mode=mode, cos=cos,
                  n=len((q.content or {}).get('questions') or []))


@router.post('/quiz/{qid}/makeup')
async def makeup_create(qid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    from .authoring import _create
    q = _quiz(db, qid)
    form = await request.form()
    ids = sorted({int(x) for x in form.getlist('students') if str(x).isdigit()})
    valid = {u.id for u in _students(db)}
    ids = [i for i in ids if i in valid]
    if not ids:
        return back(f'/teacher/quiz/{qid}/makeup', request, 'Choose at least one student.', 'error')
    base = dict(q.content or {})
    if form.get('mode') == 'bank':
        pool = course_questions(db, q, form.get('co') or '', form.get('topic') or '')
        try:
            n = int(form.get('n') or len(base.get('questions') or []) or 5)
        except ValueError:
            n = 5
        if len(pool) < max(1, n):
            return back(f'/teacher/quiz/{qid}/makeup?students={",".join(map(str, ids))}&mode=bank', request,
                        f'Only {len(pool)} other question(s) in the course match: lower the number, or widen the course outcome or topic.', 'error')
        picked = random.SystemRandom().sample(pool, n)
        base['questions'] = [dict(x, id=f'q{i:02d}') for i, x in enumerate(picked, 1)]
    title = (form.get('title') or '').strip()[:300] or f'{q.title} (make-up)'
    content = dict(base, title=title, week=q.week, kind=q.kind)
    content.pop('ai_draft', None)
    m = _create(db, content, 'portal', user, request)
    m.opens_at, m.closes_at = parse_local(form.get('opens_at') or ''), parse_local(form.get('closes_at') or '')
    m.audience, m.replaces_id, m.pool_size = ids, q.id, None
    m.fixed_window = bool(q.fixed_window and m.closes_at)             # a central exam's make-up is also one, when it has a window
    m.max_attempts, m.show_results = q.max_attempts, q.show_results
    names = ', '.join(u.full_name for u in db.scalars(select(User).where(User.id.in_(ids))))
    audit(db, request, user, 'quiz_makeup_create', f'quiz:{m.key}', replaces=q.key, students=ids, mode=form.get('mode') or 'copy')
    db.commit()
    return back(f'/teacher/author/{m.id}', request, f'Make-up created (locked) for {names}. Change or check its questions, then unlock it. '
                'Only these students see it, and it counts in place of the original for them.')


# ---------------------------------------------------------------- 2.18.0: item analysis and selective regrade
@router.get('/quiz/{qid}/items')
def items_page(qid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    from .. import itemstats
    q = _quiz(db, qid)
    return render(request, 'teacher/quiz_items.html', user=user, q=q, a=itemstats.analyse(db, q), easy=itemstats.EASY, hard=itemstats.HARD,
                  min_n=itemstats.MIN_ATTEMPTS, editable=q.source != 'repo')


@router.post('/quiz/{qid}/regrade/{question_id}')
def regrade(qid: int, question_id: str, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    import time as _time
    from .. import automation, itemstats
    q = _quiz(db, qid)
    try:
        res = itemstats.regrade(db, q, question_id)
    except ValueError:
        raise HTTPException(404)
    told = 0
    if logic.results_visible(q):                 # students see marks: one notice each whose mark changed
        stamp = int(_time.time())
        for a, before, after in res['changed']:
            told += automation.notify(db, a.user, 'quiz_regrade', f'regrade:{q.id}:{question_id}:{a.id}:{stamp}',
                                      f'{q.title}: question {question_id} was marked again; your mark changed from {before:g} to {after:g}.',
                                      f'/student/attempt/{a.id}', email=False)
    audit(db, request, user, 'quiz_regrade', f'quiz:{q.key}', question=question_id, attempts=res['attempts'], changed=len(res['changed']),
          kept_manual=res['kept_manual'], notified=told)
    db.commit()
    return back(f'/teacher/quiz/{qid}/items#item-{question_id}', request,
                f'Question {question_id} marked again in {res["attempts"]} attempt(s): {len(res["changed"])} mark(s) changed'
                + (f', {told} student(s) told' if told else '') + (f'; {res["kept_manual"]} teacher mark(s) kept as given' if res['kept_manual'] else '') + '.')


# ---------------------------------------------------------------- 2.18.0: course-wide exam accommodation
@router.post('/student/{sid}/accommodation')
async def course_accommodation(sid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    from .teacher import get_student
    s = get_student(db, sid)
    m = s.membership('student')
    form = await request.form()
    url = f'/teacher/student/{sid}#accommodation'
    before = dict(multiplier=m.exam_multiplier, extra=m.exam_extra_minutes, reason=m.exam_reason)
    if form.get('remove'):
        m.exam_multiplier = m.exam_extra_minutes = m.exam_reason = None
        audit(db, request, user, 'course_accommodation_remove', f'user:{s.id}', before=before)
        db.commit()
        return back(url, request, f'The exam accommodation for {s.full_name} is removed.')
    mult = form.get('multiplier') or ''
    try:
        mult = float(mult) if mult else None
        assert mult in (None, 1.25, 1.5, 2.0)
        extra = int(form.get('extra') or 0)
        assert 0 <= extra <= 600
    except (ValueError, AssertionError):
        return back(url, request, 'Choose ×1.25, ×1.5 or ×2, and extra minutes from 0 to 600.', 'error')
    reason = (form.get('reason') or '').strip()[:500]
    if not mult and not extra:
        return back(url, request, 'Choose a multiplier, extra minutes, or both (or Remove).', 'error')
    if len(reason) < REASON_MIN:
        return back(url, request, 'Give the reason (at least 5 characters): it is kept with the accommodation.', 'error')
    m.exam_multiplier, m.exam_extra_minutes, m.exam_reason = mult, extra or None, reason
    audit(db, request, user, 'course_accommodation', f'user:{s.id}', before=before, after=dict(multiplier=mult, extra=extra, reason=reason))
    db.commit()
    what = ' and '.join(x for x in (f'×{mult:g} time' if mult else '', f'+{extra} minutes' if extra else '') if x)
    return back(url, request, f'{s.full_name}: {what} on every timed quiz of this course (and in each quiz window).')


# ---------------------------------------------------------------- 2.19.0: waive a late penalty for one student
@router.post('/submission/{sid}/late-waiver')
async def late_waiver(sid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    from ..models import Submission, Task
    from ..scope import scoped
    s = db.get(Submission, sid)
    if s is None or scoped(db, Task, s.task_id) is None:
        raise HTTPException(404)
    form = await request.form()
    before = s.late_waiver
    if form.get('remove'):
        s.late_waiver = None
        msg = 'The late penalty applies again.'
    else:
        reason = (form.get('reason') or '').strip()[:300]
        if len(reason) < REASON_MIN:
            return back(f'/teacher/submission/{sid}#waiver', request, 'Give the reason (at least 5 characters).', 'error')
        s.late_waiver = reason
        msg = f'Late penalty waived for {s.user.full_name}.'
    audit(db, request, user, 'late_waiver', f'submission:{s.id}', task=s.task_id, student=s.user_id, before=before, after=s.late_waiver)
    db.commit()
    return back(f'/teacher/submission/{sid}#waiver', request, msg)
