"""2.11.2: feedback on the assistant's answers (👍/👎 with a reason) and on pages ("Was this page helpful?"), and Admin › Feedback."""
import hashlib
import io
from datetime import timedelta

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from sqlalchemy import Integer, cast, func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import AIMessage, AnswerVote, PageFeedback, User, now
from ..security import audit, csrf_protect, flash, require_admin, require_user
from ..web import render

router = APIRouter(dependencies=[Depends(csrf_protect)])
REASONS = [('wrong', 'Wrong'), ('unclear', 'Unclear'), ('outdated', 'Out of date'), ('not_asked', 'Not what I asked'), ('other', 'Other')]
SOURCES = ('builtin', 'ai', 'cache')


def _role(request, user, db):
    from .assist import _role as r
    try:
        return r(request, user, db)
    except Exception:
        return 'ADMINISTRATOR' if user.has('admin') else 'STUDENT'


@router.post('/assistant/widget/vote')
def vote(request: Request, mid: int = Form(...), value: int = Form(0), reason: str = Form(''), comment: str = Form(''),
         source: str = Form(''), model: str = Form(''), scope: str = Form(''), user=Depends(require_user), db: Session = Depends(get_db)):
    from ..assist import qcache as Q
    m = db.get(AIMessage, mid)
    if m is None or m.user_id != user.id or m.role != 'assistant':
        raise HTTPException(404)
    v = db.scalar(select(AnswerVote).where(AnswerVote.message_id == mid, AnswerVote.user_id == user.id))
    if value not in (-1, 0, 1):
        raise HTTPException(400)
    if value == 0:
        if v is not None:
            db.delete(v)
        db.commit()
        return JSONResponse({'ok': True, 'vote': 0})
    q = db.scalar(select(AIMessage).where(AIMessage.user_id == user.id, AIMessage.role == 'user', AIMessage.id < mid).order_by(AIMessage.id.desc()).limit(1))
    if v is None:
        v = AnswerVote(message_id=mid, user_id=user.id, vote=value)
        db.add(v)
    v.vote, v.created_at, v.resolved_at = value, now(), None
    v.reason = reason if value < 0 and reason in dict(REASONS) else None
    v.comment = (comment.strip()[:1000] or None) if value < 0 else None
    v.source = source if source in SOURCES else m.source
    v.model = (model or '')[:200] or None
    v.role = _role(request, user, db)
    v.qhash = hashlib.sha256((q.text if q else '').lower().encode()).hexdigest()[:32]
    flagged = False
    if value < 0 and q is not None and scope:
        flagged = Q.expire(scope[:80], q.text, m.text)          # a 👎 on a reused answer takes it out of the cache
    db.commit()
    return JSONResponse({'ok': True, 'vote': value, 'flagged': flagged})


@router.post('/feedback/page')
def page_feedback(request: Request, helpful: str = Form(''), comment: str = Form(''), path: str = Form(''), include_url: str = Form(''),
                  user=Depends(require_user), db: Session = Depends(get_db)):
    if helpful not in ('yes', 'no'):
        raise HTTPException(400)
    n = db.scalar(select(func.count()).select_from(PageFeedback).where(PageFeedback.user_id == user.id,
                                                                        PageFeedback.created_at > now() - timedelta(hours=1))) or 0
    if n >= 10:
        return JSONResponse({'ok': False, 'text': 'Thank you: you have sent a lot of feedback this hour. Please try again later.'}, status_code=429)
    p = path.split('?')[0][:200] if include_url == '1' and path.startswith('/') else None
    db.add(PageFeedback(user_id=user.id, role=_role(request, user, db), path=p, helpful=helpful == 'yes', comment=comment.strip()[:1000] or None))
    db.commit()
    return JSONResponse({'ok': True, 'text': 'ধন্যবাদ! Thank you for the feedback.'})


def _filtered(db, kind, role, helpful, page, state):
    rows = []
    if kind in ('', 'assistant'):
        q = select(AnswerVote, AIMessage).join(AIMessage, AIMessage.id == AnswerVote.message_id)
        if role:
            q = q.where(AnswerVote.role == role)
        if helpful in ('yes', 'no'):
            q = q.where(AnswerVote.vote == (1 if helpful == 'yes' else -1))
        if state == 'open':
            q = q.where(AnswerVote.resolved_at.is_(None))
        for v, m in db.execute(q.order_by(AnswerVote.id.desc()).limit(500)):
            rows.append({'kind': 'assistant', 'id': v.id, 'at': v.created_at, 'role': v.role, 'helpful': v.vote > 0, 'where': f'assistant · {v.source}',
                         'detail': (dict(REASONS).get(v.reason, '') + (': ' + v.comment if v.comment else '')).strip(': '), 'answer': m.text[:160],
                         'resolved': v.resolved_at, 'model': v.model})
    if kind in ('', 'page'):
        q = select(PageFeedback)
        if role:
            q = q.where(PageFeedback.role == role)
        if helpful in ('yes', 'no'):
            q = q.where(PageFeedback.helpful.is_(helpful == 'yes'))
        if page:
            q = q.where(PageFeedback.path.contains(page[:100]))
        if state == 'open':
            q = q.where(PageFeedback.resolved_at.is_(None))
        for f in db.scalars(q.order_by(PageFeedback.id.desc()).limit(500)):
            rows.append({'kind': 'page', 'id': f.id, 'at': f.created_at, 'role': f.role, 'helpful': f.helpful, 'where': f.path or '(page not shared)',
                         'detail': f.comment or '', 'answer': '', 'resolved': f.resolved_at, 'model': None})
    rows.sort(key=lambda r: r['at'], reverse=True)
    return rows


@router.get('/admin/feedback')
def admin_feedback(request: Request, kind: str = '', role: str = '', helpful: str = '', page: str = '', state: str = 'open',
                   user=Depends(require_admin), db: Session = Depends(get_db)):
    rows = _filtered(db, kind, role, helpful, page, state)
    per_page = db.execute(select(PageFeedback.path, func.count(), func.sum(cast(PageFeedback.helpful, Integer)))
                          .group_by(PageFeedback.path).order_by(func.count().desc()).limit(20)).all()
    per_source = db.execute(select(AnswerVote.source, func.count(), func.sum(cast(AnswerVote.vote > 0, Integer)))
                            .group_by(AnswerVote.source)).all()
    return render(request, 'admin/feedback.html', user=user, rows=rows, per_page=per_page, per_source=per_source,
                  f={'kind': kind, 'role': role, 'helpful': helpful, 'page': page, 'state': state})


@router.post('/admin/feedback/{kind}/{fid}/resolve')
def resolve(kind: str, fid: int, request: Request, user=Depends(require_admin), db: Session = Depends(get_db)):
    obj = db.get(AnswerVote if kind == 'assistant' else PageFeedback, fid) if kind in ('assistant', 'page') else None
    if obj is None:
        raise HTTPException(404)
    obj.resolved_at = now()
    audit(db, request, user, 'feedback_resolve', f'{kind}:{fid}')
    db.commit()
    flash(request, 'Marked as resolved.')
    ref = request.headers.get('referer') or '/admin/feedback'
    return RedirectResponse(ref if '/admin/feedback' in ref else '/admin/feedback', status_code=303)


@router.get('/admin/feedback.csv')
def export(kind: str = '', role: str = '', helpful: str = '', page: str = '', state: str = '', user=Depends(require_admin),
           db: Session = Depends(get_db)):
    buf = io.StringIO()
    from ..exports import SafeWriter
    w = SafeWriter(buf)                         # 2.12.14 (S16): formula-safe, like every other CSV
    w.writerow(['kind', 'when', 'role', 'helpful', 'where', 'reason / comment', 'answer (first 160 characters)', 'model', 'resolved'])
    for r in _filtered(db, kind, role, helpful, page, state):
        w.writerow([r['kind'], r['at'].isoformat(), r['role'] or '', 'yes' if r['helpful'] else 'no', r['where'], r['detail'], r['answer'],
                    r['model'] or '', r['resolved'].isoformat() if r['resolved'] else ''])
    return Response(buf.getvalue(), media_type='text/csv', headers={'Content-Disposition': 'attachment; filename="lms-feedback.csv"'})


def open_negatives(db):
    """Unresolved 👎 (answers) and "not helpful" (pages), for the admin's attention list."""
    a = db.scalar(select(func.count()).select_from(AnswerVote).where(AnswerVote.vote < 0, AnswerVote.resolved_at.is_(None))) or 0
    p = db.scalar(select(func.count()).select_from(PageFeedback).where(PageFeedback.helpful.is_(False), PageFeedback.resolved_at.is_(None))) or 0
    return a + p
