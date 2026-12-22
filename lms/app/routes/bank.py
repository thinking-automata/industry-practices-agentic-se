"""2.11.8 (QW-8): each teacher's own comment bank. Save a feedback comment once, insert it with one click (or by typing "#")
into assignment, quiz and reflection feedback. Private: only its owner ever lists, uses or deletes a comment."""
from fastapi import APIRouter, Depends, Form, HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import BankComment
from ..security import csrf_protect, require_user

router = APIRouter(dependencies=[Depends(csrf_protect)])
LIMIT = 300                       # comments per teacher


def require_marker(user=Depends(require_user)):
    if not (user.is_grader or user.has('faculty') or user.has('ta') or user.has('admin')):
        raise HTTPException(403, 'The comment bank is for teachers.')
    return user


def _row(c):
    return {'id': c.id, 'text': c.text, 'used': c.used}


@router.get('/bank/comments')
def bank_list(q: str = '', user=Depends(require_marker), db: Session = Depends(get_db)):
    s = select(BankComment).where(BankComment.user_id == user.id)
    if q.strip():
        s = s.where(BankComment.text.ilike(f'%{q.strip()[:60]}%'))
    rows = db.scalars(s.order_by(BankComment.used.desc(), BankComment.created_at.desc()).limit(50))
    return JSONResponse({'comments': [_row(c) for c in rows]}, headers={'Cache-Control': 'no-store'})


@router.post('/bank/comments')
def bank_add(text: str = Form(''), user=Depends(require_marker), db: Session = Depends(get_db)):
    text = ' '.join(text.split()) if '\n' not in text else text.strip()
    if len(text) < 3:
        return JSONResponse({'error': 'Write or select a comment of at least 3 characters first.'}, status_code=400)
    text = text[:2000]
    old = db.scalar(select(BankComment).where(BankComment.user_id == user.id, BankComment.text == text))
    if old:
        return JSONResponse({'comment': _row(old), 'existed': True})
    if (db.scalar(select(func.count()).select_from(BankComment).where(BankComment.user_id == user.id)) or 0) >= LIMIT:
        return JSONResponse({'error': f'Your bank is full ({LIMIT} comments). Delete some first.'}, status_code=400)
    c = BankComment(user_id=user.id, text=text)
    db.add(c)
    db.commit()
    return JSONResponse({'comment': _row(c)})


def _mine(db, user, cid):
    c = db.get(BankComment, cid)
    if c is None or c.user_id != user.id:          # someone else's comment does not exist for you
        raise HTTPException(404)
    return c


@router.post('/bank/comments/{cid}/used')
def bank_used(cid: int, user=Depends(require_marker), db: Session = Depends(get_db)):
    c = _mine(db, user, cid)
    c.used += 1
    db.commit()
    return JSONResponse({'ok': True})


@router.post('/bank/comments/{cid}/delete')
def bank_delete(cid: int, user=Depends(require_marker), db: Session = Depends(get_db)):
    db.delete(_mine(db, user, cid))
    db.commit()
    return JSONResponse({'ok': True})
