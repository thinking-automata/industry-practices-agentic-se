"""Reflections and fillable documents (2.2): students write and submit in the LMS; teachers set them up once, review,
give feedback and release it."""
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import forms as F, policy, teams
from ..db import get_db
from ..models import FormResponse, FormTemplate, FormVersion, User, now
from ..security import audit, csrf_protect, flash, require_staff, require_student
from ..web import parse_local, render
from ..ctx import course_id as cid
from ..scope import scoped  # noqa: F401  (objects here are checked against cid() directly)

router = APIRouter(dependencies=[Depends(csrf_protect)])


def go(url, request, msg=None, kind='ok'):
    if msg:
        flash(request, msg, kind)
    return RedirectResponse(url, status_code=303)


def _template(db, tid):
    t = db.get(FormTemplate, tid)
    if t is None or t.course_id != cid():
        raise HTTPException(404)
    policy.require_feature('reflections' if t.kind == 'reflection' else 'templates')
    return t


# ---------------- students ----------------

@router.get('/reflections')
def my_reflections(request: Request, user=Depends(require_student), db: Session = Depends(get_db)):
    if not (policy.feature('reflections') or policy.feature('templates')):
        raise HTTPException(404, 'This part of the course is turned off by your teacher.')
    team = teams.team_of(db, user.id)
    items = F.student_items(db, user, team)
    for i in items:
        i['status_text'] = F.status_text(i)
    return render(request, 'forms/mine.html', user=user, items=items, team=team, only_team=bool(request.query_params.get('team')))


@router.get('/forms/{tid}')
def form_page(tid: int, request: Request, week: int = 0, user=Depends(require_student), db: Session = Depends(get_db)):
    return _form_page(tid, request, week, user, db)


def _form_page(tid, request, week, user, db, mine=None, status_code=200):
    t = _template(db, tid)
    from .. import release                                  # 2.19.0: conditional release
    why = release.check(db, user, 'form', t.id)
    if why:
        return render(request, 'student/locked.html', user=user, item_title=t.title, reasons=why, back='/reflections')
    if week not in F.open_weeks(t):
        raise HTTPException(404, 'This activity is not open for that week.')
    team = teams.team_of(db, user.id)
    try:
        r = F.response(db, t, week, user, team)
    except F.FormError as e:
        return go('/student/team', request, str(e), 'error')
    history = list(db.scalars(select(FormVersion).where(FormVersion.response_id == r.id).order_by(FormVersion.submitted_at.desc()))) if r else []
    names = {u.id: u.full_name for u in db.scalars(select(User).where(User.id.in_([r.saved_by, r.submitted_by] if r else [-1])))} if r else {}
    members = teams.members(db, team) if (team and t.owner == 'team') else []
    return render(request, 'forms/fill.html', status_code=status_code, user=user, t=t, week=week, r=r, team=team, due=F.due_of(t, week),
                  history=history, mine=mine or {}, members=members, checkin=_checkin_ctx(db, t, week, user),
                  names=names, read_only=bool(r and r.status == 'submitted' and r.feedback_released) or policy.get('course').get('read_only'),
                  words=F.words)


def _checkin_ctx(db, t, week, user):
    """2.12.8 (Q-10): the optional check-in on the student's own weekly reflection (None where it does not apply)."""
    from .. import checkins as CK
    from ..ctx import course_id
    c = CK.cfg(db)
    if not (c['enabled'] and CK.applies(t, week)):
        return None
    return {'faces': CK.FACES, 'mine': CK.mine(db, user, course_id(), week), 'named': c['named'], 'threshold': CK.THRESHOLD}


@router.post('/forms/{tid}/sign')
def form_sign(tid: int, request: Request, week: int = 0, agree: str = Form(''), user=Depends(require_student), db: Session = Depends(get_db)):
    t = _template(db, tid)
    if week not in F.open_weeks(t):
        raise HTTPException(404)
    try:
        F.sign(db, t, week, user, bool(agree))
    except F.FormError as e:
        db.rollback()
        return go(f'/forms/{t.id}', request, str(e), 'error')
    audit(db, request, user, 'form_sign', f'form:{t.id}', agree=bool(agree))
    db.commit()
    return go(f'/forms/{t.id}' + (f'?week={week}' if week else ''), request, 'You signed the charter.' if agree else 'Your signature was removed.')


@router.post('/forms/{tid}/save')
async def form_save(tid: int, request: Request, week: int = 0, user=Depends(require_student), db: Session = Depends(get_db)):
    """Autosave (JSON, from the page script) and the Save draft / Submit buttons (form post)."""
    t = _template(db, tid)
    from .. import release
    if release.check(db, user, 'form', t.id):
        raise HTTPException(403, 'This form is not open for you yet.')
    form = await request.form()
    is_json = request.headers.get('x-autosave') == '1'
    answers = F.clean_answers(t, form.get)
    submit = bool(form.get('submit')) and not is_json
    url = f'/forms/{t.id}' + (f'?week={week}' if week else '')
    try:
        r = F.save(db, t, week, user, answers, form.get('version'), submit)
    except F.FormError as e:
        msg = ('A teammate saved a newer version while you were writing. Your text was NOT saved; copy it, reload the page and merge.'
               if str(e) == 'stale' else str(e))
        if str(e).startswith('Answer these'):
            db.commit()                              # the draft is kept even though submitting was refused
        else:
            db.rollback()
        if is_json:
            return JSONResponse({'ok': False, 'error': msg, 'stale': str(e) == 'stale'}, status_code=409 if str(e) == 'stale' else 400)
        if str(e) == 'stale':                       # keep what the student typed: show it next to the teammate's newer version
            flash(request, 'A teammate saved a newer version while you were writing. The newer version is in the boxes; '
                           'your own text is shown under each question so you can copy what you need, then save.', 'error')
            return _form_page(t.id, request, week, user, db, mine=answers, status_code=409)
        return go(url, request, msg, 'error')
    from .. import checkins as CK                           # 2.12.8 (Q-10): the optional check-in rides along with any save
    if CK.cfg(db)['enabled'] and CK.applies(t, week) and form.get('checkin_mood') is not None:
        from ..ctx import course_id
        CK.save(db, user, course_id(), week, form.get('checkin_mood'), form.get('checkin_comment'))
    if submit:
        audit(db, request, user, 'form_submit', f'form:{t.id}', week=week, kind=t.kind, version=r.version)
    db.commit()
    if is_json:
        from ..web import fmt_dt
        return JSONResponse({'ok': True, 'version': r.version, 'saved': fmt_dt(r.saved_at)})
    return go(url, request, ('Submitted. Your teacher can see it now' + (' and so can your team.' if t.owner == 'team' or t.visibility == 'team' else '.')
                             + ' You can still change and resubmit it until feedback is given.') if submit else 'Draft saved.')


# ---------------- teachers ----------------

@router.get('/teacher/forms')
def forms_admin(request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    if not (policy.feature('reflections') or policy.feature('templates')):
        if policy.feature('peer_feedback'):
            return go('/teacher/feedback-forms', request)
        raise HTTPException(404, 'This part of the course is turned off.')
    ts = list(db.scalars(select(FormTemplate).where(FormTemplate.course_id == cid()).order_by(FormTemplate.active.desc(), FormTemplate.kind.desc(), FormTemplate.id)))
    rows = []
    for t in ts:
        wk = max([w for w in F.open_weeks(t)] or [0]) if t.active else 0
        _, stats = F.completion(db, t, wk) if t.active else (None, None)
        rows.append((t, wk, stats))
    return render(request, 'forms/admin.html', user=user, rows=rows, repo=F.repo_templates(), weeks_text=F.weeks_text,
                  awaiting=F.awaiting_feedback(db))


def _template_from_form(t, form):
    title = (form.get('title') or '').strip()[:200]
    if not title:
        raise F.FormError('Give the activity a title.')
    qs = F.questions_from_lines(form.get('questions'))
    if not qs:
        raise F.FormError('Add at least one question, one per line.')
    t.title, t.intro = title, (form.get('intro') or '').strip()[:3000]
    t.kind = 'document' if form.get('kind') == 'document' else 'reflection'
    t.owner = 'team' if form.get('owner') == 'team' else 'individual'
    t.questions = qs
    t.weeks = F.parse_weeks(form.get('weeks'))
    dd = (form.get('due_days') or '').strip()
    t.due_days = int(dd) if dd.isdigit() and int(dd) <= 30 else None
    t.due_at = parse_local(form.get('due_at')) if not t.weeks else None
    t.visibility = 'team' if (t.owner == 'team' or form.get('visibility') == 'team') else 'staff'
    t.graded = bool(form.get('graded'))
    try:
        t.max_points = float(form.get('max_points')) if t.graded and form.get('max_points') else None
    except ValueError:
        raise F.FormError('Points must be a number.')
    t.updated_at = now()


@router.get('/teacher/forms/new')
def form_new_page(request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    if not (policy.feature('reflections') or policy.feature('templates')):
        raise HTTPException(404, 'This part of the course is turned off.')
    return render(request, 'forms/edit.html', user=user, t=None, qlines='', weeks_text='')


@router.post('/teacher/forms/new')
async def form_new(request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    if not (policy.feature('reflections') or policy.feature('templates')):
        raise HTTPException(404, 'This part of the course is turned off.')
    form = await request.form()
    t = FormTemplate(course_id=cid(), created_by=user.id, questions=[], title='')
    try:
        _template_from_form(t, form)
    except F.FormError as e:
        return go('/teacher/forms/new', request, str(e), 'error')
    db.add(t)
    db.flush()
    audit(db, request, user, 'form_create', f'form:{t.id}', title=t.title, weeks=t.weeks)
    db.commit()
    return go('/teacher/forms', request, f'"{t.title}" is set up' + (f' for weeks {F.weeks_text(t.weeks)}' if t.weeks else '') + '. Students see it when its week opens.')


@router.post('/teacher/forms/import')
def form_import(request: Request, name: str = Form(''), kind: str = Form('document'), owner: str = Form('team'), weeks: str = Form(''),
                user=Depends(require_staff), db: Session = Depends(get_db)):
    policy.require_feature('templates' if kind == 'document' else 'reflections')
    try:
        t = F.import_repo_template(db, user, name, 'reflection' if kind == 'reflection' else 'document',
                                   'individual' if owner == 'individual' else 'team', F.parse_weeks(weeks))
    except F.FormError as e:
        return go('/teacher/forms', request, str(e), 'error')
    audit(db, request, user, 'form_import', f'form:{t.id}', source=t.source)
    db.commit()
    return go(f'/teacher/forms/{t.id}/edit', request, f'"{t.title}" made from {name}. Check the questions, then save.')


@router.get('/teacher/forms/{tid}/edit')
def form_edit_page(tid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    t = _template(db, tid)
    from ..web import local_input
    return render(request, 'forms/edit.html', user=user, t=t, qlines=F.questions_to_lines(t.questions), weeks_text=F.weeks_text(t.weeks),
                  due_input=local_input(t.due_at))


@router.post('/teacher/forms/{tid}/edit')
async def form_edit(tid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    t = _template(db, tid)
    form = await request.form()
    if form.get('toggle'):
        t.active = not t.active
        audit(db, request, user, 'form_toggle', f'form:{t.id}', active=t.active)
        db.commit()
        return go('/teacher/forms', request, f'"{t.title}" ' + ('opened again.' if t.active else 'closed. Answers are kept.'))
    try:
        _template_from_form(t, form)
    except F.FormError as e:
        return go(f'/teacher/forms/{tid}/edit', request, str(e), 'error')
    audit(db, request, user, 'form_edit', f'form:{t.id}', title=t.title, weeks=t.weeks)
    db.commit()
    return go('/teacher/forms', request, 'Saved. Answers already given are kept.')


@router.get('/teacher/forms/{tid}')
def form_review(tid: int, request: Request, week: int = -1, show: str = '', user=Depends(require_staff), db: Session = Depends(get_db)):
    t = _template(db, tid)
    weeks = F.open_weeks(t)
    if week == -1:
        week = max(weeks) if weeks else (t.weeks[0] if t.weeks else 0)
    rows, stats = F.completion(db, t, week)
    if show in ('none', 'draft', 'submitted'):
        rows = [r for r in rows if r['status'] == show]
    from .. import checkins as CK                           # 2.12.8 (Q-10): the week's check-in, class total from 3 answers
    from ..ctx import course_id
    ck = CK.week_summary(db, course_id(), week, CK.cfg(db)['named']) if (CK.cfg(db)['enabled'] and CK.applies(t, week)) else None
    return render(request, 'forms/review.html', user=user, t=t, week=week, weeks=t.weeks or [0], rows=rows, stats=stats, show=show,
                  due=F.due_of(t, week), ck=ck, ck_label=CK.LABEL, ck_face=CK.FACE)


@router.get('/teacher/forms/response/{rid}')
def response_page(rid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    r = db.get(FormResponse, rid)
    if r is None or r.course_id != cid():
        raise HTTPException(404)
    t = _template(db, r.template_id)
    history = list(db.scalars(select(FormVersion).where(FormVersion.response_id == r.id).order_by(FormVersion.submitted_at.desc())))
    who = db.get(User, r.submitted_by) if r.submitted_by else None
    from .. import policy, tasks
    ai_job = tasks.latest_job(db, 'reflection_feedback', f'form_response:{r.id}:v{r.version}')    # this version only
    use = request.query_params.get('use_ai') == '1' and ai_job is not None and ai_job.status == 'done' and ai_job.result
    return render(request, 'forms/response.html', user=user, t=t, r=r, history=history, who=who, words=F.words,
                  ai_job=ai_job, ai_ok=policy.ai_on('feedback'), use_ai=bool(use))


@router.post('/teacher/forms/response/{rid}/ai-feedback')
def response_ai_feedback(rid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    """2.6.1: ask the institution's own model for a feedback DRAFT (never sent outside the server, never released by itself)."""
    from .. import policy, tasks
    r = db.get(FormResponse, rid)
    if r is None or r.course_id != cid() or r.status != 'submitted':
        raise HTTPException(404)
    if r.user_id == user.id:
        raise HTTPException(403, 'You cannot ask for feedback on your own work.')
    if not policy.ai_on('feedback'):
        return go(f'/teacher/forms/response/{rid}', request, 'The institution\'s AI model is off on this server (Admin › AI).', 'error')
    tasks.start_ai(db, 'reflection_feedback', f'form_response:{rid}:v{r.version}', user, response_id=rid)
    audit(db, request, user, 'ai_reflection_feedback_request', f'form_response:{rid}')
    db.commit()
    return go(f'/teacher/forms/response/{rid}', request, 'Asked the institution\'s AI for a feedback draft. It appears here in a minute; nothing is sent to the student.')


@router.post('/teacher/forms/response/{rid}/feedback')
def response_feedback(rid: int, request: Request, feedback: str = Form(''), grade: str = Form(''), release: str = Form(''),
                      user=Depends(require_staff), db: Session = Depends(get_db)):
    r = db.get(FormResponse, rid)
    if r is None or r.course_id != cid():
        raise HTTPException(404)
    if r.user_id == user.id:
        raise HTTPException(403, 'You cannot give feedback on your own work.')
    t = _template(db, r.template_id)
    g = None
    if t.graded and grade.strip():
        try:
            g = float(grade.replace(',', '.'))
            assert t.max_points is None or 0 <= g <= t.max_points
        except (ValueError, AssertionError):
            return go(f'/teacher/forms/response/{rid}', request, f'The mark must be a number from 0 to {t.max_points:g}.', 'error')
    r.feedback, r.feedback_by, r.feedback_at = feedback.strip()[:10000] or None, user.id, now()
    r.grade = g if t.graded else None
    r.feedback_released = bool(release) and user.is_staff         # a teaching assistant drafts; faculty release (2.4)
    author = db.get(User, r.user_id) if r.user_id else None
    if r.feedback_released and author:                             # QA04 D17: the student is told
        from .. import automation
        automation.notify(db, author, 'notice', f'form-feedback:{r.id}', f'Feedback on your {t.title.lower()} is ready to read.',
                          f'/forms/{t.id}' + (f'?week={r.week}' if r.week else ''), email=False)
    audit(db, request, user, 'form_feedback', f'form_response:{r.id}', released=r.feedback_released, grade=r.grade)
    db.commit()
    return go(f'/teacher/forms/{t.id}?week={r.week}', request, 'Feedback saved' + (' and released to the student.' if r.feedback_released else (' as a draft: faculty release it to the student.' if not user.is_staff else ' as a draft (the student does not see it yet).')))


@router.post('/teacher/forms/{tid}/release')
def release_all(tid: int, request: Request, week: int = Form(0), user=Depends(require_staff), db: Session = Depends(get_db)):
    t = _template(db, tid)
    n = 0
    for r in db.scalars(select(FormResponse).where(FormResponse.template_id == t.id, FormResponse.week == week, FormResponse.feedback.is_not(None),
                                                   FormResponse.feedback_released.is_(False))):
        r.feedback_released = True
        n += 1
    audit(db, request, user, 'form_release', f'form:{t.id}', week=week, released=n)
    db.commit()
    return go(f'/teacher/forms/{t.id}?week={week}', request, f'{n} feedback notes released.')
