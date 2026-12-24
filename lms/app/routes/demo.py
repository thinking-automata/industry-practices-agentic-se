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
from ..demo import guide as G, seed as S, service as D
from ..models import CourseMember, DemoMail, DemoSnapshot, User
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
    return render(request, 'demo/centre.html', user=user, env=e, st=st, stages=S.STAGES, personas=D.personas(db, e) if st else [],
                  scenarios=G.SCENARIOS, journeys=G.JOURNEYS, snaps=snaps, adate=D.academic_date(db, e) if st else None,
                  inbox=db.scalar(select(DemoMail.id).where(DemoMail.demo_env_id == e.id).limit(1)) if e else None)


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


@router.post('/admin/demo/snapshot')
def snapshot(request: Request, name: str = Form(''), p=Depends(require_admin_presenter), db: Session = Depends(get_db)):
    e = D.env(db)
    if not e or not D.course(db, e):
        return go('/admin/demo', request, 'Create the demo first.', 'error')
    s = D.save_snapshot(db, e, name, p)
    audit(db, request, p, 'demo_snapshot', f'snapshot:{s.id}', rows=s.rows)
    db.commit()
    return go('/admin/demo', request, f'Snapshot "{s.name}" saved ({s.rows} records, {s.size // 1024} KB).')


@router.post('/admin/demo/snapshot/{sid}/{action}')
def snapshot_action(sid: int, action: str, request: Request, confirm: str = Form(''), p=Depends(require_admin_presenter), db: Session = Depends(get_db)):
    e = D.env(db)
    s = db.get(DemoSnapshot, sid)
    if not e or not s or s.demo_env_id != e.id:
        raise HTTPException(404)
    if action == 'delete':
        db.delete(s)
        audit(db, request, p, 'demo_snapshot_delete', f'snapshot:{sid}')
        db.commit()
        return go('/admin/demo', request, 'Snapshot deleted.')
    if action != 'restore':
        raise HTTPException(404)
    if confirm != '1':
        return go('/admin/demo', request, 'Tick the box to confirm the restore.', 'error')
    n = D.restore_snapshot(db, e, s)
    audit(db, request, p, 'demo_snapshot_restore', f'snapshot:{sid}', rows=n)
    db.commit()
    return go('/admin/demo', request, f'Restored "{s.name}" ({n} records).')


@router.get('/admin/demo/validate')
def validate(request: Request, p=Depends(require_admin_presenter), db: Session = Depends(get_db)):
    e = D.env(db)
    return render(request, 'demo/validate.html', user=p, env=e, v=D.validate(db, e) if e else None)


# ---------------- personas ----------------

def _enter(request, db, presenter, target, nxt):
    e = D.env(db)
    if not e or target is None or target.demo_env_id != e.id or not target.active:
        raise HTTPException(403, 'Only accounts of the demonstration environment can be selected.')
    c = D.course(db, e)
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
    if target is None or not e or target.demo_env_id != e.id:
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
    e = D.env(db)
    if not e or not (p or user.demo_env_id == e.id):
        raise HTTPException(403)
    q = select(DemoMail).where(DemoMail.demo_env_id == e.id)
    if not p or user.demo_env_id:                          # a persona sees only their own mail (QA04 D10)
        to = user.id
    if to:
        q = q.where(DemoMail.to_user_id == to)
    mails = list(db.scalars(q.order_by(DemoMail.created_at.desc()).limit(200)))
    people = sorted({m.to_user for m in db.scalars(select(DemoMail).where(DemoMail.demo_env_id == e.id)) if m.to_user}, key=lambda u: u.full_name) if p else []
    return render(request, 'demo/inbox.html', user=user, mails=mails, people=people, to=to, presenter=bool(p))


@router.get('/demo/inbox/{mid}')
def inbox_mail(mid: int, request: Request, user=Depends(require_user), db: Session = Depends(get_db)):
    p = presenter_of(request, db, user)
    m = db.get(DemoMail, mid)
    e = D.env(db)
    if not m or not e or m.demo_env_id != e.id or not (p or m.to_user_id == user.id):
        raise HTTPException(404)
    if not m.read_at:
        from ..models import now
        m.read_at = now()
        db.commit()
    import re
    link = re.search(r'(?<![\w/])(/(?:invite|student|teacher|forms|feedback|reflections|notifications)[\w/?=&#.-]*)', m.text)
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
