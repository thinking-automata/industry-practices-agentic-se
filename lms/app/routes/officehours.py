"""2.12.3 (Q-3): office hours. Students: /office-hours. Teachers: /teacher/office-hours (publish slots, the day's list)."""
from datetime import date as _date, datetime, time as _time, timedelta

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import officehours as OH
from ..ctx import course_id as cid
from ..db import get_db
from ..models import Notification, OfficeBooking, OfficeSlot, now
from ..security import audit, csrf_protect, flash, require_staff, require_student
from ..web import render, tz

from ..i18n import gettext as _t  # noqa: E402  2.12.6 (Q-5)
router = APIRouter(dependencies=[Depends(csrf_protect)])


# ---------------- students ----------------
@router.get('/office-hours')
def student_page(request: Request, user=Depends(require_student), db: Session = Depends(get_db)):
    slots = [s for s in OH.upcoming(db, cid()) if s.starts_at > now()]
    mine = OH.my_bookings(db, user, cid())
    booked = {b.slot_id for b in mine}
    left = {s.id: s.capacity - OH.taken(db, s.id) for s in slots}
    cut = OH.cutoff_hours(db)
    open_ = [s for s in slots if s.id not in booked and left[s.id] > 0 and now() <= s.starts_at - timedelta(hours=cut)]
    return render(request, 'officehours/student.html', user=user, open_slots=open_, mine=mine, left=left, cutoff=cut, modes=OH.MODES,
                  can_cancel={b.id for b in mine if now() <= b.slot.starts_at - timedelta(hours=cut)})


@router.post('/office-hours/{slot_id}/book')
def book(slot_id: int, request: Request, note: str = Form(''), user=Depends(require_student), db: Session = Depends(get_db)):
    try:
        b = OH.book(db, user, slot_id, cid(), note)
    except OH.BookingError as e:
        db.rollback()
        flash(request, str(e), 'error')
        return RedirectResponse('/office-hours', status_code=303)
    audit(db, request, user, 'office_book', f'office_slot:{slot_id}', booking=b.id)
    db.commit()
    flash(request, _t('Booked: {when}. It is in your calendar feed; you get a reminder the day before.').format(when=OH._dt(b.slot.starts_at)))
    return RedirectResponse('/office-hours', status_code=303)


@router.post('/office-hours/booking/{bid}/cancel')
def cancel(bid: int, request: Request, user=Depends(require_student), db: Session = Depends(get_db)):
    b = db.get(OfficeBooking, bid)
    if b is None or b.student_id != user.id or b.status != 'booked':
        raise HTTPException(404)
    try:
        OH.cancel(db, user, b)
    except OH.BookingError as e:
        db.rollback()
        flash(request, str(e), 'error')
        return RedirectResponse('/office-hours', status_code=303)
    audit(db, request, user, 'office_cancel', f'office_slot:{b.slot_id}', booking=b.id)
    db.commit()
    flash(request, _t('Cancelled. The place is free for someone else.'))
    return RedirectResponse('/office-hours', status_code=303)


# ---------------- staff ----------------
@router.get('/teacher/office-hours')
def staff_page(request: Request, day: str = '', user=Depends(require_staff), db: Session = Depends(get_db)):
    try:
        d = _date.fromisoformat(day) if day else now().astimezone(tz()).date()
    except ValueError:
        d = now().astimezone(tz()).date()
    start = datetime.combine(d, _time(0, 0), tzinfo=tz())
    day_slots = list(db.scalars(select(OfficeSlot).where(OfficeSlot.course_id == cid(), OfficeSlot.active.is_(True),
                                                         OfficeSlot.starts_at >= start, OfficeSlot.starts_at < start + timedelta(days=1))
                                .order_by(OfficeSlot.starts_at)))
    soon = [s for s in OH.upcoming(db, cid(), days=28) if s.starts_at >= start + timedelta(days=1)]
    bk = OH.bookings_for(db, [s.id for s in day_slots + soon])
    return render(request, 'officehours/staff.html', user=user, day=d, day_slots=day_slots, soon=soon, bk=bk, modes=OH.MODES,
                  status=OH.STATUS, prev=(d - timedelta(days=1)).isoformat(), next=(d + timedelta(days=1)).isoformat(),
                  cutoff=OH.cutoff_hours(db), can_edit=user.is_staff, default_date=d.isoformat(), tz=tz())


@router.post('/teacher/office-hours')
def create(request: Request, on: str = Form(''), at: str = Form(''), minutes: int = Form(15), count: int = Form(1), mode: str = Form('in_person'),
           place: str = Form(''), capacity: int = Form(1), note: str = Form(''), user=Depends(require_staff), db: Session = Depends(get_db)):
    if not user.is_staff:
        raise HTTPException(403)
    try:
        first = datetime.combine(_date.fromisoformat(on), _time.fromisoformat(at), tzinfo=tz())
    except ValueError:
        flash(request, 'Nothing was published: choose a date and a start time.', 'error')
        return RedirectResponse('/teacher/office-hours', status_code=303)
    minutes, count, capacity = max(5, min(240, minutes)), max(1, min(16, count)), max(1, min(50, capacity))
    mode = mode if mode in OH.MODES else 'in_person'
    place = place.strip()[:300]
    if mode == 'online' and place and not place.startswith('https://'):
        flash(request, 'Nothing was published: an online meeting link must start with https://', 'error')
        return RedirectResponse(f'/teacher/office-hours?day={on}', status_code=303)
    # 2.12.12: always say what happened. Slots that have already started are skipped (with the reason); the rest are
    # published, and slots inside the booking cut-off are named, since students can no longer book them online.
    t, hm = now(), lambda d: d.astimezone(tz()).strftime('%H:%M')
    starts = [first + timedelta(minutes=i * minutes) for i in range(count)]
    future = [x for x in starts if x > t]
    if not future:
        flash(request, f'Nothing was published: {hm(starts[-1]) if count > 1 else hm(first)} on {first.strftime("%d %b")} has already passed '
                       f'(it is {hm(t)} now, course time). Choose a later start time.', 'error')
        return RedirectResponse(f'/teacher/office-hours?day={on}', status_code=303)
    for x in future:
        db.add(OfficeSlot(course_id=cid(), staff_id=user.id, starts_at=x, minutes=minutes, mode=mode,
                          place=place or None, capacity=capacity, note=note.strip()[:300] or None))
    audit(db, request, user, 'office_slots_add', on, at=at, count=len(future), skipped=count - len(future), minutes=minutes, capacity=capacity, mode=mode)
    db.commit()
    n = len(future)
    msg = (f'Published {n} slot{"s" if n != 1 else ""} on {first.strftime("%a %d %b")}: {", ".join(hm(x) for x in future)} '
           f'({minutes} min each). They are listed under This day.')
    if n < count:
        msg += f' Skipped {count - n} that had already started ({", ".join(hm(x) for x in starts if x <= t)}).'
    cut = OH.cutoff_hours(db)
    late = [x for x in future if x - t < timedelta(hours=cut)]
    if late and cut:
        msg += (f' Students can book until {cut} hour{"s" if cut != 1 else ""} before a slot starts, so '
                f'{", ".join(hm(x) for x in late)} can no longer be booked online.')
    flash(request, msg)
    return RedirectResponse(f'/teacher/office-hours?day={on}', status_code=303)


@router.post('/teacher/office-hours/{slot_id}/remove')
def remove_slot(slot_id: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    if not user.is_staff:
        raise HTTPException(403)
    s = db.get(OfficeSlot, slot_id)
    if s is None or s.course_id != cid():
        raise HTTPException(404)
    s.active = False
    for b in OH.bookings_for(db, [s.id]).get(s.id, []):
        if b.status == 'booked':
            OH.cancel(db, user, b, by_staff=True)
            from .. import automation
            automation.notify(db, b.student, 'office_hour', f'oh_slot_cancel:{b.id}', f'Your teacher cancelled office hours {OH._dt(s.starts_at)}. Please book another time.',
                              '/office-hours', email_text=f'আপনার Teacher **{OH._dt(s.starts_at)}**-এর Office hour বাতিল করেছেন। অন্য সময় Book করুন।',
                              title='Office hours cancelled')
    audit(db, request, user, 'office_slot_remove', f'office_slot:{s.id}')
    db.commit()
    flash(request, 'Slot removed; anyone who had booked it was told.')
    return RedirectResponse(f'/teacher/office-hours?day={OH._day(s)}', status_code=303)


@router.post('/teacher/office-hours/booking/{bid}/mark')
def mark(bid: int, request: Request, status: str = Form(''), user=Depends(require_staff), db: Session = Depends(get_db)):
    if not user.is_staff:
        raise HTTPException(403)
    b = db.get(OfficeBooking, bid)
    if b is None or b.slot.course_id != cid() or status not in ('attended', 'no_show', 'booked'):
        raise HTTPException(404)
    b.status, b.marked_by = status, user.id
    audit(db, request, user, 'office_mark', f'office_booking:{b.id}', status=status)
    db.commit()
    return RedirectResponse(f'/teacher/office-hours?day={OH._day(b.slot)}', status_code=303)
