"""2.5 (Master Prompt 05): the LMS assistant pages. Layer 1 (built-in) always answers; Layer 2 (the user's own AI provider)
only when the user clicks, and only through assist.gateway."""
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from .. import ctx, policy
from ..assist import answers as A, engine as E, gateway as G, knowledge as K, planner as P, providers as PR, vault
from ..db import get_db
from ..models import AICache, AIConnection, AIEndpoint, AIMessage, AIUsage, StudyPlan, Submission, Task, now
from ..security import audit, csrf_protect, flash, require_admin, require_staff, require_user
from ..web import render

def ai_gate(request: Request, user=Depends(require_user)):
    """2.12.7 (Q-9): the course's one AI switch. Off: no AI page for anyone in the course; Teachers only: none for students."""
    if not policy.ai_for(user):
        raise HTTPException(403, 'AI help is turned off for you in this course.')


router = APIRouter(dependencies=[Depends(csrf_protect), Depends(ai_gate)])
LANGS = [('en', 'English'), ('bn', 'বাংলা (Bengali)')]
COST_TEXT = {'verified_zero': 'Verified $0 (free in the price list and $0 reported for the request)',
             'priced_zero': 'Free in the provider\'s price list; no charge reported',
             'approved_free': 'Endpoint approved as free by the university',
             'cached': 'Reused (no request)', 'blocked': 'Blocked: not verifiably free', 'unknown': 'Price could not be checked',
             'quota': 'Free allowance used up', 'charged': 'A charge was reported; AI switched off', 'none': 'No answer'}


def go(url, request, msg=None, kind='ok'):
    if msg:
        flash(request, msg, kind)
    return RedirectResponse(url, status_code=303)


def _role(request, user, db, cid=None):
    """STUDENT | FACULTY | TEACHING_ASSISTANT | ADMINISTRATOR for the current course (or the course given)."""
    cid = cid or request.state.course_id
    if cid:
        with ctx.using(cid):
            if user.is_staff and not user.has('admin'):
                return 'FACULTY'
            if user.has('ta') and not user.is_staff:
                return 'TEACHING_ASSISTANT'
            if user.is_student and not user.is_staff:
                return 'STUDENT'
            if user.is_staff:
                return 'FACULTY'
    return 'ADMINISTRATOR' if user.has('admin') else 'STUDENT'


def _summary(db, request, user, scope=''):
    role = 'ADMINISTRATOR' if scope == 'admin' and user.has('admin') else _role(request, user, db)
    if role == 'STUDENT':
        s = E.student_summary(db, user)
        return role, s, [x['id'] for x in s['facts']['tasks']]
    if role in ('FACULTY', 'TEACHING_ASSISTANT') and request.state.course_id:
        s = E.staff_summary(db, user, request.state.course_id)
        return role, s, [x['id'] for x in s['facts']['items']]
    s = E.admin_summary(db)
    return role, s, [x['id'] for x in s['facts']['items']]


def _people_names(db, user):
    """Every name a fact could carry: the people in the user's courses (QA05 D2: e.g. peer-feedback titles)."""
    from ..models import CourseMember, User
    cids = [m.course_id for m in db.scalars(select(CourseMember).where(CourseMember.user_id == user.id))]
    names = set()
    for u in db.scalars(select(User).join(CourseMember, CourseMember.user_id == User.id).where(CourseMember.course_id.in_(cids))):
        if u.full_name and len(u.full_name) >= 4:
            names.add(u.full_name)
    return sorted(names, key=len, reverse=True)


def scrub(text, names):
    t = str(text)
    for n in names:
        t = t.replace(n, 'a classmate')
    return t


def _context_for_ai(role, s, db=None, user=None, feature='summary'):
    """Data minimisation: the facts only (titles, course codes, dates, priorities, estimates, counts). No names, student IDs,
    e-mails, marks or submissions; links stay in the LMS. Tasks of a course that does not allow this AI feature, and
    assessments whose AI policy is 'prohibited', are left out (QA05 D3, D4)."""
    f = dict(s['facts'])
    if 'tasks' in f:
        keep = []
        for x, full in zip(f['tasks'], s.get('tasks', [])):
            if db is not None and not G.course_policy(db, full.get('cid'), feature):
                continue
            if full.get('ai_policy') == 'prohibited':
                continue
            keep.append({k: v for k, v in x.items() if k not in ('ref', 'url')})
        f['tasks'] = keep
        f['pendingTasks'] = len(keep)
    if 'items' in f:
        f['items'] = [{k: v for k, v in x.items() if k != 'url'} for x in f['items']]
    if db is not None and user is not None:
        import json as _j
        f = _j.loads(scrub(_j.dumps(f, ensure_ascii=False, default=str), _people_names(db, user)))
    return f


# ---------------- summary ----------------

@router.get('/assistant/summary')
def summary_page(request: Request, scope: str = '', user=Depends(require_user), db: Session = Depends(get_db)):
    role, s, _ = _summary(db, request, user, scope)
    ok, _c = G.ready(db, user, 'summary')
    return render(request, 'assist/summary.html', user=user, role=role, s=s, E=E, ai=None, ai_ready=ok, conn=G.connection(db, user), scope=scope)


@router.post('/assistant/summary')
def summary_ai(request: Request, scope: str = Form(''), user=Depends(require_user), db: Session = Depends(get_db)):
    role, s, ids = _summary(db, request, user, scope)
    ctx_ = _context_for_ai(role, s, db, user, 'summary')
    ids = [x['id'] for x in ctx_.get('tasks', ctx_.get('items', []))]
    if role == 'STUDENT' and s['facts']['tasks'] and not ctx_['tasks']:
        r = {'ok': False, 'reason': 'course_policy', 'text': G.FAIL_TEXT['course_policy']}     # nothing here may go to an AI
    else:
        r = G.run(db, user, 'summary', None if role == 'STUDENT' else request.state.course_id, role, ctx_, ids)
    audit(db, request, user, 'ai_request', 'feature:summary', ok=r['ok'], reason=r.get('reason'), cost=r.get('cost_status'))
    db.commit()
    return render(request, 'assist/summary.html', user=user, role=role, s=s, E=E, ai=r, ai_ready=True, conn=G.connection(db, user),
                  cost_text=COST_TEXT, scope=scope)


# ---------------- chat ----------------

@router.get('/assistant')
def chat_page(request: Request, user=Depends(require_user), db: Session = Depends(get_db)):
    msgs = list(db.scalars(select(AIMessage).where(AIMessage.user_id == user.id).order_by(AIMessage.id.desc()).limit(30)))[::-1]
    c = G.connection(db, user)
    return render(request, 'assist/chat.html', user=user, msgs=msgs, conn=c, ai_ready=G.ready(db, user, 'chat')[0],
                  quiz_active=G.quiz_active(db, user), role=_role(request, user, db))


@router.post('/assistant/ask')
def ask(request: Request, q: str = Form(''), use_ai: str = Form(''), user=Depends(require_user), db: Session = Depends(get_db)):
    """2.9: one ask box. The guide decides between the LMS's own records and the user's own AI, behind the answer cache."""
    if not _rate_ok(db, user):                   # 2.12.14 (S8): the same per-minute limit as the floating guide
        return go('/assistant#last', request, 'Too many questions in a minute. Wait a moment and ask again.', 'error')
    _ask(db, request, user, q, request.headers.get('referer', '/assistant'))
    return go('/assistant#last', request)


def _ask(db, request, user, q, path, lang=None):
    from ..assist import guide
    q = ' '.join((q or '').split())[:1000]
    cid = request.state.course_id
    role = _role(request, user, db)
    # 2.15.2: a question in Bangla script is answered in Bangla; otherwise the assistant's chosen language, else the page language
    pref = request.cookies.get('guide_lang') or getattr(user, 'ui_lang', 'en') or 'en'
    lang = lang or ('en' if q and not __import__('re').search('[\u0980-\u09FF]', q) and pref == 'en' else 'bn')
    r = guide.answer(db, user, q, role, cid, path, user.has('admin'), lang)
    if q:
        db.add(AIMessage(user_id=user.id, course_id=cid, role='user', text=q))
        m = AIMessage(user_id=user.id, course_id=cid, role='assistant', text=r['text'][:4000], source=r['source'] if r['source'] != 'blocked' else 'builtin',
                      links=r['links'])
        db.add(m)
        if r['source'] == 'ai':
            audit(db, request, user, 'ai_request', 'feature:chat', ok=True, cached=bool(r.get('cached')))
        db.commit()
        r = dict(r, mid=m.id)                       # 2.11.2: the answer's id, for 👍/👎
    return r


# ---------------- 2.9 the floating guide ----------------
def _rate_ok(db, user, per_minute=20):
    from datetime import timedelta
    n = db.scalar(select(func.count()).select_from(AIMessage).where(AIMessage.user_id == user.id, AIMessage.role == 'user',
                                                                     AIMessage.created_at > now() - timedelta(minutes=1))) or 0
    return n < per_minute


@router.get('/assistant/widget')
def widget(request: Request, path: str = '/', user=Depends(require_user), db: Session = Depends(get_db)):
    from ..assist import guide
    role = _role(request, user, db)
    p = guide.panel(db, user, role, request.state.course_id, path[:200], user.has('admin'))
    msgs = list(db.scalars(select(AIMessage).where(AIMessage.user_id == user.id).order_by(AIMessage.id.desc()).limit(12)))[::-1]
    from ..models import AnswerVote
    votes = dict(db.execute(select(AnswerVote.message_id, AnswerVote.vote).where(AnswerVote.user_id == user.id,
                                                                                 AnswerVote.message_id.in_([m.id for m in msgs]))).all()) if msgs else {}
    p['history'] = [{'role': m.role, 'text': m.text, 'links': m.links or [], 'source': m.source,
                     **({'id': m.id, 'vote': votes.get(m.id, 0)} if m.role == 'assistant' else {})} for m in msgs]
    p['suggestions'] = guide.suggestions(role)
    p['ai_connected'] = bool(G.ready(db, user, 'chat')[0])
    return JSONResponse(guide.to_json(p), headers={'Cache-Control': 'no-store'})


@router.post('/assistant/widget/ask')
async def widget_ask(request: Request, user=Depends(require_user), db: Session = Depends(get_db)):
    from ..assist import guide
    form = await request.form()
    if not _rate_ok(db, user):
        return JSONResponse({'text': 'একটু থামুন: এক মিনিটে 20টির বেশি প্রশ্ন নয়।', 'source': 'builtin', 'links': []}, status_code=429)
    lang = 'en' if form.get('lang') == 'en' else 'bn'
    r = _ask(db, request, user, str(form.get('q') or ''), str(form.get('path') or '/')[:200], lang)
    return JSONResponse(guide.to_json(r), headers={'Cache-Control': 'no-store'})


@router.post('/assistant/widget/prefs')
async def widget_prefs(request: Request, user=Depends(require_user), db: Session = Depends(get_db)):
    from .. import prefs as P
    from ..models import User
    form = await request.form()
    u = db.get(User, user.id)
    modes = P.save(u, lambda k: form.get(k))
    audit(db, request, user, 'email_prefs', f'user:{u.id}', via='guide', **modes)
    db.commit()
    return JSONResponse({'ok': True, 'text': 'আপনার Email notification সেটিংস সংরক্ষণ হয়েছে।'})


@router.post('/assistant/widget/verify')
def widget_verify(request: Request, user=Depends(require_user), db: Session = Depends(get_db)):
    """Send the user's own verification link again (at most once in 10 minutes)."""
    from datetime import timedelta
    from .. import config, jobs, mailer
    from ..models import EmailToken
    from ..security import new_token
    if not user.email or user.email_verified or not config.email_configured():
        return JSONResponse({'ok': False, 'text': 'এই Account-এর Email ইতিমধ্যে নিশ্চিত, অথবা Email পাঠানো যাচ্ছে না।'})
    recent = db.scalar(select(func.count()).select_from(EmailToken).where(EmailToken.user_id == user.id, EmailToken.purpose == 'verify',
                                                                          EmailToken.created_at > now() - timedelta(minutes=10))) or 0
    if recent:
        return JSONResponse({'ok': False, 'text': 'একটি Link কিছুক্ষণ আগে পাঠানো হয়েছে। Inbox (ও Spam) দেখুন।'})
    raw = new_token(db, user, 'verify', config.VERIFY_HOURS * 60)
    audit(db, request, user, 'verification_resend', f'user:{user.id}', via='guide')
    db.commit()
    jobs.enqueue('app.tasks.send_email', user.email, 'Confirm your email for ' + mailer.site_name(), 'verify',
                 {'name': user.full_name, 'link': f'{config.SITE_URL}/verify?token={raw}', 'hours': config.VERIFY_HOURS, 'pending': False})
    return JSONResponse({'ok': True, 'text': f'{user.email}-এ Verification link পাঠানো হয়েছে।'})


@router.post('/assistant/clear')
def clear(request: Request, user=Depends(require_user), db: Session = Depends(get_db)):
    db.execute(delete(AIMessage).where(AIMessage.user_id == user.id))
    db.commit()
    return go('/assistant', request, 'Conversation deleted.')


# ---------------- study planner ----------------

@router.get('/assistant/plan')
def plan_page(request: Request, user=Depends(require_user), db: Session = Depends(get_db)):
    sp = db.scalar(select(StudyPlan).where(StudyPlan.user_id == user.id))
    tasks = E.student_tasks(db, user)
    avail = (sp.availability if sp else None) or {k: (120 if k in ('sun', 'mon', 'tue', 'wed', 'thu') else 60) for k, _ in P.DAYS}
    session = sp.session_minutes if sp else 45
    slots, unplanned = P.build(tasks, avail, session)
    return render(request, 'assist/plan.html', user=user, days=P.DAYS, avail=avail, session=session, slots=slots, unplanned=unplanned,
                  done=set((sp.done or []) if sp else []), saved=bool(sp and sp.plan), E=E, ai=None, ai_ready=G.ready(db, user, 'planner')[0])


@router.post('/assistant/plan')
async def plan_save(request: Request, user=Depends(require_user), db: Session = Depends(get_db)):
    form = await request.form()
    sp = db.scalar(select(StudyPlan).where(StudyPlan.user_id == user.id)) or StudyPlan(user_id=user.id, done=[])
    avail = {}
    for k, _ in P.DAYS:
        try:
            avail[k] = max(0, min(720, int(float(form.get(k) or 0) * 60)))
        except ValueError:
            avail[k] = 0
    try:
        sp.session_minutes = max(15, min(120, int(form.get('session') or 45)))
    except ValueError:
        sp.session_minutes = 45
    sp.availability = avail
    sp.plan, _ = P.build(E.student_tasks(db, user), avail, sp.session_minutes)
    sp.updated_at = now()
    db.add(sp)
    db.commit()
    return go('/assistant/plan', request, 'Your study plan was updated. Official deadlines are unchanged.')


@router.post('/assistant/plan/ai')
def plan_ai(request: Request, user=Depends(require_user), db: Session = Depends(get_db)):
    """2.6.1: the user's own AI words the plan the LMS made (times, tasks and deadlines stay the LMS's)."""
    sp = db.scalar(select(StudyPlan).where(StudyPlan.user_id == user.id))
    tasks_ = E.student_tasks(db, user)
    avail = (sp.availability if sp else None) or {k: (120 if k in ('sun', 'mon', 'tue', 'wed', 'thu') else 60) for k, _ in P.DAYS}
    session = sp.session_minutes if sp else 45
    slots, unplanned = P.build(tasks_, avail, session)
    allowed = {x['id'] for x in tasks_ if G.course_policy(db, x.get('cid'), 'planner') and x.get('ai_policy') != 'prohibited'}
    slots_ai = [x for x in slots if x['task'] in allowed]
    tasks_ = [x for x in tasks_ if x['id'] in allowed]
    unplanned_ai = [x for x in unplanned if x['id'] in allowed]
    facts = {'sessions': [{'day': x['day'], 'start': x['start'], 'end': x['end'], 'task': x['title']} for x in slots_ai[:14]],
             'unplanned': [x['title'] for x in unplanned_ai[:6]],
             'deadlines': [{'task': x['title'], 'due': E._fmt(x['due'])} for x in tasks_[:8] if x['due']]}
    facts = _j_scrub(facts, db, user)
    r = G.run(db, user, 'planner', None, 'STUDENT', facts) if slots_ai else {'ok': False, 'text': 'Nothing in this plan may go to an AI (course rules), or nothing to plan yet.'}
    audit(db, request, user, 'ai_request', 'feature:planner', ok=r['ok'], reason=r.get('reason'), cost=r.get('cost_status'))
    db.commit()
    return render(request, 'assist/plan.html', user=user, days=P.DAYS, avail=avail, session=session, slots=slots, unplanned=unplanned,
                  done=set((sp.done or []) if sp else []), saved=bool(sp and sp.plan), E=E, ai=r, cost_text=COST_TEXT,
                  ai_ready=G.ready(db, user, 'planner')[0])


def _j_scrub(obj, db, user):
    import json as _j
    return _j.loads(scrub(_j.dumps(obj, ensure_ascii=False), _people_names(db, user)))


@router.post('/assistant/plan/done')
def plan_done(request: Request, slot: str = Form(''), user=Depends(require_user), db: Session = Depends(get_db)):
    sp = db.scalar(select(StudyPlan).where(StudyPlan.user_id == user.id))
    if sp:
        d = set(sp.done or [])
        d.symmetric_difference_update({slot[:200]})
        sp.done = sorted(d)
        db.commit()
    return go('/assistant/plan', request)


# ---------------- analytics explanation (staff) ----------------

@router.post('/assistant/explain')
async def explain(request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    from .manage import analysis_data
    from urllib.parse import parse_qsl
    form = await request.form()
    params = dict(parse_qsl(form.get('query') or ''))
    data = analysis_data(db, params)
    if data.get('scope') == 'student':
        if not data.get('student'):
            raise HTTPException(404)
        h, pr = data['head'], data['prof']
        facts = {'scope': 'individual student', 'category': dict(data['cats']).get(data['cat']), 'overallPercent': h['overall'],
                 'submittedOfDue': f'{h["due_submitted"]}/{h["due"]}', 'outstanding': len(h['outstanding']), 'inTeam': bool(h['team']),
                 'kpis': [{'label': k, 'value': v} for k, v in pr['kpis']]}
        back = '/teacher/analysis?' + data['query']
    else:
        v = data['view']
        facts = {'scope': data.get('scope'), 'view': v.get('title'), 'population': v.get('scope'),
                 'kpis': [{'label': k['label'], 'value': k['value'], 'note': k.get('note', '')} for k in (v.get('kpis') or [])]}
        back = '/teacher/analysis?' + data['query']
    built = [f'{k["label"]}: {k["value"]}' + (f' ({k["note"]})' if k.get('note') else '') for k in facts['kpis']]
    if facts.get('overallPercent') is not None:
        built.insert(0, f'Overall so far: {facts["overallPercent"]}% of marked work; submitted {facts["submittedOfDue"]} of the assignments already due; {facts["outstanding"]} outstanding.')
    r = None
    if form.get('use_ai') and G.ready(db, user, 'explain')[0]:
        # one student's marks are restricted data (QA05 D6): only if the course allows restricted data to an outside provider
        r = G.run(db, user, 'explain', request.state.course_id, _role(request, user, db), facts, restricted=data.get('scope') == 'student')
        audit(db, request, user, 'ai_request', 'feature:explain', ok=r['ok'], reason=r.get('reason'), cost=r.get('cost_status'))
        db.commit()
    return render(request, 'assist/explain.html', user=user, facts=facts, built=built, ai=r, back=back, cost_text=COST_TEXT,
                  ai_ready=G.ready(db, user, 'explain')[0], query=form.get('query') or '')


# ---------------- grading suggestions (staff) ----------------

def _grader_sub(db, request, user, sid):
    from ..scope import scoped
    sub = scoped(db, Submission, sid)                 # a grader in the submission's course (faculty or TA)
    if not sub:
        raise HTTPException(404)
    role = _role(request, user, db, sub.task.course_id)
    if role not in ('FACULTY', 'TEACHING_ASSISTANT'):
        raise HTTPException(403)
    return sub, role


@router.post('/teacher/submission/{sid}/ai-rubric')
def rubric(sid: int, request: Request, user=Depends(require_user), db: Session = Depends(get_db)):
    """Queued like the other AI tools (the institution's model runs on the CPU and may take a minute)."""
    from .. import jobs
    from ..models import AIJob
    sub, role = _grader_sub(db, request, user, sid)
    from ..assist import grading as _GR
    on, why = _GR.available(db, user, sub.task.course_id)
    if not on:                                                # 2.12.12: off until a calibrated model is available
        raise HTTPException(403, why)
    with ctx.using(sub.task.course_id):
        outside = G.course_policy(db, sub.task.course_id, 'rubric') and G.ready(db, user, 'rubric')[0]
        from datetime import timedelta as _td
        last = db.scalar(select(AIJob).where(AIJob.kind == 'rubric_suggest', AIJob.target == f'submission:{sub.id}',
                                             AIJob.status.in_(('queued', 'running')), AIJob.created_at >= now() - _td(minutes=10)).limit(1))
        if last is not None:                                  # QA05 D13: one request at a time per submission
            return go(f'/teacher/submission/{sub.id}/ai-rubric', request)
        if not outside and not policy.ai_on('assess'):
            return go(f'/teacher/submission/{sub.id}', request, 'Grading suggestions need the institution\'s model (Admin › AI), or a course that '
                      'allows outside-provider grading and your own connected AI.', 'error')
        job = AIJob(kind='rubric_suggest', course_id=sub.task.course_id, target=f'submission:{sub.id}', requested_by=user.id,
                    params={'submission_id': sub.id, 'role': role})
        db.add(job)
        audit(db, request, user, 'ai_rubric_request', f'submission:{sub.id}', where='outside provider' if outside else 'institution model')
        db.commit()
        jobs.enqueue('app.tasks.run_ai', job.id)
    db.commit()
    return go(f'/teacher/submission/{sub.id}/ai-rubric', request)


@router.get('/teacher/submission/{sid}/ai-rubric')
def rubric_result(sid: int, request: Request, user=Depends(require_user), db: Session = Depends(get_db)):
    from .. import tasks
    sub, role = _grader_sub(db, request, user, sid)
    with ctx.using(sub.task.course_id):
        job = tasks.latest_job(db, 'rubric_suggest', f'submission:{sub.id}')
    if job is None:
        return go(f'/teacher/submission/{sub.id}', request)
    if job.status == 'done':
        r = dict(job.result or {})
    elif job.status == 'failed':
        r = {'ok': False, 'text': job.error or 'No suggestion could be made.'}
    else:
        r = {'ok': False, 'pending': True, 'text': 'Working on it: the suggestion appears here in a minute. Reload this page.'}
    return render(request, 'assist/rubric.html', user=user, sub=sub, r=r, job=job)


# ---------------- AI settings ----------------

@router.get('/assistant/settings')
def settings_page(request: Request, user=Depends(require_user), db: Session = Depends(get_db)):
    c = G.connection(db, user)
    eps = list(db.scalars(select(AIEndpoint).where(AIEndpoint.active.is_(True)).order_by(AIEndpoint.name)))
    today = now().replace(hour=0, minute=0, second=0, microsecond=0)
    n_today = db.scalar(select(func.count()).select_from(AIUsage).where(AIUsage.user_id == user.id, AIUsage.at >= today)) or 0
    return render(request, 'assist/settings.html', user=user, c=c, providers=PR.CHOICES, consent_ok=G.consent_current(c), endpoints=eps, langs=LANGS,
                  features=G.FEATURES, vault_ok=vault.available(), n_today=n_today, models=((c.price or {}).get('models') if c else None) or [])


def _audit_conn(db, request, user, action, c, **kw):
    audit(db, request, user, action, f'ai_connection:{user.id}', provider=c.provider if c else None, model=c.model if c else None, **kw)


@router.post('/assistant/settings/connect')
def connect(request: Request, provider: str = Form(''), endpoint_id: str = Form(''), key: str = Form(''), consent: str = Form(''),
            user=Depends(require_user), db: Session = Depends(get_db)):
    if provider not in dict(PR.CHOICES):
        return go('/assistant/settings', request, 'Choose a supported provider.', 'error')
    if not consent:
        return go('/assistant/settings', request, 'Please read the data-sharing notice and tick the box to connect.', 'error')
    c = G.connection(db, user) or AIConnection(user_id=user.id, provider=provider)
    c.provider = provider
    c.endpoint_id = int(endpoint_id) if provider == 'custom' and endpoint_id.isdigit() else None
    if provider == 'custom' and not (c.endpoint_id and db.get(AIEndpoint, c.endpoint_id) and db.get(AIEndpoint, c.endpoint_id).active):
        return go('/assistant/settings', request, 'Choose an endpoint the university approved.', 'error')
    try:
        blob = vault.seal(key, user.id)
    except vault.VaultUnavailable as e:
        return go('/assistant/settings', request, str(e), 'error')
    except ValueError as e:
        return go('/assistant/settings', request, str(e), 'error')
    secret = key.strip()
    try:
        ad = PR.adapter(c, db)
        info = ad.check(secret)
        models = [m for m in ad.models(secret) if m['zero']]
    except PR.ProviderError as e:
        msg = {'auth': 'The provider did not accept this key.', 'quota': 'The provider says the free allowance is used up right now.',
               'blocked': str(e)}.get(e.kind, 'The provider could not be reached. Try again later.')
        return go('/assistant/settings', request, vault.redact(msg, secret), 'error')
    c.key_enc, c.key_hint = blob, vault.hint(secret)
    c.consent_at = now()
    c.status = 'connected' if models else 'unverified'
    c.price = {'models': [{'id': m['id'], 'name': m['name'], 'structured': m['structured'], 'json': m.get('json'), 'context': m['context']}
                          for m in models[:200]],
               'quota': info.get('quota')}
    c.price_checked_at = now()
    if c.model and c.model != 'auto' and c.model not in {m['id'] for m in models}:
        c.model = None
    if not c.model and models:
        c.model = 'auto'                   # 2.5.6: Automatic: the LMS picks a free model for each request
    c.features = dict(c.features or {k: True for k, _ in G.FEATURES}, _consent=G.CONSENT_VERSION)
    c.updated_at = now()
    db.add(c)
    _audit_conn(db, request, user, 'ai_connect', c, free_models=len(models))
    db.commit()
    return go('/assistant/settings', request, f'Key saved (encrypted). {len(models)} free model{"s" if len(models) != 1 else ""} found. '
              + ('Choose one and save to turn your AI on.' if models else 'No model could be verified as free, so AI stays off.'))


@router.post('/assistant/settings/save')
async def save(request: Request, user=Depends(require_user), db: Session = Depends(get_db)):
    form = await request.form()
    c = G.connection(db, user)
    if not c or not c.key_enc:
        return go('/assistant/settings', request, 'Connect a provider first.', 'error')
    model = (form.get('pin') or '').strip() if form.get('mode') == 'pin' else 'auto'
    allowed = {m['id'] for m in (c.price or {}).get('models') or []} | {'auto'}
    if model not in allowed:
        return go('/assistant/settings', request, 'Choose one of the verified free models.', 'error')
    c.model = model
    c.language = form.get('language') if form.get('language') in dict(LANGS) else 'en'
    c.features = dict({k: bool(form.get(f'f_{k}')) for k, _ in G.FEATURES}, _consent=(c.features or {}).get('_consent'),
                      _fallback=bool(form.get('fallback')) if form.get('mode') == 'pin' else True)
    c.enabled = bool(form.get('enabled'))
    c.strict = True                                   # strict zero-cost mode cannot be switched off in 2.5
    c.updated_at = now()
    db.execute(delete(AICache).where(AICache.user_id == user.id))
    _audit_conn(db, request, user, 'ai_settings', c, enabled=c.enabled, language=c.language)
    db.commit()
    return go('/assistant/settings', request, 'AI settings saved.' + (' Your AI is on.' if c.enabled else ' Your AI is off.'))


@router.post('/assistant/settings/consent')
def consent(request: Request, consent: str = Form(''), user=Depends(require_user), db: Session = Depends(get_db)):
    """Confirm the current data-sharing notice (needed again when it changes)."""
    c = G.connection(db, user)
    if not c or not consent:
        return go('/assistant/settings', request, 'Tick the box to confirm the notice.', 'error')
    c.features = dict(c.features or {}, _consent=G.CONSENT_VERSION)
    c.consent_at = now()
    _audit_conn(db, request, user, 'ai_consent', c, version=G.CONSENT_VERSION)
    db.commit()
    return go('/assistant/settings', request, 'Thank you: the updated notice is confirmed.')


@router.post('/assistant/settings/test')
def test(request: Request, user=Depends(require_user), db: Session = Depends(get_db)):
    """Connection test: authentication, the model is still listed at $0. No text is generated (no allowance used)."""
    c = G.connection(db, user)
    if not c or not c.key_enc:
        return go('/assistant/settings', request, 'Connect a provider first.', 'error')
    try:
        secret = vault.open_(c.key_enc, user.id)
        ad = PR.adapter(c, db)
        info = ad.check(secret)
        # 2.15.3: the free models the test verified are also the Model field's choices, so the two never disagree
        zero = [m for m in ad.models(secret) if m['zero']]
        if c.model == 'auto':
            n = len(zero)
            free, status, evidence = (n > 0), 'auto', f'Automatic: {n} free models available; each request checks its model again.'
        else:
            free, status, evidence = ad.zero_cost(secret, c.model) if c.model else (False, 'blocked', 'No model chosen yet.')
    except (vault.VaultUnavailable, PR.ProviderError) as e:
        try:
            secret = vault.open_(c.key_enc, user.id)
        except vault.VaultUnavailable:
            secret = ''
        msg = vault.redact(str(e), secret)                     # QA05 D1: a provider may echo the key in its error
        c.status, c.last_error = 'error', msg[:300]
        db.commit()
        return go('/assistant/settings', request, f'Test failed: {msg}', 'error')
    q = info.get('quota') or {}
    c.status = 'connected' if free else 'unverified'
    c.last_error = None if free else str(evidence)[:300]
    c.price = {**(c.price if isinstance(c.price, dict) else {}), 'quota': q,
               'models': [{'id': m['id'], 'name': m['name'], 'structured': m.get('structured'), 'json': m.get('json'), 'context': m.get('context')}
                          for m in zero[:200]]}
    c.price_checked_at = now()
    db.commit()
    rem = q.get('free_daily_remaining')
    return go('/assistant/settings', request, ('Connected. ' + ((evidence + ' ') if status == 'auto' else 'The model is listed at $0. ' if free else f'Not verifiably free: {evidence} ')
              + (f'Free requests left today (reported by the provider): {rem}.' if rem is not None else 'Remaining provider allowance unavailable.')),
              'ok' if free else 'error')


@router.post('/assistant/settings/disconnect')
def disconnect(request: Request, user=Depends(require_user), db: Session = Depends(get_db)):
    c = G.connection(db, user)
    if c:
        _audit_conn(db, request, user, 'ai_disconnect', c)
        db.delete(c)
        db.execute(delete(AICache).where(AICache.user_id == user.id))
        db.commit()
    return go('/assistant/settings', request, 'Disconnected. Your key was deleted from the LMS. The built-in assistant keeps working.')


@router.get('/assistant/usage')
def usage(request: Request, user=Depends(require_user), db: Session = Depends(get_db)):
    rows = list(db.scalars(select(AIUsage).where(AIUsage.user_id == user.id).order_by(AIUsage.id.desc()).limit(100)))
    by = {}
    for r in rows:
        by[r.feature] = by.get(r.feature, 0) + 1
    tokens = (sum(r.in_tokens or 0 for r in rows), sum(r.out_tokens or 0 for r in rows))
    verified = sum(1 for r in rows if r.cost_status == 'verified_zero')
    return render(request, 'assist/usage.html', user=user, rows=rows, by=by, tokens=tokens, verified=verified, c=G.connection(db, user),
                  cost_text=COST_TEXT, features=dict(G.FEATURES))


# ---------------- course AI policy (faculty) ----------------

SWITCHES = [('enabled', 'Personal AI help in this course'), ('summaries', 'AI wording of summaries'), ('chat', 'Assistant chat and course explanations'),
            ('planner', 'Study planning'), ('analytics_explain', 'Analytics explanations (staff)'),
            ('external_grading', 'AI grading suggestions on a teacher\'s outside provider (submissions leave the server)')]
TASK_POLICIES = [('course', 'As the course'), ('prohibited', 'AI prohibited'), ('clarify', 'AI for clarifying the brief only'),
                 ('brainstorm', 'AI for brainstorming'), ('language', 'AI for language improvement'), ('disclose', 'AI allowed with disclosure'),
                 ('open', 'AI allowed within the assessment rules')]


@router.get('/teacher/ai-policy')
def ai_policy_page(request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    p = policy.get('ai_assistant') or {}
    tasks = list(db.scalars(select(Task).where(Task.course_id == request.state.course_id, Task.active.is_(True)).order_by(Task.due_at)))
    return render(request, 'assist/policy.html', user=user, p=p, switches=SWITCHES, tasks=tasks, task_policies=TASK_POLICIES)


@router.post('/teacher/ai-policy')
async def ai_policy_save(request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    from .. import settings as S
    from ..models import Course
    if not user.is_staff:
        raise HTTPException(403)
    form = await request.form()
    c = db.get(Course, request.state.course_id)
    if c is None:
        raise HTTPException(404)
    value = {k: bool(form.get(k)) for k, _ in SWITCHES}
    S.course_put(c, 'ai_assistant', value)
    for t in db.scalars(select(Task).where(Task.course_id == c.id)):
        v = form.get(f'task_{t.id}')
        if v in dict(TASK_POLICIES):
            t.ai_policy = v
    audit(db, request, user, 'ai_policy', f'course:{c.id}', **value)
    db.commit()
    policy.clear()
    return go('/teacher/ai-policy', request, 'AI policy saved for this course.')


# ---------------- approved endpoints (administrator) ----------------

@router.get('/admin/ai-endpoints')
def endpoints_page(request: Request, user=Depends(require_admin), db: Session = Depends(get_db)):
    eps = list(db.scalars(select(AIEndpoint).order_by(AIEndpoint.id)))
    return render(request, 'assist/endpoints.html', user=user, eps=eps)


@router.post('/admin/ai-endpoints')
def endpoint_add(request: Request, name: str = Form(''), base_url: str = Form(''), zero_cost_note: str = Form(''),
                 user=Depends(require_admin), db: Session = Depends(get_db)):
    from ..assist import netguard as N
    base_url = base_url.strip().rstrip('/')
    try:
        p, host, port = N.check_url(base_url, [ (base_url.split('://', 1)[-1].split('/', 1)[0].split(':')[0]).lower() ])
        N.resolve(host, port)
    except N.Blocked as e:
        return go('/admin/ai-endpoints', request, str(e), 'error')
    if not name.strip() or len(zero_cost_note.strip()) < 10:
        return go('/admin/ai-endpoints', request, 'Give a name and say why this endpoint costs users nothing (e.g. hosted by the university).', 'error')
    ep = AIEndpoint(name=name.strip()[:80], base_url=base_url[:300], host=host, zero_cost_note=zero_cost_note.strip()[:300], approved_by=user.id)
    db.add(ep)
    db.flush()
    audit(db, request, user, 'ai_endpoint_add', f'ai_endpoint:{ep.id}', host=host)
    db.commit()
    return go('/admin/ai-endpoints', request, f'{ep.name} approved. Its address is checked again on every request.')


@router.post('/admin/ai-endpoints/{eid}/toggle')
def endpoint_toggle(eid: int, request: Request, user=Depends(require_admin), db: Session = Depends(get_db)):
    ep = db.get(AIEndpoint, eid) or None
    if not ep:
        raise HTTPException(404)
    ep.active = not ep.active
    audit(db, request, user, 'ai_endpoint_toggle', f'ai_endpoint:{ep.id}', active=ep.active)
    db.commit()
    return go('/admin/ai-endpoints', request, f'{ep.name} ' + ('approved again.' if ep.active else 'withdrawn: nobody can use it now.'))
