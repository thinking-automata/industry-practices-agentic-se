"""2.12.3 (Q-3): office-hour booking.

Teachers publish slots (date and time, length, in person with a place or online with a link, capacity 1-n). Students book
one place with an optional note, or cancel, up to the course's cut-off (office_hours.cutoff_hours, default 2) before the
start. Booking locks the slot row first (SELECT ... FOR UPDATE, the same pattern as team joins), then counts places again,
so two students can never both take the last place. Cancelling frees the place. Staff see each day's list with the notes
and mark attended or no-show. Booked students get a reminder (the QW-3 notification machinery) and both sides see the
booking in their calendar feed (QW-9)."""
from datetime import timedelta

from sqlalchemy import func, select

from . import settings
from .i18n import gettext as _t
from .models import CourseMember, Notification, OfficeBooking, OfficeSlot, User, now

MODES = {'in_person': 'In person', 'online': 'Online'}
STATUS = {'booked': 'Booked', 'cancelled': 'Cancelled', 'attended': 'Attended', 'no_show': 'No-show'}
REMIND_HOURS = 24


class BookingError(Exception):
    pass


def cutoff_hours(db):
    try:
        return max(0, min(72, int((settings.get(db, 'office_hours') or {}).get('cutoff_hours', 2))))
    except (TypeError, ValueError):
        return 2


def taken(db, slot_id):
    return db.scalar(select(func.count()).select_from(OfficeBooking).where(OfficeBooking.slot_id == slot_id,
                                                                           OfficeBooking.status.in_(('booked', 'attended', 'no_show')))) or 0


def upcoming(db, course_id, t=None, days=60):
    t = t or now()
    return list(db.scalars(select(OfficeSlot).where(OfficeSlot.course_id == course_id, OfficeSlot.active.is_(True),
                                                    OfficeSlot.starts_at >= t - timedelta(hours=2),
                                                    OfficeSlot.starts_at <= t + timedelta(days=days)).order_by(OfficeSlot.starts_at)))


def my_bookings(db, user, course_id, t=None):
    t = t or now()
    return list(db.scalars(select(OfficeBooking).join(OfficeSlot, OfficeSlot.id == OfficeBooking.slot_id).where(
        OfficeBooking.student_id == user.id, OfficeSlot.course_id == course_id, OfficeBooking.status == 'booked',
        OfficeSlot.starts_at >= t - timedelta(hours=1)).order_by(OfficeSlot.starts_at)))


def book(db, user, slot_id, course_id, note=''):
    """Take one place. Raises BookingError with a reason the student can act on."""
    slot = db.scalar(select(OfficeSlot).where(OfficeSlot.id == slot_id).with_for_update())       # the lock (AC1)
    if slot is None or slot.course_id != course_id or not slot.active:
        raise BookingError(_t('This time is no longer offered.'))
    if now() > slot.starts_at - timedelta(hours=cutoff_hours(db)):
        raise BookingError(_t('Bookings close {n} hour(s) before the start.').format(n=cutoff_hours(db)))
    b = db.scalar(select(OfficeBooking).where(OfficeBooking.slot_id == slot.id, OfficeBooking.student_id == user.id))
    if b is not None and b.status == 'booked':
        return b
    if taken(db, slot.id) >= slot.capacity:
        raise BookingError(_t('Sorry, this time was just taken. Choose another.'))
    if b is None:
        b = OfficeBooking(slot_id=slot.id, student_id=user.id)
        db.add(b)
    b.status, b.note, b.cancelled_at, b.created_at = 'booked', (note or '').strip()[:500] or None, None, now()
    db.flush()
    if slot.staff_id:
        db.add(Notification(course_id=course_id, user_id=slot.staff_id, kind='office_hour', key=f'oh_booked:{b.id}:{b.created_at:%Y%m%d%H%M%S}',
                            text=f'{user.full_name} booked office hours {_dt(slot.starts_at)}.'[:300], link=f'/teacher/office-hours?day={_day(slot)}'))
    return b


def cancel(db, user, booking, by_staff=False):
    slot = db.scalar(select(OfficeSlot).where(OfficeSlot.id == booking.slot_id).with_for_update())
    if not by_staff and now() > slot.starts_at - timedelta(hours=cutoff_hours(db)):
        raise BookingError(_t('It is less than {n} hour(s) before the start: write to your teacher instead.').format(n=cutoff_hours(db)))
    booking.status, booking.cancelled_at = 'cancelled', now()
    if not by_staff and slot.staff_id:
        db.add(Notification(course_id=slot.course_id, user_id=slot.staff_id, kind='office_hour', key=f'oh_cancel:{booking.id}:{now():%Y%m%d%H%M%S}',
                            text=f'{user.full_name} cancelled office hours {_dt(slot.starts_at)}.'[:300], link=f'/teacher/office-hours?day={_day(slot)}'))


def bookings_for(db, slot_ids):
    if not slot_ids:
        return {}
    out = {}
    for b in db.scalars(select(OfficeBooking).where(OfficeBooking.slot_id.in_(slot_ids), OfficeBooking.status != 'cancelled').order_by(OfficeBooking.id)):
        out.setdefault(b.slot_id, []).append(b)
    return out


def remind(db, t=None):
    """Worker pass for the current course: one reminder per booking within 24 hours of the start."""
    from . import automation
    from .ctx import course_id as cid
    t = t or now()
    n = 0
    rows = db.scalars(select(OfficeBooking).join(OfficeSlot, OfficeSlot.id == OfficeBooking.slot_id).where(
        OfficeSlot.course_id == cid(), OfficeSlot.active.is_(True), OfficeBooking.status == 'booked',
        OfficeSlot.starts_at > t, OfficeSlot.starts_at <= t + timedelta(hours=REMIND_HOURS)))
    for b in rows:
        s = b.slot
        where = s.place or ('online' if s.mode == 'online' else '')
        n += automation.notify(db, b.student, 'office_hour', f'oh_remind:{b.id}', f'Office hours {_dt(s.starts_at)}' + (f', {where}' if where else '') + '.',
                               '/office-hours', email_text=f'আপনার Office hour: **{_dt(s.starts_at)}**' + (f' ({where})' if where else '') + '।',
                               title='Office hours')
    return n


def _dt(d):
    from .web import fmt_dt
    return fmt_dt(d)


def _day(slot):
    from .web import tz
    return slot.starts_at.astimezone(tz()).date().isoformat()


def is_staff(db, user, course_id):
    return user.has('admin') or bool(db.scalar(select(CourseMember.id).where(CourseMember.user_id == user.id, CourseMember.course_id == course_id,
                                                                             CourseMember.role.in_(('faculty', 'ta')), CourseMember.active.is_(True))))
