"""2.11: closing the teacher–student loop. QW-1 "Message the students who…" (/teacher/message) and QW-2 replies on feedback
(/replies/<item>/<id>, /teacher/replies)."""
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from .. import outreach, replies as R
from ..ctx import course_id as cid
from ..db import get_db
from ..models import FeedbackReply, now
from ..security import audit, csrf_protect, flash, require_staff, require_user
from ..web import render

router = APIRouter(dependencies=[Depends(csrf_protect)])


def _back(request, fallback):
    ref = request.headers.get('referer') or ''
    from urllib.parse import urlparse
    p = urlparse(ref)
    return (p.path + (f'?{p.query}' if p.query else '')) if p.path.startswith('/teacher') and p.netloc in ('', request.url.netloc) else fallback


# ---------------- QW-1 ----------------
@router.get('/teacher/message')
def message_form(request: Request, group: str = '', user=Depends(require_staff), db: Session = Depends(get_db)):
    try:
        title, studs, link, text = outreach.resolve(db, group)
    except ValueError:
        raise HTTPException(404)
    skip = outreach.recent(db, group, [s.id for s in studs])
    return render(request, 'teacher/message.html', user=user, group=group, group_title=title, studs=studs, skip=skip, text=text,
                  allowed=outreach.may_send(user, db), back=_back(request, '/teacher'))


@router.post('/teacher/message')
def message_send(request: Request, group: str = Form(''), text: str = Form(''), channel: str = Form('both'), back: str = Form('/teacher'),
                 user=Depends(require_staff), db: Session = Depends(get_db)):
    if not outreach.may_send(user, db):
        raise HTTPException(403, 'Teaching assistants can message students only when the course allows it (Course setup).')
    text = text.strip()[:2000]
    if not text:
        flash(request, 'Write a message first.', 'error')
        return RedirectResponse(f'/teacher/message?group={group}', status_code=303)
    try:
        sent, skipped = outreach.send(db, user, group, text, email=channel == 'both')
    except ValueError:
        raise HTTPException(404)
    audit(db, request, user, 'message_students', group, recipients=len(sent), skipped_recent=len(skipped), email=channel == 'both')
    db.commit()
    flash(request, f'Sent to {len(sent)} student(s), each privately.' + (f' {len(skipped)} skipped: they got this message in the last 12 hours.' if skipped else ''))
    return RedirectResponse(back if back.startswith('/teacher') else '/teacher', status_code=303)


# ---------------- QW-2 ----------------
def _info(db, user, item, item_id):
    if item not in R.ITEMS:
        raise HTTPException(404)
    info = R.resolve(db, item, item_id)
    if not R.can_view(db, user, info):
        raise HTTPException(404)              # another student, or not visible yet: as if it did not exist
    return info


def _may_write(request, db, user, info):
    """2.12.14 (S15): writing needs a current place in the item's course, and the course must not be read-only."""
    from .. import convos as C
    from ..security import read_only_guard
    request.state.course_id = info['course_id']
    read_only_guard(request, db)
    if not C.can_write(db, user, info['course_id'], info['student_id']):
        raise HTTPException(403, 'You are no longer in this course, so you can read this thread but not reply.')


@router.get('/replies/{item}/{item_id}')
def thread_page(item: str, item_id: int, request: Request, user=Depends(require_user), db: Session = Depends(get_db)):
    info = _info(db, user, item, item_id)
    msgs = R.thread(db, item, item_id)
    staff_view = user.id != info['student_id']
    if not request.session.get('view_as'):
        R.mark_seen(db, user, item, item_id, info)
        db.commit()
    return render(request, 'replies.html', user=user, info=info, msgs=msgs, item=item, item_id=item_id, staff_view=staff_view,
                  can_delete={m.id for m in msgs if m.author_id == user.id and now() - m.created_at < R.DELETE_WINDOW and not staff_view})


@router.post('/replies/{item}/{item_id}')
def thread_post(item: str, item_id: int, request: Request, body: str = Form(''), user=Depends(require_user), db: Session = Depends(get_db)):
    info = _info(db, user, item, item_id)
    if request.session.get('view_as'):
        raise HTTPException(403, 'Viewing as a student changes nothing.')
    _may_write(request, db, user, info)
    body = body.strip()
    if not body:
        flash(request, 'Write a reply first.', 'error')
        return RedirectResponse(f'/replies/{item}/{item_id}', status_code=303)
    r = R.post(db, user, item, item_id, info, body)
    audit(db, request, user, 'feedback_reply', f'{item}:{item_id}', reply=r.id, staff=user.id != info['student_id'])
    db.commit()
    flash(request, 'Reply sent.')
    return RedirectResponse(f'/replies/{item}/{item_id}#r{r.id}', status_code=303)


@router.post('/replies/{item}/{item_id}/delete/{rid}')
def thread_delete(item: str, item_id: int, rid: int, request: Request, user=Depends(require_user), db: Session = Depends(get_db)):
    info = _info(db, user, item, item_id)
    _may_write(request, db, user, info)
    r = db.get(FeedbackReply, rid)
    if r is None or r.item != item or r.item_id != item_id or r.author_id != user.id:
        raise HTTPException(404)
    if now() - r.created_at >= R.DELETE_WINDOW:
        flash(request, 'A reply is kept after 15 minutes.', 'error')
        return RedirectResponse(f'/replies/{item}/{item_id}', status_code=303)
    audit(db, request, user, 'feedback_reply_delete', f'{item}:{item_id}', reply=rid, text=r.body[:500])
    db.delete(r)
    db.commit()
    flash(request, 'Reply deleted.')
    return RedirectResponse(f'/replies/{item}/{item_id}', status_code=303)


@router.get('/teacher/replies')
def replies_list(request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    rows = []
    for r in R.unanswered(db, cid()):
        info = R.resolve(db, r.item, r.item_id)
        if info:
            rows.append((r, info))
    return render(request, 'teacher/replies.html', user=user, rows=rows)
