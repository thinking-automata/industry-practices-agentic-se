"""Feedback in the LMS (2.2): students give peer, team, course and self feedback and see what they received; teachers set the
forms up, watch completion and release summaries."""
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import forms as F, peer, policy, teams
from ..db import get_db
from ..models import Feedback, FormResponse, PeerForm, PeerResponse
from ..security import audit, csrf_protect, flash, require_staff, require_student
from ..web import parse_local, render
from ..ctx import course_id as cid

router = APIRouter(dependencies=[Depends(csrf_protect)])


def go(url, request, msg=None, kind='ok'):
    if msg:
        flash(request, msg, kind)
    return RedirectResponse(url, status_code=303)


def _form(db, fid):
    policy.require_feature('peer_feedback')
    f = db.get(PeerForm, fid)
    if f is None or f.course_id != cid():
        raise HTTPException(404)
    return f


@router.get('/feedback')
def feedback_home(request: Request, user=Depends(require_student), db: Session = Depends(get_db)):
    """One place for feedback: what you are asked to give, and everything you received."""
    give = peer.todo(db, user) if policy.feature('peer_feedback') else []
    got = peer.received(db, user) if policy.feature('peer_feedback') else []
    notes = list(db.scalars(select(Feedback).where(Feedback.course_id == cid(), Feedback.student_id == user.id).order_by(Feedback.created_at.desc()).limit(20)))
    team = teams.team_of(db, user.id)
    keys = [f'u:{user.id}'] + ([f't:{team}'] if team else [])
    forms_fb = list(db.scalars(select(FormResponse).where(FormResponse.course_id == cid(), FormResponse.owner_key.in_(keys),
                                                          FormResponse.feedback_released.is_(True), FormResponse.feedback.is_not(None))
                               .order_by(FormResponse.feedback_at.desc()).limit(20)))
    return render(request, 'peer/home.html', user=user, give=give, got=got, notes=notes, forms_fb=forms_fb, kinds=peer.KINDS, team=team)


@router.get('/feedback/{fid}/{to_key}')
def feedback_fill(fid: int, to_key: str, request: Request, user=Depends(require_student), db: Session = Depends(get_db)):
    policy.require_feature('peer_feedback')
    f = _form(db, fid)
    t = {k: lab for k, lab, _ in peer.targets(db, f, user)}
    if to_key not in t:
        raise HTTPException(404)
    r = peer.response(db, f, user, to_key)
    return render(request, 'peer/fill.html', user=user, f=f, to_key=to_key, label=t[to_key], r=r, open=peer.is_open(f), kinds=peer.KINDS,
                  min_group=peer.MIN_GROUP, team=teams.team_of(db, user.id))


@router.post('/feedback/{fid}/{to_key}')
async def feedback_save(fid: int, to_key: str, request: Request, user=Depends(require_student), db: Session = Depends(get_db)):
    policy.require_feature('peer_feedback')
    f = _form(db, fid)
    form = await request.form()
    ratings = {d['id']: form.get(f'r_{d["id"]}') for d in f.dimensions}
    comments = {p['id']: form.get(f'c_{p["id"]}') for p in f.prompts}
    submit = bool(form.get('submit'))
    try:
        peer.save(db, f, user, to_key, ratings, comments, submit)
    except peer.PeerError as e:
        db.rollback()
        return go(f'/feedback/{fid}/{to_key}', request, str(e), 'error')
    if submit:
        audit(db, request, user, 'peer_submit', f'peer_form:{f.id}', to=to_key if not f.anonymous else 'anonymous')
    db.commit()
    return go('/feedback' if submit else f'/feedback/{fid}/{to_key}', request, 'Feedback submitted. You can change it until the form closes.' if submit else 'Draft saved.')


# ---------------- teachers ----------------

@router.get('/teacher/feedback-forms')
def forms_page(request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    policy.require_feature('peer_feedback')
    rows = [(f, peer.completion(db, f)) for f in peer.forms(db, active_only=False)]
    return render(request, 'peer/admin.html', user=user, rows=rows, kinds=peer.KINDS, is_open=peer.is_open,
                  reflections_awaiting=F.awaiting_feedback(db))


@router.post('/teacher/feedback-forms')
def form_create(request: Request, title: str = Form(''), kind: str = Form('peer'), dimensions: str = Form(''), prompts: str = Form(''),
                scale: int = Form(5), anonymous: str = Form(''), recipient_view: str = Form('summary'), opens_at: str = Form(''),
                closes_at: str = Form(''), week: str = Form(''), next: str = Form(''), user=Depends(require_staff), db: Session = Depends(get_db)):
    policy.require_feature('peer_feedback')
    dims, ps = peer.lines_to_items(dimensions), peer.lines_to_items(prompts)
    if not title.strip() or not (dims or ps):
        return go('/teacher/feedback-forms', request, 'Give a title and at least one rating item or written question.', 'error')
    if not 3 <= scale <= 10:
        return go('/teacher/feedback-forms', request, 'The rating scale must be 3 to 10.', 'error')
    f = PeerForm(course_id=cid(), title=title.strip()[:200], kind=kind if kind in peer.KINDS else 'peer', dimensions=dims, prompts=ps, scale=scale,
                 anonymous=bool(anonymous), recipient_view='summary' if recipient_view == 'summary' else 'none',
                 opens_at=parse_local(opens_at), closes_at=parse_local(closes_at), week=int(week) if week.isdigit() else None, created_by=user.id)
    db.add(f)
    db.flush()
    audit(db, request, user, 'peer_form_create', f'peer_form:{f.id}', kind=f.kind, anonymous=f.anonymous)
    db.commit()
    from ..web import guided_next
    from ..web import fmt_dt
    return go(guided_next(next) or f'/teacher/feedback-forms/{f.id}', request,
              f'"{f.title}" is open to students' + (f' from {fmt_dt(f.opens_at)}' if f.opens_at else ' now') + '.')


@router.get('/teacher/feedback-forms/{fid}')
def form_detail(fid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    f = _form(db, fid)
    rs = list(db.scalars(select(PeerResponse).where(PeerResponse.form_id == f.id).order_by(PeerResponse.team, PeerResponse.to_key)))
    return render(request, 'peer/detail.html', user=user, f=f, rs=rs, c=peer.completion(db, f), kinds=peer.KINDS, is_open=peer.is_open(f))


@router.post('/teacher/feedback-forms/{fid}/state')
def form_state(fid: int, request: Request, action: str = Form(''), user=Depends(require_staff), db: Session = Depends(get_db)):
    f = _form(db, fid)
    if action == 'release':
        f.released = True
    elif action == 'unrelease':
        f.released = False
    elif action == 'close':
        f.active = False
    elif action == 'open':
        f.active = True
    else:
        raise HTTPException(400)
    audit(db, request, user, 'peer_form_state', f'peer_form:{f.id}', op=action)
    db.commit()
    return go(f'/teacher/feedback-forms/{fid}', request, {'release': 'Summaries released to students (closed for new answers).',
                                                          'unrelease': 'Release withdrawn.', 'close': 'Closed.', 'open': 'Open again.'}[action])
