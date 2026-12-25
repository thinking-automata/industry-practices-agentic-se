"""2.12.5 (Q-7): attendance. Staff: /teacher/attendance (sessions), /teacher/attendance/<id> (the phone list, the code).
Students: /attendance (my record and the code box)."""
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import attendance as AT
from ..ctx import course_id as cid
from ..db import get_db
from ..models import ClassSession, User, now
from ..security import audit, csrf_protect, flash, require_staff, require_student
from ..web import local_input, parse_local, render

from ..i18n import gettext as _t  # noqa: E402  2.12.6 (Q-5)
router = APIRouter(dependencies=[Depends(csrf_protect)])


def _students(db):
    return list(db.scalars(select(User).where(User.class_member(), User.active.is_(True)).order_by(User.student_id, User.full_name)))


def _session(db, sid):
    s = db.get(ClassSession, sid)
    if s is None or s.course_id != cid():
        raise HTTPException(404)
    return s


@router.get('/teacher/attendance')
def sessions_page(request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    rows = AT.sessions(db, cid())
    studs = _students(db)
    summ = AT.summary(db, cid(), [s.id for s in studs])
    mp = AT.min_percent(db)
    studs = sorted(studs, key=lambda s: (summ.get(s.id, {}).get('percent') is None, summ.get(s.id, {}).get('percent') or 0, s.full_name))   # 2.13.1 (staff F6): lowest first
    below = [s for s in studs if mp is not None and summ.get(s.id, {}).get('percent') is not None and summ[s.id]['percent'] < mp]
    return render(request, 'attendance/sessions.html', user=user, rows=rows, studs=studs, summ=summ, min_percent=mp, below=below,
                  default_start=local_input(now().replace(minute=0, second=0, microsecond=0)))


@router.post('/teacher/attendance')
def new_session(request: Request, starts_at: str = Form(''), title: str = Form('Class'), user=Depends(require_staff), db: Session = Depends(get_db)):
    d = parse_local(starts_at) or now()
    s = ClassSession(course_id=cid(), starts_at=d, title=(title or 'Class').strip()[:120], created_by=user.id)
    db.add(s)
    db.flush()
    audit(db, request, user, 'attendance_session', f'class_session:{s.id}', at=d.isoformat())
    db.commit()
    return RedirectResponse(f'/teacher/attendance/{s.id}', status_code=303)


@router.get('/teacher/attendance/{sid}')
def take_page(sid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    s = _session(db, sid)
    marks = AT.marks_for(db, s.id)
    code_live = bool(s.code and s.code_expires_at and s.code_expires_at > now())
    return render(request, 'attendance/take.html', user=user, s=s, studs=_students(db), marks=marks, statuses=AT.STATUSES,
                  code_live=code_live, code_left=int((s.code_expires_at - now()).total_seconds() // 60) + 1 if code_live else 0)


@router.post('/teacher/attendance/{sid}')
async def take_save(sid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    s = _session(db, sid)
    form = await request.form()
    ids = {st.id for st in _students(db)}
    statuses = {int(k[3:]): v for k, v in form.items() if k.startswith('st_') and k[3:].isdigit() and int(k[3:]) in ids}
    n = AT.save(db, user, s, statuses)
    counts = {k: sum(1 for v in statuses.values() if v == k) for k, _ in AT.STATUSES}
    audit(db, request, user, 'attendance_save', f'class_session:{s.id}', changed=n, **counts)
    db.commit()
    flash(request, f'Saved: {counts["present"]} present, {counts["late"]} late, {counts["absent"]} absent.')
    return RedirectResponse('/teacher/attendance', status_code=303)


@router.post('/teacher/attendance/{sid}/code')
def show_code(sid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    s = _session(db, sid)
    AT.new_code(s)
    audit(db, request, user, 'attendance_code', f'class_session:{s.id}')
    db.commit()
    return RedirectResponse(f'/teacher/attendance/{s.id}#code', status_code=303)


@router.get('/attendance')
def my_page(request: Request, user=Depends(require_student), db: Session = Depends(get_db)):
    rec = AT.my_record(db, user, cid())
    return render(request, 'attendance/student.html', user=user, rec=rec, summ=AT.summary(db, cid(), [user.id]).get(user.id),
                  min_percent=AT.min_percent(db), labels=dict(AT.STATUSES))


@router.post('/attendance/code')
def enter_code(request: Request, code: str = Form(''), user=Depends(require_student), db: Session = Depends(get_db)):
    if AT.wrong_recently(db, user) >= AT.MAX_WRONG:
        flash(request, _t('Too many wrong codes. Wait 10 minutes, or ask your teacher to mark you.'), 'error')
        return RedirectResponse('/attendance', status_code=303)
    s = AT.use_code(db, user, cid(), code)
    if s is None:
        audit(db, request, user, 'attendance_code_wrong', 'attendance')
        db.commit()
        flash(request, _t('That code is not right or has expired.'), 'error')
        return RedirectResponse('/attendance', status_code=303)
    audit(db, request, user, 'attendance_code_ok', f'class_session:{s.id}')
    db.commit()
    flash(request, _t('You are marked present for {title}.').format(title=s.title))
    return RedirectResponse('/attendance', status_code=303)
