"""2.3: pages that belong to the person rather than one course: notifications, the personal timeline, help and guided
tours, and search. Every query here is limited to what the signed-in person may see."""
from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import notifications as N, timeline as TL
from ..db import get_db
from ..models import CourseMember, Notification, now
from ..security import csrf_protect, flash, require_user, switch_course
from ..web import render, tz

router = APIRouter(dependencies=[Depends(csrf_protect)])


# ---------------- notification centre ----------------

@router.get('/notifications')
def notifications(request: Request, show: str = 'all', user=Depends(require_user), db: Session = Depends(get_db)):
    show = show if show in dict(N.FILTERS) else 'all'
    return render(request, 'me/notifications.html', user=user, rows=N.listing(db, user, show), show=show, filters=N.FILTERS,
                  n_action=len(N.listing(db, user, 'action')), now=now())


def _mine(db, user, nid):
    n = db.get(Notification, nid)
    return n if n and n.user_id == user.id else None


@router.get('/notifications/{nid}/open')
def notification_open(nid: int, request: Request, user=Depends(require_user), db: Session = Depends(get_db)):
    """Mark as read and go to what it points at, in its own course. Reading never completes the activity itself."""
    n = _mine(db, user, nid)
    if not n:
        return RedirectResponse('/notifications', status_code=303)
    if not n.read_at:
        n.read_at = now()
        db.commit()
    if n.course_id and n.course_id != request.state.course_id and db.scalar(select(CourseMember.id).where(
            CourseMember.course_id == n.course_id, CourseMember.user_id == user.id, CourseMember.active.is_(True)).limit(1)):
        switch_course(request, db, n.course_id)
    link = n.link if n.link and n.link.startswith('/') and not n.link.startswith('//') else '/notifications'
    return RedirectResponse(link, status_code=303)


@router.post('/notifications/{nid}/read')
def notification_read(nid: int, request: Request, unread: str = Form(''), user=Depends(require_user), db: Session = Depends(get_db)):
    n = _mine(db, user, nid)
    if n:
        n.read_at = None if unread else (n.read_at or now())
        db.commit()
    return RedirectResponse(request.headers.get('referer') or '/notifications', status_code=303)


@router.post('/notifications/read-all')
def notification_read_all(request: Request, user=Depends(require_user), db: Session = Depends(get_db)):
    for n in db.scalars(select(Notification).where(Notification.user_id == user.id, Notification.read_at.is_(None))):
        n.read_at = now()
    db.commit()
    flash(request, 'All notifications marked as read. Anything that still needs doing stays under "Action required".')
    return RedirectResponse('/notifications', status_code=303)


# ---------------- personal timeline ----------------

@router.get('/timeline')
def timeline(request: Request, course: int = 0, kind: str = '', user=Depends(require_user), db: Session = Depends(get_db)):
    from ..models import Course
    mine = list(db.scalars(select(Course).join(CourseMember, CourseMember.course_id == Course.id).where(
        CourseMember.user_id == user.id, CourseMember.role == 'student', CourseMember.active.is_(True)).order_by(Course.code)))
    if course and course not in [c.id for c in mine]:
        course = 0
    kind = kind if kind in dict(TL.KINDS) else ''
    rows = TL.items(db, user, course or None, kind or None)
    # 2.15.0: the interactive course timeline above the list, for one course: the chosen one, else the current one, else the first
    from .. import coursetl, ctx as _ctx
    pick = next((c for c in mine if c.id == (course or _ctx.course_id())), mine[0] if mine else None)
    ctl = None
    if pick is not None:
        with _ctx.using(pick.id):
            ctl = coursetl.student(db, user, pick)
    return render(request, 'me/timeline.html', user=user, groups=TL.group(rows, tz()), courses=mine, f_course=course, f_kind=kind,
                  kinds=TL.KINDS, tzname=str(tz()), n=len(rows), ctl=ctl, ctl_course=pick)


# ---------------- guided tours and help ----------------

@router.post('/tours/{tour}')
def tour_save(tour: str, request: Request, action: str = Form('step'), step: int = Form(0), user=Depends(require_user), db: Session = Depends(get_db)):
    """Progress of a guided tour (called by tour.js; also the Help page's Replay buttons)."""
    from .. import tours
    if tour not in tours.STEPS or not tours.eligible(user, tour) or action not in ('start', 'step', 'complete', 'skip', 'later', 'reset'):
        return JSONResponse({'ok': False}, status_code=400)
    tours.record(db, user, tour, action, step)
    db.commit()
    if action == 'reset' and request.headers.get('accept', '').startswith('text/html'):
        home = {v: k for k, v in tours.HOME.items()}[tour]
        return RedirectResponse(home + '?tour=start', status_code=303)
    return JSONResponse({'ok': True})


@router.get('/help')
def help_page(request: Request, user=Depends(require_user), db: Session = Depends(get_db)):
    from .. import tours
    mine = [(t, tours.TITLES[t], tours.progress(db, user, t)) for t in ('student', 'faculty', 'admin') if tours.eligible(user, t)]
    return render(request, 'me/help.html', user=user, mine=mine)


# ---------------- search and the command palette ----------------

@router.get('/search.json')
def search_json(request: Request, q: str = '', user=Depends(require_user), db: Session = Depends(get_db)):
    from .. import search
    return JSONResponse({'q': q[:80], 'results': search.run(db, user, q)}, headers={'Cache-Control': 'no-store'})
