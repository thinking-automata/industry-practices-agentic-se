"""2.12.0 (Q-1): private course messages. Students: /messages (my questions), /messages/new, /messages/<id>.
Staff: /teacher/messages (the unanswered queue with age, plus answered and closed), /teacher/messages/new?student=<id>.
Only the student and the course's staff can open a conversation; anyone else gets 404. Every access is audited."""
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import convos as C
from ..ctx import course_id as cid
from ..db import get_db
from ..models import Conversation, Course, User, now
from ..security import audit, csrf_protect, enter_course, flash, read_only_guard, require_staff, require_student, require_user
from ..web import render

from ..i18n import gettext as _t  # noqa: E402  2.12.6 (Q-5)
router = APIRouter(dependencies=[Depends(csrf_protect)])


def _get(db, user, conv_id):
    c = db.get(Conversation, conv_id)
    if c is None or not C.can_open(db, user, c):
        raise HTTPException(404)
    return c


def _viewer(request, user):
    """The person whose eyes these are: an admin viewing as a student sees the student's side, read-only."""
    return getattr(request.state, 'user', None) or user


# ---------------- student ----------------
@router.get('/messages')
def my_messages(request: Request, user=Depends(require_student), db: Session = Depends(get_db)):
    if C.is_staff_of(db, user, cid()) and not request.session.get('view_as'):
        return RedirectResponse('/teacher/messages', status_code=303)
    rows = C.for_student(db, user, cid())
    audit(db, request, getattr(request.state, 'real_user', None) or user, 'messages_list', f'student:{user.id}')
    db.commit()
    return render(request, 'messages/list.html', user=user, rows=rows, reply_days=C.reply_days(db))


@router.get('/messages/new')
def new_form(request: Request, about: str = '', user=Depends(require_student), db: Session = Depends(get_db)):
    choices = C.about_choices(db, user, cid())
    return render(request, 'messages/new.html', user=user, choices=choices, about=about, reply_days=C.reply_days(db),
                  limit_hit=C.started_today(db, user.id, cid()) >= C.MAX_NEW_PER_DAY)


@router.post('/messages/new')
def new_post(request: Request, subject: str = Form(''), body: str = Form(''), about: str = Form(''),
             user=Depends(require_student), db: Session = Depends(get_db)):
    subject, body = subject.strip(), body.strip()
    if not body:
        flash(request, _t('Write your question first.'), 'error')
        return RedirectResponse(f'/messages/new?about={about}', status_code=303)
    if C.started_today(db, user.id, cid()) >= C.MAX_NEW_PER_DAY:
        flash(request, _t('You can start at most {n} conversations a day. Add to an open one instead.').format(n=C.MAX_NEW_PER_DAY), 'error')
        return RedirectResponse('/messages', status_code=303)
    try:
        ab = C.resolve_about(db, user, cid(), about)
    except ValueError:
        raise HTTPException(404)
    if not subject:
        subject = (ab[2] if ab else body.splitlines()[0])[:120]
    c = C.start(db, user, cid(), user, subject, body, about=ab)
    audit(db, request, user, 'message_start', f'conversation:{c.id}', about=about or None)
    db.commit()
    flash(request, _t('Sent to your teaching team. Expected reply: within {n} working day(s).').format(n=C.reply_days(db)) if C.reply_days(db) else _t('Sent to your teaching team.'))
    return RedirectResponse(f'/messages/{c.id}', status_code=303)


# ---------------- both sides ----------------
@router.get('/messages/{conv_id}')
def thread_page(conv_id: int, request: Request, user=Depends(require_user), db: Session = Depends(get_db)):
    real = user
    va = request.session.get('view_as')
    viewer = db.get(User, va) if va and user.has('admin') else user
    c = _get(db, real, conv_id)
    if va and viewer and viewer.id != c.student_id:
        raise HTTPException(404)
    staff_view = viewer.id != c.student_id
    if c.course_id != cid() and not va:
        enter_course(db, c.course_id, need='grader' if staff_view else 'student')
    if not va:
        C.mark_seen(db, viewer, c)
    audit(db, request, real, 'message_view', f'conversation:{c.id}', as_student=bool(va) or None)
    db.commit()
    course = db.get(Course, c.course_id)
    return render(request, 'messages/thread.html', user=viewer, c=c, msgs=C.messages(db, c), staff_view=staff_view,
                  about_link=C.about_link(c, staff_view), reply_days=C.reply_days(db), overdue=C.overdue(db, c),
                  read_only=bool(va) or course.read_only(), age=C.age(c))


@router.post('/messages/{conv_id}')
def thread_post(conv_id: int, request: Request, body: str = Form(''), user=Depends(require_user), db: Session = Depends(get_db)):
    if request.session.get('view_as'):
        raise HTTPException(403, 'Viewing as a student changes nothing.')
    c = _get(db, user, conv_id)
    request.state.course_id = c.course_id
    read_only_guard(request, db)
    if not C.can_write(db, user, c.course_id, c.student_id):   # S15: removed from the course: read only
        raise HTTPException(403, 'You are no longer in this course, so you can read this conversation but not write in it.')
    body = body.strip()
    if not body:
        flash(request, _t('Write a message first.'), 'error')
        return RedirectResponse(f'/messages/{c.id}', status_code=303)
    m = C.post(db, user, c, body)
    audit(db, request, user, 'message_post', f'conversation:{c.id}', message=m.id, staff=user.id != c.student_id)
    db.commit()
    flash(request, _t('Sent.'))
    return RedirectResponse(f'/messages/{c.id}#m{m.id}', status_code=303)


@router.post('/messages/{conv_id}/state')
def thread_state(conv_id: int, request: Request, action: str = Form(''), user=Depends(require_user), db: Session = Depends(get_db)):
    if request.session.get('view_as'):
        raise HTTPException(403, 'Viewing as a student changes nothing.')
    c = _get(db, user, conv_id)
    request.state.course_id = c.course_id
    read_only_guard(request, db)
    if not C.can_write(db, user, c.course_id, c.student_id):   # S15: removed from the course: read only
        raise HTTPException(403, 'You are no longer in this course, so you can read this conversation but not write in it.')
    if action not in ('close', 'reopen'):
        raise HTTPException(400)
    C.set_state(db, user, c, closed=action == 'close')
    audit(db, request, user, 'message_' + action, f'conversation:{c.id}')
    db.commit()
    flash(request, _t('Conversation closed. Writing again reopens it.') if action == 'close' else _t('Conversation reopened.'))
    return RedirectResponse(f'/messages/{c.id}', status_code=303)


# ---------------- staff ----------------
@router.get('/teacher/messages')
def staff_queue(request: Request, show: str = 'open', user=Depends(require_staff), db: Session = Depends(get_db)):
    show = show if show in C.STATES else 'open'
    rows = C.queue(db, cid(), show)
    from .. import replies as R                       # QW-2 replies on feedback wait in the same queue
    fb = []
    if show == 'open':
        for r in R.unanswered(db, cid()):
            info = R.resolve(db, r.item, r.item_id)
            if info:
                fb.append((r, info))
    audit(db, request, user, 'messages_queue', show)
    db.commit()
    t = now()
    return render(request, 'messages/queue.html', user=user, rows=rows, fb=fb, show=show, counts=C.counts(db, cid()),
                  reply_days=C.reply_days(db), age=lambda c: C.age(c, t), overdue=lambda c: C.overdue(db, c, t))


@router.get('/teacher/messages/new')
def staff_new_form(request: Request, student: int = 0, user=Depends(require_staff), db: Session = Depends(get_db)):
    s = _student_in_course(db, student)
    return render(request, 'messages/staff_new.html', user=user, student=s)


@router.post('/teacher/messages/new')
def staff_new_post(request: Request, student: int = Form(0), subject: str = Form(''), body: str = Form(''),
                   user=Depends(require_staff), db: Session = Depends(get_db)):
    if not user.is_staff and not C.is_staff_of(db, user, cid()):
        raise HTTPException(403)
    s = _student_in_course(db, student)
    if not body.strip():
        flash(request, 'Write a message first.', 'error')
        return RedirectResponse(f'/teacher/messages/new?student={s.id}', status_code=303)
    c = C.start(db, user, cid(), s, subject or 'Message from your teacher', body)
    audit(db, request, user, 'message_start', f'conversation:{c.id}', student=s.id)
    db.commit()
    flash(request, f'Sent privately to {s.full_name}.')
    return RedirectResponse(f'/messages/{c.id}', status_code=303)


def _student_in_course(db, sid):
    from ..models import CourseMember
    s = db.get(User, sid)
    ok = s is not None and db.scalar(select(CourseMember.id).where(CourseMember.user_id == sid, CourseMember.course_id == cid(),
                                                                   CourseMember.role == 'student'))
    if not ok:
        raise HTTPException(404)
    return s
