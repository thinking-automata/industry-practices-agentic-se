"""2.4: the Demo Experience Centre (admins only), persona switching, the demo inbox, the presenter's guide and the demo-scoped
administrator page.

Persona switching happens on the server: a real administrator asks for a demo persona; the backend checks that the target is
an account of the demo environment (never a real account), issues an ordinary session for that persona (so the persona has
exactly its own permissions; nothing of the administrator's carries over), remembers who the presenter is in the signed
session, and writes every switch to the audit log. "Return to Demo Centre" re-checks the presenter before restoring them."""
import time

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import config
from ..db import get_db
from ..demo import guide as G, newcourse as NC, seed as S, service as D
from ..models import CourseMember, DemoEnv, DemoMail, DemoSnapshot, User
from ..security import audit, csrf_protect, current_user, flash, login_session, require_user
from ..web import render

def demo_enabled():
    if not config.DEMO_CENTRE:
        raise HTTPException(404)


router = APIRouter(dependencies=[Depends(demo_enabled), Depends(csrf_protect)])
PRESENTER_HOURS = 12


def go(url, request, msg=None, kind='ok'):
    if msg:
        flash(request, msg, kind)
    return RedirectResponse(url, status_code=303)


def presenter_of(request, db, user):
    """The real administrator running the demo: the signed-in admin, or the one remembered while a persona is active."""
    if user and user.has('admin') and not user.demo_env_id:
        return user
    pid, since, sv = request.session.get('demo_presenter'), request.session.get('demo_since', 0), request.session.get('demo_sv')
    if not pid or not user or not user.demo_env_id or time.time() - since > PRESENTER_HOURS * 3600:
        return None
    p = db.get(User, pid)
    if not p or not p.active or p.demo_env_id or not p.has('admin') or p.session_version != sv:
        return None
    return p


def require_presenter(request: Request, user=Depends(require_user), db: Session = Depends(get_db)):
    p = presenter_of(request, db, user)
    if not p:
        raise HTTPException(403, 'The Demo Experience Centre is for administrators.')
    return p


def require_admin_presenter(request: Request, user=Depends(require_user), db: Session = Depends(get_db)):
    """QA04 D4/D5: the Centre's controls (stage, clock, snapshots, validation) only from the administrator's own session,
    never from a persona's, even though the persona's session remembers the presenter."""
    if user.demo_env_id:
        raise HTTPException(403, 'Return to the Demo Centre first: these controls work from your own administrator session.')
    return require_presenter(request, user, db)


def _safe(path):
    return path if path and path.startswith('/') and not path.startswith('//') and '\\' not in path else '/'


# ---------------- the Centre ----------------

@router.get('/admin/demo')
def centre(request: Request, user=Depends(require_user), db: Session = Depends(get_db)):
    p = presenter_of(request, db, user)
    if not p:
        raise HTTPException(403, 'The Demo Experience Centre is for administrators.')
    if user.demo_env_id:                                   # a persona opened the Centre: go back to the presenter first
        return _return(request, db, user, p, '/admin/demo')
    e = D.env(db)
    st = D.stats(db, e) if e else None
    snaps = list(db.scalars(select(DemoSnapshot).where(DemoSnapshot.demo_env_id == e.id).order_by(DemoSnapshot.created_at.desc()))) if e else []
    ne = NC.env(db)                                        # 2.16.0: the new-course scenario, its own environment
    nst = NC.stats(db, ne) if ne else None
    nsnaps = list(db.scalars(select(DemoSnapshot).where(DemoSnapshot.demo_env_id == ne.id).order_by(DemoSnapshot.created_at.desc()))) if ne else []
    return render(request, 'demo/centre.html', user=user, env=e, st=st, stages=S.STAGES, personas=D.personas(db, e) if st else [],
                  scenarios=G.SCENARIOS, journeys={k: v for k, v in G.JOURNEYS.items() if k not in G.NEWCOURSE}, snaps=snaps,
                  adate=D.academic_date(db, e) if st else None,
                  inbox=db.scalar(select(DemoMail.id).where(DemoMail.demo_env_id == e.id).limit(1)) if e else None,
                  nenv=ne, nst=nst, nsnaps=nsnaps, njourneys={k: G.JOURNEYS[k] for k in G.NEWCOURSE}, npersonas=NC.personas(db, ne) if nst else [],
                  nc=NC)


@router.post('/admin/demo/build')
def build(request: Request, stage: str = Form('w06'), confirm: str = Form(''), keep: str = Form(''), p=Depends(require_admin_presenter),
          db: Session = Depends(get_db)):
    if confirm != '1':
        return go('/admin/demo', request, 'Tick the box to confirm: the demo course\'s current changes will be replaced.', 'error')
    if stage not in S.STAGE_WEEK:
        return go('/admin/demo', request, 'Unknown stage.', 'error')
    e = D.env(db)
    if keep and e and D.course(db, e):
        D.save_snapshot(db, e, f'Before switching to {stage} ({time.strftime("%Y-%m-%d %H:%M")})', p)
    counts, deleted = D.build(db, stage)
    audit(db, request, p, 'demo_build', f'demo:{stage}', deleted=deleted, rows=sum(counts.values()))
    db.commit()
    label = dict((k, lab) for k, lab, _ in S.STAGES)[stage]
    return go('/admin/demo', request, f'The demo is ready at {label}: {sum(counts.values())} records ({deleted} demo records replaced). Real courses were not touched.')


@router.post('/admin/demo/clock')
def clock(request: Request, action: str = Form(''), p=Depends(require_admin_presenter), db: Session = Depends(get_db)):
    e = D.env(db)
    if not e or not D.course(db, e):
        return go('/admin/demo', request, 'Create the demo first.', 'error')
    if action == 'refresh':
        D.refresh(db, e)
        msg = 'Demo dates moved to today: the scenario is back at its stage.'
    elif action in ('day', 'week'):
        D.advance(db, e, 1 if action == 'day' else 7)
        msg = f'The demo moved one {action} forward (demo dates only; real time is unchanged).'
    else:
        return go('/admin/demo', request, 'Unknown action.', 'error')
    audit(db, request, p, 'demo_clock', f'demo:{action}')
    db.commit()
    return go('/admin/demo', request, msg)


def _which(db, env):
    """2.16.0: the environment a Centre control acts on: the Software Engineering demo, or the new-course scenario."""
    return (NC.env(db), NC.course, '/admin/demo#newcourse') if env == 'newcourse' else (D.env(db), D.course, '/admin/demo')


@router.post('/admin/demo/snapshot')
def snapshot(request: Request, name: str = Form(''), env: str = Form(''), p=Depends(require_admin_presenter), db: Session = Depends(get_db)):
    e, course_of, back_to = _which(db, env)
    if not e or not course_of(db, e):
        return go(back_to, request, 'Create the demo first.', 'error')
    s = D.save_snapshot(db, e, name, p)
    audit(db, request, p, 'demo_snapshot', f'snapshot:{s.id}', rows=s.rows)
    db.commit()
    return go(back_to, request, f'Snapshot "{s.name}" saved ({s.rows} records, {s.size // 1024} KB).')


@router.post('/admin/demo/snapshot/{sid}/{action}')
def snapshot_action(sid: int, action: str, request: Request, confirm: str = Form(''), p=Depends(require_admin_presenter), db: Session = Depends(get_db)):
    s = db.get(DemoSnapshot, sid)
    e = db.get(DemoEnv, s.demo_env_id) if s else None
    if not e or e.code not in (D.env(db).code if D.env(db) else '', NC.CODE):
        raise HTTPException(404)
    back_to = '/admin/demo#newcourse' if e.code == NC.CODE else '/admin/demo'
    if action == 'delete':
        db.delete(s)
        audit(db, request, p, 'demo_snapshot_delete', f'snapshot:{sid}')
        db.commit()
        return go(back_to, request, 'Snapshot deleted.')
    if action != 'restore':
        raise HTTPException(404)
    if confirm != '1':
        return go(back_to, request, 'Tick the box to confirm the restore.', 'error')
    n = D.restore_snapshot(db, e, s)
    audit(db, request, p, 'demo_snapshot_restore', f'snapshot:{sid}', rows=n)
    db.commit()
    return go(back_to, request, f'Restored "{s.name}" ({n} records).')


@router.post('/admin/demo/exam')
def exam_demo(request: Request, p=Depends(require_admin_presenter), db: Session = Depends(get_db)):
    """2.17.0: a central exam in DEMO-SE301 that opens now (timed quizzes, accommodations, the integrity advisor, make-ups)."""
    e = D.env(db)
    got = D.add_exam_demo(db, e) if e else None
    if not got:
        return go('/admin/demo', request, 'Create the demo first.', 'error')
    q, n = got
    audit(db, request, p, 'demo_exam', f'quiz:{q.id}', finished=n)
    db.commit()
    return go('/admin/demo#exam', request, f'"{q.title}" is open now until {q.closes_at.astimezone(__import__("app.web", fromlist=["tz"]).tz()):%H:%M} '
              f'(central exam, 5 of 10 questions per attempt); {n} students have already finished.')


@router.post('/admin/demo/rules')
def rules_demo(request: Request, p=Depends(require_admin_presenter), db: Session = Depends(get_db)):
    """2.19.0: release rules and a per-day late rule in DEMO-SE301."""
    e = D.env(db)
    got = D.add_rules_demo(db, e) if e else None
    if not got:
        return go('/admin/demo', request, 'Create the demo first.', 'error')
    first, second = got
    audit(db, request, p, 'demo_rules', f'task:{second.id}')
    db.commit()
    return go('/admin/demo#rules', request, f'"{second.title}" opens after "{first.title}" is submitted; Week 8 opens in two days; '
              f'"{first.title}" loses 10% a day late, up to 3 days.')


# ---------------- 2.16.0: the new-course scenario ----------------

@router.post('/admin/demo/newcourse/build')
def newcourse_build(request: Request, confirm: str = Form(''), teacher: str = Form(''), p=Depends(require_admin_presenter),
                    db: Session = Depends(get_db)):
    if confirm != '1':
        return go('/admin/demo#newcourse', request, 'Tick the box to confirm: the scenario\'s current state will be replaced.', 'error')
    c, deleted = NC.build(db, with_teacher=teacher == '1')
    audit(db, request, p, 'demo_build', 'demo:newcourse', deleted=deleted, teacher=teacher == '1')
    db.commit()
    return go('/admin/demo#newcourse', request, f'{c.code} is empty and ready' + (' with its teacher signed up.' if teacher == '1' else ': no teacher yet.')
              + ' The Software Engineering demo was not touched.')


def _xlsx(data, name):
    from fastapi.responses import Response
    return Response(data, media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                    headers={'Content-Disposition': f'attachment; filename="{name}"'})


@router.get('/admin/demo/newcourse/students.xlsx')
def newcourse_students(p=Depends(require_admin_presenter)):
    return _xlsx(NC.students_xlsx(), 'CSE-4105-students.xlsx')


@router.get('/admin/demo/newcourse/question-bank.xlsx')
def newcourse_bank(p=Depends(require_admin_presenter)):
    return _xlsx(NC.question_bank_xlsx(), 'CSE-4105-week1-question-bank.xlsx')


@router.get('/admin/demo/newcourse/week1-slides.pdf')
def newcourse_slides(p=Depends(require_admin_presenter)):
    from fastapi.responses import Response
    return Response(NC.slides_pdf(), media_type='application/pdf', headers={'Content-Disposition': 'attachment; filename="CSE-4105-week1-slides.pdf"'})


@router.get('/admin/demo/newcourse/syllabus.docx')
def newcourse_syllabus(p=Depends(require_admin_presenter)):
    from fastapi.responses import Response
    return Response(NC.syllabus_docx(), media_type='application/vnd.openxmlformats-officedocument.wordprocessingml.document',
                    headers={'Content-Disposition': 'attachment; filename="CSE-4105-syllabus.docx"'})


@router.get('/admin/demo/newcourse/course-setup.xlsx')
def newcourse_setup(p=Depends(require_admin_presenter)):
    return _xlsx(NC.course_setup_xlsx(), 'CSE-4105-course-setup.xlsx')


@router.get('/admin/demo/validate')
def validate(request: Request, p=Depends(require_admin_presenter), db: Session = Depends(get_db)):
    e = D.env(db)
    return render(request, 'demo/validate.html', user=p, env=e, v=D.validate(db, e) if e else None)


# ---------------- personas ----------------

def _env_of(db, target):
    """2.16.0: the demo environment a persona belongs to (the Software Engineering demo or the new-course scenario)."""
    e = db.get(DemoEnv, target.demo_env_id) if target is not None and target.demo_env_id else None
    if e is None or e.code not in ((D.env(db).code if D.env(db) else None), NC.CODE):
        return None, None
    return e, (NC.course(db, e) if e.code == NC.CODE else D.course(db, e))


def _enter(request, db, presenter, target, nxt):
    e, c = _env_of(db, target)
    if not e or not target.active:
        raise HTTPException(403, 'Only accounts of the demonstration environment can be selected.')
    audit(db, request, presenter, 'demo_switch', f'user:{target.id}', persona=target.full_name)
    target.must_change_password = False                    # QA04 D1: a persona never has a password to change
    db.commit()
    login_session(request, target)                         # an ordinary session as the persona: its own permissions only
    request.session.update({'demo_presenter': presenter.id, 'demo_since': int(time.time()), 'demo_sv': presenter.session_version,
                            'demo_env': e.id, 'course_id': c.id if c else None})
    if 'demo_admin' in (target.roles or []):
        nxt = '/demo/admin'
    return RedirectResponse(_safe(nxt), status_code=303)


def _return(request, db, user, p, nxt='/admin/demo'):
    audit(db, request, p, 'demo_return', f'user:{user.id}')
    db.commit()
    login_session(request, p)
    return RedirectResponse(nxt, status_code=303)


@router.post('/demo/switch')
def switch(request: Request, uid: int = Form(0), key: str = Form(''), next: str = Form('/'), user=Depends(require_user), db: Session = Depends(get_db)):
    p = presenter_of(request, db, user)
    if not p:
        raise HTTPException(403, 'Persona switching is for administrators running the demo.')
    e = D.env(db)
    target = D.persona_by_key(db, e, key) if key else db.get(User, uid)
    if target is None or _env_of(db, target)[0] is None:
        raise HTTPException(403, 'Only accounts of the demonstration environment can be selected.')
    if not next or next == '/':
        next = {'faculty': '/teacher', 'ta': '/teacher'}.get(target.role, '/student')
    return _enter(request, db, p, target, next)


@router.post('/demo/return')
def return_(request: Request, user=Depends(require_user), db: Session = Depends(get_db)):
    p = presenter_of(request, db, user)
    if not p or not user.demo_env_id:
        raise HTTPException(403, 'Not in a demo session.')
    return _return(request, db, user, p)


@router.post('/demo/guide/{journey}/{n}')
def guide_step(journey: str, n: int, request: Request, user=Depends(require_user), db: Session = Depends(get_db)):
    """2.12.10: open step n of a journey as its persona; the corner overlay then shows the step with Back and Next."""
    p = presenter_of(request, db, user)
    st = G.step(journey, n)
    if not p or st is None:
        raise HTTPException(403 if not p else 404)
    key, path, _, _ = st
    if journey in G.NEWCOURSE:                             # 2.16.0: the new-course journey (its own environment)
        e = NC.env(db)
        target = None if key == 'presenter' else NC.persona_by_key(db, e, key)
        nxt = G.resolve_newcourse(db, e, path)
        if key == 'presenter':                             # the administrator's own steps: as the presenter, no persona
            resp = _return(request, db, user, p, _safe(nxt)) if user.demo_env_id else RedirectResponse(_safe(nxt), status_code=303)
        elif target is None:
            flash(request, 'This person has no account yet: do the earlier steps of the journey first.', 'error')
            resp = RedirectResponse('/admin/demo#newcourse', status_code=303)
        else:
            resp = _enter(request, db, p, target, nxt)
    else:
        e = D.env(db)
        resp = _enter(request, db, p, D.persona_by_key(db, e, key), G.resolve(db, e, path))
    request.session['demo_guide'] = [journey, n]
    return resp


@router.post('/demo/guide-stop')
def guide_stop(request: Request, next: str = Form('/'), user=Depends(require_user), db: Session = Depends(get_db)):
    if not presenter_of(request, db, user):
        raise HTTPException(403)
    request.session.pop('demo_guide', None)
    return RedirectResponse(_safe(next), status_code=303)


# ---------------- inbox and the demo administrator ----------------

@router.get('/demo/inbox')
def inbox(request: Request, to: int = 0, user=Depends(require_user), db: Session = Depends(get_db)):
    p = presenter_of(request, db, user)
    envs = [x.id for x in (D.env(db), NC.env(db)) if x]    # 2.16.0: both demo environments' mail
    if not envs or not (p or user.demo_env_id in envs):
        raise HTTPException(403)
    q = select(DemoMail).where(DemoMail.demo_env_id.in_(envs))
    if not p or user.demo_env_id:                          # a persona sees only their own mail (QA04 D10)
        to = user.id
    if to:
        q = q.where(DemoMail.to_user_id == to)
    mails = list(db.scalars(q.order_by(DemoMail.created_at.desc()).limit(200)))
    people = sorted({m.to_user for m in db.scalars(select(DemoMail).where(DemoMail.demo_env_id.in_(envs))) if m.to_user},
                    key=lambda u: u.full_name) if p else []
    return render(request, 'demo/inbox.html', user=user, mails=mails, people=people, to=to, presenter=bool(p))


@router.get('/demo/inbox/{mid}')
def inbox_mail(mid: int, request: Request, user=Depends(require_user), db: Session = Depends(get_db)):
    p = presenter_of(request, db, user)
    m = db.get(DemoMail, mid)
    envs = [x.id for x in (D.env(db), NC.env(db)) if x]
    if not m or m.demo_env_id not in envs or not (p or m.to_user_id == user.id):
        raise HTTPException(404)
    if not m.read_at:
        from ..models import now
        m.read_at = now()
        db.commit()
    import re
    # 2.16.0: also the links to choose a password, confirm an address or sign in (an absolute link loses its host: the demo
    # inbox opens it on this site)
    link = re.search(r'(?:https?://[^/\s]+|(?<![\w/]))(/(?:invite|student|teacher|forms|feedback|reflections|notifications|reset|verify|login)'
                     r'[\w/?=&#.%-]*)', m.text)
    return render(request, 'demo/mail.html', user=user, m=m, link=link.group(1) if link else None, presenter=bool(p))


@router.get('/demo/admin')
def demo_admin(request: Request, user=Depends(require_user), db: Session = Depends(get_db)):
    """The administrator persona: institution-style figures of the demo only (synthetic data, clearly labelled)."""
    e = D.env(db)
    if not e or user.demo_env_id != e.id or 'demo_admin' not in (user.roles or []):
        raise HTTPException(403, 'This page is for the demo administrator.')
    st = D.stats(db, e)
    staff = list(db.scalars(select(CourseMember).where(CourseMember.course_id == st['course'].id, CourseMember.role.in_(('faculty', 'ta')))))
    groups = {}
    for m in db.scalars(select(CourseMember).where(CourseMember.course_id == st['course'].id, CourseMember.role == 'student')):
        groups[m.section] = groups.get(m.section, 0) + 1
    return render(request, 'demo/admin.html', user=user, st=st, staff=staff, groups=dict(sorted(groups.items())), v=D.validate(db, e),
                  adate=D.academic_date(db, e))
