"""Teacher and admin features added in 1.2: course weighting, grade spreadsheet, announcements, sign-up approvals,
analysis figures, AI assistance (always advisory unless a teacher chooses "final") and admin settings."""
import json
import re
import statistics

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import config, digest, grades, jobs, logic, quizfmt, settings, tasks
from .. import policy
from .. import mailer
from ..db import get_db
from ..models import AIJob, Announcement, Answer, Attempt, Quiz, Submission, Task, User, now
from ..security import audit, csrf_protect, flash, require_admin, require_staff
from ..web import render
from ..ctx import course_id as cid
from ..scope import scoped

router = APIRouter(prefix='/teacher', dependencies=[Depends(csrf_protect)])


def back(url, request, msg=None, kind='ok'):
    if msg:
        flash(request, msg, kind)
    return RedirectResponse(url, status_code=303)


# ---------------- course weighting ----------------

@router.get('/weights')
def weights_page(request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    w = settings.get(db, 'weights')
    return render(request, 'teacher/weights.html', user=user, weights=w, total=sum(x['weight'] for x in w), locked=policy.get('weights_locked'))


@router.post('/weights')
async def weights_save(request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    if policy.get('weights_locked') and not user.has('admin'):
        return back('/teacher/weights', request, 'The admin has locked the course weighting.', 'error')
    form = await request.form()
    target = '/admin/grading' if (form.get('from') == 'admin' and user.has('admin')) else '/teacher/weights'
    rows, seen = [], set()
    for i in range(30):
        key = (form.get(f'key_{i}') or '').strip().lower()
        label = (form.get(f'label_{i}') or '').strip()
        raw = (form.get(f'weight_{i}') or '').strip()
        if not key and not label:
            continue
        if form.get(f'remove_{i}'):
            continue
        if not re.fullmatch(r'[a-z][a-z0-9_]{1,29}', key) or key in seen or key == 'other':
            return back(target, request, f'Row {i + 1}: the key must be short lower-case letters/digits/_ and unique ("other" is reserved).', 'error')
        try:
            weight = float(raw)
        except ValueError:
            return back(target, request, f'Row {i + 1}: the weight must be a number.', 'error')
        if not 0 <= weight <= 100 or not label:
            return back(target, request, f'Row {i + 1}: give a name and a weight from 0 to 100.', 'error')
        seen.add(key)
        rows.append({'key': key, 'label': label[:120], 'weight': weight})
    total = round(sum(r['weight'] for r in rows), 6)
    if total != 100:
        return back(target, request, f'The weights add up to {total:g}%, not 100%. Nothing was saved.', 'error')
    before = settings.get(db, 'weights')
    settings.put(db, 'weights', rows, user)
    audit(db, request, user, 'weights_change', 'weights', before=before, after=rows)
    db.commit()
    jobs.cache_clear('analysis')
    return back(target, request, 'Weighting saved. Overall grades now use it.')


@router.get('/grades.xlsx')
def grades_xlsx(user=Depends(require_staff), db: Session = Depends(get_db)):
    return Response(grades.xlsx(db), media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                    headers={'Content-Disposition': 'attachment; filename="agentic-se-grades.xlsx"'})


@router.get('/overall')
def overall_page(request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    studs = grades.class_students(db)
    weights, res = grades.compute(db, studs)
    return render(request, 'teacher/overall.html', user=user, students=studs, weights=weights, res=res)


def _set_mark(db, request, user, t, s, g, feedback=''):
    """One student's mark on a task, with or without a portal submission. A teaching assistant's mark is provisional until
    faculty release it (2.4); faculty marks are released at once and the student is told in the LMS."""
    sub = db.scalar(select(Submission).where(Submission.task_id == t.id, Submission.user_id == s.id))
    before = sub.grade if sub else None
    if not sub:
        sub = Submission(task_id=t.id, user_id=s.id, text='', is_late=False)
        db.add(sub)
    if not user.is_staff:
        sub.prov_grade, sub.prov_by, sub.prov_at = g, user.id, now()
        if feedback.strip():
            sub.prov_feedback = feedback.strip()[:10000]
        db.flush()
        audit(db, request, user, 'submission_provisional', f'submission:{sub.id}', student=s.username, task=t.id, mark=g, without_submission=not sub.text)
        return 'provisional'
    sub.grade, sub.graded_by, sub.graded_at = g, user.id, now()
    if feedback.strip():
        sub.feedback = feedback.strip()[:10000]
    db.flush()
    audit(db, request, user, 'submission_grade', f'submission:{sub.id}', student=s.username, task=t.id, before=before, after=g, without_submission=not sub.text)
    if before != g:
        from .. import automation as _auto
        _auto.notify(db, s, 'notice', f'grade:{sub.id}:{g}', f'Your mark for {t.title} is released: {g:g} / {t.max_points:g}.', f'/student/task/{t.id}', email=False)
    return 'released'


def _parse_mark(raw, t):
    try:
        g = float(raw.strip().replace(',', '.'))
    except ValueError:
        return None
    return g if 0 <= g <= t.max_points else None


@router.post('/task/{tid}/grade/{uid}')
def grade_without_submission(tid: int, uid: int, request: Request, grade: str = Form(''), feedback: str = Form(''),
                             user=Depends(require_staff), db: Session = Depends(get_db)):
    """Mark a student on a task they did not submit through the portal (participation, viva, Demo Day)."""
    t, s = scoped(db, Task, tid), db.get(User, uid)
    if not t or not s or not s.is_student or not logic.task_visible(t, s):
        raise HTTPException(404)
    g = _parse_mark(grade, t)
    if g is None:
        return back(f'/teacher/task/{tid}', request, f'The grade must be a number from 0 to {t.max_points:g}.', 'error')
    how = _set_mark(db, request, user, t, s, g, feedback)
    db.commit()
    return back(f'/teacher/task/{tid}', request, f'{s.full_name}: {g:g} / {t.max_points:g} ' + ('saved as a provisional mark.' if how == 'provisional' else 'saved.'))


@router.post('/task/{tid}/marks')
async def save_marks(tid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    """2.13.0 (staff F5): ONE form for the whole marking column. Only the marks that changed are saved; a wrong value is reported
    by name and nothing else is lost (the other changed marks are saved)."""
    t = scoped(db, Task, tid)
    if not t:
        raise HTTPException(404)
    form = await request.form()
    saved, bad, prov = [], [], 0
    for key in form.keys():
        if not key.startswith('m_'):
            continue
        new, old = (form.get(key) or '').strip(), (form.get('o_' + key[2:]) or '').strip()
        if new == old or not new:
            continue
        try:
            s = db.get(User, int(key[2:]))
        except ValueError:
            continue
        if not s or not s.is_student or not logic.task_visible(t, s):
            continue
        g = _parse_mark(new, t)
        if g is None:
            bad.append(s.full_name)
            continue
        prov += _set_mark(db, request, user, t, s, g) == 'provisional'
        saved.append(s.full_name)
    db.commit()
    if bad:
        flash(request, f'Not saved (must be a number from 0 to {t.max_points:g}): ' + ', '.join(bad) + '.', 'error')
    msg = (f'{len(saved)} mark{"s" if len(saved) != 1 else ""} saved' + (' as provisional marks' if prov else '') + '.') if saved else 'No mark changed.'
    return back(f'/teacher/task/{tid}', request, msg if saved or not bad else None)


# ---------------- announcements ----------------

@router.get('/announcements')
def announcements_page(request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    items = list(db.scalars(select(Announcement).where(Announcement.course_id == cid()).order_by(Announcement.created_at.desc()).limit(100)))
    teams = sorted({u.team for u in db.scalars(select(User).where(User.with_role('student'))) if u.team})
    from .. import delivery
    from ..models import Course
    c = db.get(Course, cid())
    sent = {a.id: delivery.report(db, a)[2:] for a in items if a.send_email}      # 2.16.0: "28 of 28 delivered"
    return render(request, 'teacher/announcements.html', user=user, items=items, teams=teams, sent=sent,
                  email_ok=config.email_configured() or bool(c and c.demo_env_id))


@router.get('/announcements/{aid}/delivery')
def announce_delivery(aid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    """2.16.0: per student, whether the announcement's email arrived."""
    from .. import delivery
    a = scoped(db, Announcement, aid)
    if not a:
        raise HTTPException(404)
    rows, counts, delivered, total = delivery.report(db, a)
    return render(request, 'teacher/announcement_delivery.html', user=user, a=a, rows=rows, counts=counts, delivered=delivered, total=total,
                  label=delivery.LABEL)


@router.post('/announcements')
def announce(request: Request, title: str = Form(''), body: str = Form(''), target: str = Form('all'), team: str = Form(''),
             send_email: str = Form(''), next: str = Form(''), user=Depends(require_staff), db: Session = Depends(get_db)):
    if not title.strip() or not body.strip():
        return back('/teacher/announcements', request, 'Write a title and a message.', 'error')
    if target not in ('all', 'team') or (target == 'team' and not team.strip()):
        return back('/teacher/announcements', request, 'Choose everyone or a team.', 'error')
    from ..models import Course
    c = db.get(Course, cid())
    a = Announcement(course_id=cid(), title=title.strip()[:200], body=body.strip()[:10000], target=target, target_team=team.strip() if target == 'team' else None,
                     send_email=bool(send_email) and (config.email_configured() or bool(c and c.demo_env_id)), created_by=user.id)
    db.add(a)
    db.flush()
    audit(db, request, user, 'announcement', f'announcement:{a.id}', audience=target, team=a.target_team, email=a.send_email)
    db.commit()
    if a.send_email:
        jobs.enqueue('app.tasks.announce', a.id)
    from ..web import guided_next
    if a.send_email and not guided_next(next):        # 2.16.0: straight to who received it
        return back(f'/teacher/announcements/{a.id}/delivery', request, 'Announcement posted and emailed to the class.')
    return back(guided_next(next) or '/teacher/announcements', request, 'Announcement posted' + (' and queued for email.' if a.send_email else '.'))


@router.post('/announcements/{aid}/toggle')
def announce_toggle(aid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    a = scoped(db, Announcement, aid)
    if not a:
        raise HTTPException(404)
    a.active = not a.active
    audit(db, request, user, 'announcement_' + ('show' if a.active else 'hide'), f'announcement:{a.id}')
    db.commit()
    return back('/teacher/announcements', request, 'Announcement ' + ('shown again.' if a.active else 'hidden.'))


# ---------------- sign-up approvals ----------------

@router.post('/student/{sid}/approve')
def approve(sid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    s = db.get(User, sid)
    if not s or s.approval != 'pending' or s.membership('student') is None:     # only sign-ups that joined THIS course
        raise HTTPException(404)
    if not s.email_verified:
        return back('/teacher/students', request, 'This person has not confirmed their email yet.', 'error')
    s.approval, s.active = 'approved', True
    audit(db, request, user, 'signup_approve', f'user:{s.id}', email=s.email)
    db.commit()
    return back('/teacher/students', request, f'{s.full_name} can now log in.')


@router.post('/student/{sid}/reject')
def reject(sid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    s = db.get(User, sid)
    if not s or s.approval != 'pending' or s.membership('student') is None:     # only sign-ups that joined THIS course
        raise HTTPException(404)
    audit(db, request, user, 'signup_reject', f'user:{s.id}', email=s.email)
    from ..models import CourseMember as _CM
    others = db.scalar(select(func.count()).select_from(_CM).where(_CM.user_id == s.id, _CM.course_id != cid()))
    if others:                       # the account is in another course too: only take it out of this one
        db.delete(s.membership('student'))
    else:
        db.delete(s)
    db.commit()
    return back('/teacher/students', request, 'Sign-up removed.')


# ---------------- analysis ----------------

def analysis_data(db, params):
    """The chosen analytics view and its filters (app/analytics.py). Not cached: the numbers must match the records now."""
    from .. import analytics
    return analytics.build(db, params)


@router.get('/analysis')
def analysis(request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    data = analysis_data(db, request.query_params)
    if data.get('scope') == 'student':
        return render(request, 'teacher/analysis_student.html', user=user, A=data)
    risk = data['view'].get('risk') or []
    explains = {r['user'].id: tasks.latest_job(db, 'at_risk', f'user:{r["user"].id}') for r in risk}
    return render(request, 'teacher/analysis.html', user=user, A=data, V=data['view'], risk=risk, explains=explains,
                  rules=logic.AT_RISK_RULES, ai_ok=policy.ai_on())


@router.get('/analysis.csv')
def analysis_csv(request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    from .. import analytics
    data = analysis_data(db, request.query_params)
    if data.get('scope') == 'student':
        return Response('\ufeff' + analytics.student_csv(data), media_type='text/csv; charset=utf-8',
                        headers={'Content-Disposition': 'attachment; filename="analytics-student.csv"'})
    return Response('\ufeff' + analytics.to_csv(data), media_type='text/csv; charset=utf-8',
                    headers={'Content-Disposition': f'attachment; filename="analytics-{data["view"]["key"]}.csv"'})


@router.post('/at-risk/{uid}/explain')
def at_risk_explain(uid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    s = db.get(User, uid)
    if not s or not s.is_student:
        raise HTTPException(404)
    tasks.start_ai(db, 'at_risk', f'user:{uid}', user, user_id=uid)
    return back('/teacher/analysis?view=support#at-risk', request, 'Asked the local AI for an explanation. It appears here in a minute.')


# ---------------- AI assessment ----------------

@router.post('/quiz/{qid}/ai')
def quiz_ai(qid: int, request: Request, enabled: str = Form(''), mode: str = Form('draft'), user=Depends(require_staff), db: Session = Depends(get_db)):
    q = scoped(db, Quiz, qid)
    if not q:
        raise HTTPException(404)
    q.ai_enabled, q.ai_mode = bool(enabled), 'final' if mode == 'final' else 'draft'
    audit(db, request, user, 'ai_settings', f'quiz:{q.key}', enabled=q.ai_enabled, mode=q.ai_mode)
    db.commit()
    return back(f'/teacher/quiz/{qid}', request, 'AI assessment ' + (f'on ({q.ai_mode}).' if q.ai_enabled else 'off.'))


@router.post('/task/{tid}/ai')
def task_ai(tid: int, request: Request, enabled: str = Form(''), mode: str = Form('draft'), rubric: str = Form(''), rubric_hidden: str = Form(''),
            user=Depends(require_staff), db: Session = Depends(get_db)):
    t = scoped(db, Task, tid)
    if not t:
        raise HTTPException(404)
    t.ai_enabled, t.ai_mode, t.rubric = bool(enabled), 'final' if mode == 'final' else 'draft', rubric.strip()[:5000] or None
    t.rubric_hidden = bool(rubric_hidden)
    audit(db, request, user, 'ai_settings', f'task:{t.id}', enabled=t.ai_enabled, mode=t.ai_mode)
    db.commit()
    return back(f'/teacher/task/{tid}', request, 'AI assessment ' + (f'on ({t.ai_mode}).' if t.ai_enabled else 'off.'))


@router.post('/answer/{aid}/ai')
def answer_ai(aid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    ans = scoped(db, Answer, aid)
    if not ans or ans.attempt.status != 'submitted':
        raise HTTPException(404)
    if not ans.attempt.quiz.ai_enabled:
        return back(f'/teacher/attempt/{ans.attempt_id}', request, 'Turn on AI assessment for this quiz first (on the quiz page).', 'error')
    q = next((x for x in ans.attempt.snapshot['questions'] if x['id'] == ans.question_id), {})
    if quizfmt.qtype(q) != 'open':
        return back(f'/teacher/attempt/{ans.attempt_id}', request, 'AI assessment is for written answers.', 'error')
    tasks.start_ai(db, 'assess_answer', f'answer:{aid}', user, answer_id=aid)
    return back(f'/teacher/attempt/{ans.attempt_id}#ans{aid}', request, 'Asked the local AI to assess this answer.')


@router.post('/answer/{aid}/ai-accept')
def answer_ai_accept(aid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    ans = scoped(db, Answer, aid)
    if not ans or ans.ai_points is None:
        raise HTTPException(404)
    before = ans.points
    ans.manual_points = ans.ai_points
    ans.feedback = ans.feedback or ans.ai_feedback
    logic.recompute(ans.attempt)
    ans.attempt.graded_by, ans.attempt.graded_at = user.id, now()
    audit(db, request, user, 'ai_accept', f'answer:{aid}', before=before, after=ans.ai_points, model=ans.ai_model)
    db.commit()
    return back(f'/teacher/attempt/{ans.attempt_id}#ans{aid}', request, 'AI score accepted. You can still change it.')


def get_sub(db, sid):
    s = scoped(db, Submission, sid)
    if not s:
        raise HTTPException(404)
    return s


@router.post('/submission/{sid}/ai')
def submission_ai(sid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    s = get_sub(db, sid)
    if not s.task.ai_enabled:
        return back(f'/teacher/submission/{sid}', request, 'Turn on AI assessment for this task first (on the task page).', 'error')
    tasks.start_ai(db, 'assess_submission', f'submission:{sid}', user, submission_id=sid)
    return back(f'/teacher/submission/{sid}', request, 'Asked the local AI to assess this submission.')


@router.post('/submission/{sid}/ai-feedback')
def submission_ai_feedback(sid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    get_sub(db, sid)
    tasks.start_ai(db, 'draft_feedback', f'submission:{sid}', user, submission_id=sid)
    return back(f'/teacher/submission/{sid}', request, 'Asked the local AI for a feedback draft.')


@router.post('/submission/{sid}/ai-accept')
def submission_ai_accept(sid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    s = get_sub(db, sid)
    if s.ai_score is None:
        raise HTTPException(404)
    before = s.grade
    s.grade, s.graded_by, s.graded_at = s.ai_score, user.id, now()
    s.feedback = s.feedback or s.ai_feedback
    audit(db, request, user, 'ai_accept', f'submission:{sid}', before=before, after=s.ai_score, model=s.ai_model)
    db.commit()
    return back(f'/teacher/submission/{sid}', request, 'AI score accepted. You can still change it.')


@router.post('/task/{tid}/similarity')
def similarity(tid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    if not scoped(db, Task, tid):
        raise HTTPException(404)
    tasks.start_ai(db, 'similarity', f'task:{tid}', user, task_id=tid)
    return back(f'/teacher/task/{tid}#similarity', request, 'Similarity check started.')


def _course_week_material(db, week):
    """2.6.1: a course with its own week content (e.g. the demo course) drafts from that, not from the repository's weeks."""
    from .materials import week_content
    w = week_content(db, cid()).get(str(week))
    if not w:
        return ''
    parts = [w.get('title', '')]
    for k in ('intro', 'objectives', 'lecture', 'reading', 'tutorial', 'practical', 'team'):
        v = w.get(k)
        parts.append('\n'.join(v) if isinstance(v, list) else str(v or ''))
    return '\n\n'.join(x for x in parts if x.strip())


@router.post('/ai/questions/{jid}/create')
def questions_create(jid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    """2.6.1: turn a reviewed draft into a LOCKED practice set in the editor. Students see nothing until a teacher unlocks it."""
    from .authoring import _create
    job = scoped(db, AIJob, jid)
    if not job or job.kind != 'questions' or job.status != 'done' or not (job.result or {}).get('draft'):
        raise HTTPException(404)
    made = (job.result or {}).get('quiz_id')
    if made and db.get(Quiz, made):                    # one set per draft: a second click opens the same set
        return back(f'/teacher/author/{made}', request, 'This draft already has a practice set (locked): continue reviewing it.')
    content = json.loads(json.dumps(job.result['draft']))
    if not content.get('questions'):
        return back(f'/teacher/ai/questions/{jid}', request, 'No usable question in this draft.', 'error')
    week = int(content.get('week') or job.params.get('week') or 1)
    content.update(ai_draft=True, title=f'{policy.unit_label(week, False)} practice set (AI draft, review before use)')
    q = _create(db, content, 'portal', user, request)
    job.result = dict(job.result, quiz_id=q.id)
    audit(db, request, user, 'quiz_create_from_ai_draft', f'quiz:{q.key}', job=job.id, questions=len(content['questions']))
    db.commit()
    return back(f'/teacher/author/{q.id}', request, 'Practice set created from the AI draft. It is LOCKED: review and edit each question, then unlock it for students.')


@router.get('/ai/questions')
def questions_page(request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    recent = list(db.scalars(select(AIJob).where(AIJob.course_id == cid(), AIJob.kind == 'questions').order_by(AIJob.id.desc()).limit(10)))
    wk = request.query_params.get('week', '')                   # 2.17.0: the integrity advisor opens it for the quiz's week
    return render(request, 'teacher/questions.html', user=user, recent=recent, types=quizfmt.AUTO_TYPES, ai_ok=policy.ai_on(),
                  week=int(wk) if wk.isdigit() else None)


@router.post('/ai/questions')
def questions_start(request: Request, week: int = Form(1), n: int = Form(5), material: str = Form(''), types: list[str] = Form(default=[]),
                    user=Depends(require_staff), db: Session = Depends(get_db)):
    if not 1 <= week <= policy.n_units():
        raise HTTPException(400)
    types = [t for t in types if t in quizfmt.AUTO_TYPES] or ['single', 'true_false', 'short_answer']
    text = material.strip() or _course_week_material(db, week) or tasks.week_material(week)
    if not text:
        return back('/teacher/ai/questions', request, 'No material: paste some text, or choose a week that has pages.', 'error')
    from ..assist import gateway as G
    pasted = bool(material.strip())   # pasted text is not known to be published material: it stays on the server
    personal = (not pasted) and policy.ai_on('questions') and G.ready(db, user, 'drafts')[0] and G.course_policy(db, cid(), 'drafts')
    params = dict(week=week, n=max(1, min(10, n)), types=types, material=text[:7000], personal=personal, pasted=pasted)
    if personal:                      # the teacher's own free AI first (published material only); the server's model as fallback
        from .. import jobs
        job = AIJob(kind='questions', course_id=cid(), target=f'week:{week}', requested_by=user.id, params=params)
        db.add(job)
        db.commit()
        jobs.enqueue('app.tasks.run_ai', job.id)
        db.refresh(job)
        msg = 'Asked your own AI (free models only) for question drafts; the institution\'s model is the fallback.'
    else:
        job = tasks.start_ai(db, 'questions', f'week:{week}', user, **params)
        msg = 'Asked the institution\'s AI for question drafts. This can take a few minutes.'
    audit(db, request, user, 'ai_question_drafts', f'week:{week}', personal=personal)
    db.commit()
    return back(f'/teacher/ai/questions/{job.id}', request, msg)


@router.get('/ai/questions/{jid}')
def questions_result(jid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    job = scoped(db, AIJob, jid)
    if not job or job.kind != 'questions':
        raise HTTPException(404)
    draft = json.dumps(job.result['draft'], indent=2, ensure_ascii=False) if job.result else ''
    from datetime import timedelta as _td
    age = (now() - job.created_at) if job.created_at else _td(0)
    stale = int(age.total_seconds() // 60) if job.status in ('queued', 'running') and age > _td(seconds=config.AI_TIMEOUT + 120) else 0
    return render(request, 'teacher/question_job.html', user=user, job=job, draft=draft, stale=stale)


@router.get('/ai/questions/{jid}/draft.json')
def questions_download(jid: int, user=Depends(require_staff), db: Session = Depends(get_db)):
    job = scoped(db, AIJob, jid)
    if not job or job.kind != 'questions' or not (job.result or {}).get('draft'):
        raise HTTPException(404)
    return Response(json.dumps(job.result['draft'], indent=2, ensure_ascii=False), media_type='application/json',
                    headers={'Content-Disposition': f'attachment; filename="ai-draft-week-{job.params["week"]:02d}.json"'})


# ---------------- admin settings ----------------

@router.get('/settings')
def settings_page(request: Request, user=Depends(require_admin)):
    return RedirectResponse('/admin/email', status_code=303)


def _old_settings_page(request: Request, user=Depends(require_admin), db: Session = Depends(get_db)):
    preview = digest.build(db, use_ai=False) if request.query_params.get('preview') else None
    return render(request, 'teacher/settings.html', user=user, sem=settings.get(db, 'semester'), dg=settings.get(db, 'digest'),
                  email_ok=config.email_configured(), ai_ok=policy.ai_on(), queue_ok=bool(config.REDIS_URL),
                  smtp_user=config.SMTP_USER, preview=preview, in_semester=digest.in_semester(db), allowlist=config.MAIL_ALLOWLIST)


@router.post('/settings')
def settings_save(request: Request, start: str = Form(''), end: str = Form(''), time: str = Form('08:00'), recipients: str = Form(''),
                  enabled: str = Form(''), user=Depends(require_admin), db: Session = Depends(get_db)):
    from datetime import date
    try:
        s = date.fromisoformat(start).isoformat() if start else None
        e = date.fromisoformat(end).isoformat() if end else None
    except ValueError:
        return back('/teacher/settings', request, 'Dates must be valid.', 'error')
    if s and e and e < s:
        return back('/teacher/settings', request, 'The semester must end after it starts.', 'error')
    if not re.fullmatch(r'([01]\d|2[0-3]):[0-5]\d', time):
        return back('/teacher/settings', request, 'Send time must look like 08:00.', 'error')
    rcp = [r.strip().lower() for r in re.split(r'[,\s]+', recipients) if r.strip()]
    if any(not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', r) for r in rcp):
        return back('/teacher/settings', request, 'Recipients must be email addresses.', 'error')
    sem_before, dg = settings.get(db, 'semester'), settings.get(db, 'digest')
    dg_before = dict(dg)
    settings.put(db, 'semester', {'start': s, 'end': e}, user)
    dg.update(time=time, recipients=rcp, enabled=bool(enabled))
    settings.put(db, 'digest', dg, user)
    audit(db, request, user, 'settings_change', 'semester/digest', before={'semester': sem_before, 'digest': dg_before},
          after={'semester': {'start': s, 'end': e}, 'digest': dg})
    db.commit()
    return back('/teacher/settings', request, 'Settings saved.')


@router.post('/settings/test-email')
def test_email(request: Request, user=Depends(require_admin), db: Session = Depends(get_db)):
    """Sends only to the admin's own address."""
    if not config.email_configured():
        return back('/teacher/settings', request, 'Email is not configured.', 'error')
    if not user.email:
        return back('/teacher/settings', request, 'Your account has no email address.', 'error')
    jobs.enqueue('app.tasks.send_email', user.email, 'Test email from ' + mailer.site_name(), 'test', {'who': user.full_name})
    audit(db, request, user, 'email_test', None, to=user.email)
    db.commit()
    return back('/teacher/settings', request, f'Test email queued to {user.email}.')


@router.post('/settings/digest-to-me')
def digest_to_me(request: Request, user=Depends(require_admin), db: Session = Depends(get_db)):
    """Today's digest, sent only to the admin's own address (the real recipients get nothing)."""
    if not config.email_configured() or not user.email:
        return back('/teacher/settings', request, 'Email is not configured, or your account has no email.', 'error')
    jobs.enqueue('app.tasks.send_digest', True, user.email, cid(), timeout=config.AI_TIMEOUT + 120)
    return back('/teacher/settings', request, f'Digest queued to {user.email} only.')


# ---------------- one-click AI Assessment of a whole quiz or task (always reviewed before release) ----------------

from fastapi.responses import JSONResponse  # noqa: E402

from .. import batch, quizfmt as _qf  # noqa: E402


@router.post('/quiz/{qid}/ai-batch')
def quiz_ai_batch(qid: int, request: Request, quick: str = Form(''), user=Depends(require_staff), db: Session = Depends(get_db)):
    q = scoped(db, Quiz, qid)
    if not q or q.kind != 'graded':
        raise HTTPException(404)
    batch.start(db, f'quiz:{qid}', user, quick=bool(quick))
    return back(f'/teacher/quiz/{qid}#ai-assessment', request)


@router.post('/task/{tid}/ai-batch')
def task_ai_batch(tid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    if not scoped(db, Task, tid):
        raise HTTPException(404)
    batch.start(db, f'task:{tid}', user)
    return back(f'/teacher/task/{tid}#ai-assessment', request)


def get_batch(db, jid):
    j = scoped(db, AIJob, jid)
    if not j or j.kind != 'batch':
        raise HTTPException(404)
    return j


@router.get('/ai-batch/{jid}/status')
def batch_status(jid: int, user=Depends(require_staff), db: Session = Depends(get_db)):
    j = get_batch(db, jid)
    st = batch.read_state(db, j)
    if st.get('state') in ('queued', 'running') and st.get('started'):
        import time as _t
        st['elapsed'] = int(_t.time() - st['started'])
    return JSONResponse(st, headers={'Cache-Control': 'no-store'})


@router.post('/ai-batch/{jid}/cancel')
def batch_cancel(jid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    j = get_batch(db, jid)
    batch.request_cancel(j.id)
    audit(db, request, user, 'ai_batch_cancel', j.target)
    db.commit()
    kind, tid = j.target.split(':')
    return back(f'/teacher/{kind}/{tid}#ai-assessment', request, 'Cancelling: the current item finishes first.')


@router.post('/ai-batch/{jid}/retry')
def batch_retry(jid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    j = get_batch(db, jid)
    if j.status in ('queued', 'running'):
        return back('/teacher', request, 'That assessment is still running.', 'error')
    j.status = 'queued'
    audit(db, request, user, 'ai_batch_retry', j.target)
    db.commit()
    jobs.enqueue('app.batch.run_batch', j.id, True, timeout=6 * 3600)
    kind, tid = j.target.split(':')
    return back(f'/teacher/{kind}/{tid}#ai-assessment', request, 'Retrying the failed items.')


def review_rows(db, quiz):
    rows = []
    atts = list(db.scalars(select(Attempt).where(Attempt.quiz_id == quiz.id, Attempt.status == 'submitted').order_by(Attempt.user_id, Attempt.number)))
    for a in atts:
        qs = {q['id']: q for q in a.snapshot['questions']}
        auto = ai_open = total = 0.0
        items = []
        for ans in a.answers:
            q = qs.get(ans.question_id, {})
            is_open = _qf.qtype(q) == 'open'
            if ans.manual_points is not None:
                got = ans.manual_points
            elif is_open and ans.ai_points is not None:
                got = ans.ai_points
            else:
                got = ans.auto_points
            if is_open:
                ai_open += ans.ai_points or 0
            else:
                auto += ans.points
            total += got
            items.append({'ans': ans, 'q': q, 'open': is_open, 'got': got, 'fb': ans.feedback if ans.feedback is not None else (ans.ai_feedback or '')})
        rows.append({'a': a, 'auto': auto, 'ai_open': ai_open, 'total': total, 'qitems': items,
                     'summary': a.feedback if a.feedback is not None else (a.ai_summary or '')})
    return rows


@router.get('/quiz/{qid}/ai-review')
def ai_review(qid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    q = scoped(db, Quiz, qid)
    if not q:
        raise HTTPException(404)
    j = batch.latest(db, f'quiz:{qid}')
    return render(request, 'teacher/ai_review.html', user=user, q=q, job=j, rows=review_rows(db, q),
                  klass=(j.result or {}).get('class') if j else None)


@router.post('/quiz/{qid}/ai-review')
async def ai_review_save(qid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    """Save the teacher's edits; with accept_all, every AI mark and feedback still untouched becomes the teacher's."""
    q = scoped(db, Quiz, qid)
    if not q:
        raise HTTPException(404)
    form = await request.form()
    accept_all = bool(form.get('accept_all'))
    changes, accepted = [], 0
    for row in review_rows(db, q):
        a = row['a']
        for it in row['qitems']:
            ans = it['ans']
            raw = (form.get(f'pts_{ans.id}') or '').strip()
            fb = form.get(f'fb_{ans.id}')
            if raw:
                try:
                    v = float(raw)
                except ValueError:
                    return back(f'/teacher/quiz/{qid}/ai-review', request, f'Marks for {a.user.full_name}, {ans.question_id} must be a number.', 'error')
                if not 0 <= v <= ans.max_points:
                    return back(f'/teacher/quiz/{qid}/ai-review', request, f'Marks for {ans.question_id} must be 0 to {ans.max_points:g}.', 'error')
                if v != it['got'] or (it['open'] and ans.manual_points is None and accept_all):
                    if v != it['got']:
                        changes.append({'student': a.user.username, 'q': ans.question_id, 'from': it['got'], 'to': v, 'ai': ans.ai_points})
                    if it['open'] or v != ans.auto_points:
                        ans.manual_points = v
            elif accept_all and it['open'] and ans.manual_points is None and ans.ai_points is not None:
                ans.manual_points = ans.ai_points
                accepted += 1
            if fb is not None and fb.strip() != (it['fb'] or '').strip():
                changes.append({'student': a.user.username, 'q': ans.question_id, 'feedback': 'edited'})
                ans.feedback = fb.strip()[:5000] or None
            elif accept_all and ans.feedback is None and ans.ai_feedback:
                ans.feedback = ans.ai_feedback
        summ = form.get(f'sum_{a.id}')
        if summ is not None and summ.strip() != (row['summary'] or '').strip():
            a.feedback = summ.strip()[:10000] or None
            changes.append({'student': a.user.username, 'summary': 'edited'})
        elif accept_all and a.feedback is None and a.ai_summary:
            a.feedback = a.ai_summary
        logic.recompute(a)
        if accept_all or changes:
            a.graded_by, a.graded_at = user.id, now()
    audit(db, request, user, 'ai_review_accept_all' if accept_all else 'ai_review_edit', f'quiz:{q.key}', changes=changes[:200],
          accepted_ai_marks=accepted)
    db.commit()
    return back(f'/teacher/quiz/{qid}/ai-review', request,
                ('All marks and feedback accepted. ' if accept_all else 'Saved. ') + 'Students see nothing until you release the results.')


@router.get('/task/{tid}/ai-review')
def task_ai_review(tid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    t = scoped(db, Task, tid)
    if not t:
        raise HTTPException(404)
    j = batch.latest(db, f'task:{tid}')
    subs = list(db.scalars(select(Submission).where(Submission.task_id == tid).order_by(Submission.user_id)))
    return render(request, 'teacher/ai_review_task.html', user=user, t=t, job=j, subs=subs, klass=(j.result or {}).get('class') if j else None)


@router.post('/task/{tid}/ai-review')
async def task_ai_review_save(tid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    """Tasks: a grade is visible to the student once saved, so this is the release step for tasks."""
    t = scoped(db, Task, tid)
    if not t:
        raise HTTPException(404)
    form = await request.form()
    publish = bool(form.get('publish'))
    changes = []
    for s in db.scalars(select(Submission).where(Submission.task_id == tid)):
        raw = (form.get(f'grade_{s.id}') or '').strip()
        fb = (form.get(f'fb_{s.id}') or '').strip()
        if not publish and not raw:
            continue
        try:
            g = float(raw.replace(',', '.')) if raw else s.ai_score
        except ValueError:
            return back(f'/teacher/task/{tid}/ai-review', request, f'"{raw[:20]}" is not a number. Nothing was saved; correct it and save again.', 'error')
        if g is None or not 0 <= g <= t.max_points:
            continue
        if g != s.grade or fb != (s.feedback or ''):
            changes.append({'student': s.user.username, 'from': s.grade, 'to': g, 'ai': s.ai_score})
            s.grade, s.feedback, s.graded_by, s.graded_at = g, fb or s.ai_feedback, user.id, now()
    audit(db, request, user, 'ai_review_publish' if publish else 'ai_review_edit', f'task:{tid}', changes=changes[:200])
    db.commit()
    return back(f'/teacher/task/{tid}/ai-review', request, f'{len(changes)} grades saved; students now see them.')


@router.post('/ai/job/{jid}/again')
def job_again(jid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    """2.6.4: start a failed AI request again (an interrupted one, or one that failed for another reason)."""
    from urllib.parse import urlparse
    job = scoped(db, AIJob, jid)
    if not job or job.status != 'failed' or job.kind not in tasks.KINDS:
        raise HTTPException(404)
    new = tasks.run_again(db, job, user)
    audit(db, request, user, 'ai_run_again', f'ai_job:{job.id}', new=new.id, kind=job.kind)
    db.commit()
    if job.kind == 'questions':
        return back(f'/teacher/ai/questions/{new.id}', request, 'Started again.')
    ref = urlparse(request.headers.get('referer') or '')
    to = ref.path if ref.path.startswith('/teacher/') and ref.netloc in ('', request.url.netloc) else '/teacher'
    return back(to + (f'?{ref.query}' if ref.query and to != '/teacher' else ''), request, 'Started again. The page refreshes when it is done.')
