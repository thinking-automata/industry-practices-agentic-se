"""2.20.0: AI drafts for teachers: course setup from a syllabus, a rubric for one assignment, a summary of a discussion thread,
and English <-> Bangla drafts of announcements and posts. Drafts only: the teacher reviews and edits; nothing is applied, posted or
saved without them, and no AI ever marks anything. Each request goes through the gateway: the teacher's own free AI, the course
AI switch, the usage log. Student-written posts are restricted data: they are sent only when the course allows outside processing."""
from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from .. import policy
from ..ctx import course_id as cid
from ..db import get_db
from ..models import Announcement, Course, Post, Task, Thread
from ..security import audit, csrf_protect, flash, require_staff
from ..web import render

router = APIRouter(dependencies=[Depends(csrf_protect)])


def ai_allowed():
    """The site's and the course's AI switch (the teacher's own free AI needs no server model, unlike policy.ai_on)."""
    a, ca = policy.get('ai') or {}, policy.get('course_ai') or {}
    return bool(a.get('enabled', True)) and ca.get('enabled') is not False and policy.ai_audience(ca) != 'off'


def _run(db, user, feature, ctx, language=None, restricted=False):
    from ..assist import gateway as G
    if not ai_allowed():
        return {'ok': False, 'text': 'AI is switched off for this course (Course setup › AI).'}
    return G.run(db, user, feature, cid(), 'FACULTY', ctx, request='', use_cache=False, language=language, restricted=restricted)


def _fail(request, url, r):
    flash(request, r.get('text') or 'The AI could not write a draft this time.', 'error')
    return RedirectResponse(url, status_code=303)


# ---------------------------------------------------------------- (a) course setup from a syllabus
@router.get('/teacher/course/ai-setup')
def setup_page(request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    from ..assist import gateway as G
    return render(request, 'teacher/ai_setup.html', user=user, ready=G.ready(db, user, 'setup')[0] and G.course_policy(db, cid(), 'setup'),
                  ai_site=ai_allowed())


@router.post('/teacher/course/ai-setup')
async def setup_draft(request: Request, file: UploadFile = File(...), user=Depends(require_staff), db: Session = Depends(get_db)):
    from .. import aisetup
    c = db.get(Course, cid())
    data = await file.read(aisetup.MAX_BYTES + 1)
    try:
        text = aisetup.extract_text(file.filename, data)
    except aisetup.Unreadable as e:
        flash(request, str(e), 'error')
        return RedirectResponse('/teacher/course/ai-setup', status_code=303)
    if not ai_allowed():
        flash(request, 'AI is switched off for this course (Course setup › AI).', 'error')
        return RedirectResponse('/teacher/course/ai-setup', status_code=303)
    from .. import jobs
    from ..models import AIJob
    job = AIJob(kind='course_setup', course_id=c.id, target=f'course:{c.id}', requested_by=user.id,
                params={'text': text, 'file': (file.filename or '')[:100]})
    db.add(job)
    db.commit()
    audit(db, request, user, 'ai_course_setup_draft', f'course:{c.id}', file=(file.filename or '')[:100], job=job.id)
    db.commit()
    jobs.enqueue('app.tasks.run_ai', job.id, timeout=330)      # a long draft: in the worker, with a long budget
    return RedirectResponse(f'/teacher/course/ai-setup/{job.id}', status_code=303)


@router.get('/teacher/course/ai-setup/{jid}')
def setup_job(jid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    from ..models import AIJob
    job = db.get(AIJob, jid)
    if job is None or job.course_id != cid() or job.kind != 'course_setup':
        raise HTTPException(404)
    if job.status == 'done' and (db.get(Course, cid()).settings or {}).get('import_pending'):
        flash(request, 'The AI wrote a draft of the course setup. Check every change below; nothing is applied until you press Apply.')
        return RedirectResponse('/teacher/course/import', status_code=303)
    return render(request, 'teacher/ai_setup_job.html', user=user, job=job)


# ---------------------------------------------------------------- (b) a rubric draft for one assignment
@router.post('/teacher/task/{tid}/rubric/ai')
def rubric_draft(tid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    from .. import copo, rubrics as RB
    from ..scope import scoped
    t = scoped(db, Task, tid)
    if not t:
        raise HTTPException(404)
    cos = [x['code'] + ' ' + x['text'] for x in copo.get(db, db.get(Course, cid()))['cos']]
    r = _run(db, user, 'rubric_draft', {'title': t.title, 'instructions': (t.description or '')[:4000], 'marks': t.max_points, 'course_outcomes': cos})
    db.commit()
    if not r.get('ok'):
        return _fail(request, f'/teacher/task/{tid}/rubric', r)
    rub = {'criteria': [dict(c, id=f'c{i}') for i, c in enumerate(r['data']['criteria'], 1)]}
    audit(db, request, user, 'ai_rubric_draft', f'task:{t.id}', model=r.get('model'), criteria=len(rub['criteria']))
    db.commit()
    crit = rub['criteria']
    rows = crit + [{'id': '', 'name': '', 'cos': [], 'levels': []}] * max(1, min(3, RB.MAX_CRITERIA - len(crit)))
    return render(request, 'teacher/rubric.html', user=user, t=t, rows=rows[:RB.MAX_CRITERIA], starters=RB.STARTERS, nxt=None,
                  origin=f'Draft written by AI ({r.get("model") or "free model"}): check and change it, then save. Nothing is saved until you do.',
                  marked=RB.marked_count(db, t), raw_max=RB.max_raw(rub), slots=RB.LEVEL_SLOTS, can_edit=True)


# ---------------------------------------------------------------- (c) a thread summary; translations
@router.post('/discussions/{tid}/ai-summary')
def thread_summary(tid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    t = db.get(Thread, tid)
    if t is None or t.course_id != cid():
        raise HTTPException(404)
    posts = [{'by': 'the teacher' if p.author is not None and p.author.is_grader else 'a student', 'text': (p.body or '')[:1500]}
             for p in t.posts if not p.hidden][:40]
    r = _run(db, user, 'thread_sum', {'title': t.title, 'posts': posts}, restricted=True)
    db.commit()
    if not r.get('ok'):
        return _fail(request, f'/discussions/{tid}', r)
    text = r['data']['headline'] + '\n' + '\n'.join('- ' + x for x in r['data']['points'])
    audit(db, request, user, 'ai_thread_summary', f'thread:{t.id}', model=r.get('model'))
    db.commit()
    return render(request, 'teacher/ai_draft.html', user=user, heading=f'Summary of "{t.title}"', body=text, model=r.get('model'), back=f'/discussions/{tid}')


def _target(text):
    import re
    return 'en' if re.search('[ঀ-৿]', text or '') else 'bn'


@router.post('/teacher/announcements/{aid}/translate')
def translate_announcement(aid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    a = db.get(Announcement, aid)
    if a is None or a.course_id != cid():
        raise HTTPException(404)
    lang = _target(a.title + ' ' + a.body)
    r = _run(db, user, 'translate', {'title': a.title, 'body': a.body, 'target': 'Bangla' if lang == 'bn' else 'English'}, language=lang)
    db.commit()
    if not r.get('ok'):
        return _fail(request, '/teacher/announcements', r)
    audit(db, request, user, 'ai_translate', f'announcement:{a.id}', to_lang=lang, model=r.get('model'))
    db.commit()
    return render(request, 'teacher/ai_draft.html', user=user, heading=f'{"Bangla" if lang == "bn" else "English"} draft of "{a.title}"',
                  title=r['data'].get('title') or a.title, body=r['data']['body'], model=r.get('model'), back='/teacher/announcements', post_as=True)


@router.post('/discussions/{tid}/posts/{pid}/translate')
def translate_post(tid: int, pid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    p = db.get(Post, pid)
    if p is None or p.thread_id != tid or p.thread.course_id != cid():
        raise HTTPException(404)
    lang = _target(p.body)
    r = _run(db, user, 'translate', {'title': '', 'body': p.body[:6000], 'target': 'Bangla' if lang == 'bn' else 'English'}, language=lang,
             restricted=not (p.author is not None and p.author.is_grader))
    db.commit()
    if not r.get('ok'):
        return _fail(request, f'/discussions/{tid}#p{pid}', r)
    audit(db, request, user, 'ai_translate', f'post:{p.id}', to_lang=lang, model=r.get('model'))
    db.commit()
    return render(request, 'teacher/ai_draft.html', user=user, heading=f'{"Bangla" if lang == "bn" else "English"} draft of a post',
                  body=r['data']['body'], model=r.get('model'), back=f'/discussions/{tid}#p{pid}')
