"""2.12.3 (Q-3): office-hour booking: no double booking, cancel frees the place, the day's list with notes, no-shows,
reminders and calendar entries for both sides."""
import threading
from datetime import timedelta

from sqlalchemy import select

from app import calfeed, ctx, officehours as OH
from app.db import SessionLocal
from app.models import AuditLog, Notification, OfficeBooking, OfficeSlot, User, now
from app.web import tz
from conftest import make_user


def _slot(db, staff, hours=30, capacity=1, **kw):
    s = OfficeSlot(course_id=1, staff_id=staff.id, starts_at=now() + timedelta(hours=hours), minutes=15, capacity=capacity, place='Room 301', **kw)
    db.add(s)
    db.commit()
    return s


def test_teacher_publishes_slots_students_book_and_cancel(content, login):
    stu = make_user(content, 'stu')
    teach = make_user(content, 'teach', role='faculty')
    te = login('teach')
    day = (now() + timedelta(days=2)).astimezone(tz()).date().isoformat()
    te.post('/teacher/office-hours', {'on': day, 'at': '15:00', 'minutes': '15', 'count': '3', 'mode': 'in_person', 'place': 'Room 301', 'capacity': '1'})
    slots = list(content.scalars(select(OfficeSlot).order_by(OfficeSlot.starts_at)))
    assert len(slots) == 3 and (slots[1].starts_at - slots[0].starts_at) == timedelta(minutes=15)
    s = login('stu')
    assert 'Book a meeting with your teacher' in s.get('/student').text
    s.post(f'/office-hours/{slots[0].id}/book', {'note': 'Gate 1 problem statement'})
    b = content.scalar(select(OfficeBooking))
    assert b.status == 'booked' and b.note == 'Gate 1 problem statement'
    assert content.scalar(select(Notification).where(Notification.user_id == teach.id, Notification.kind == 'office_hour'))
    page = te.get(f'/teacher/office-hours?day={day}').text
    assert 'Stu' in page and 'Gate 1 problem statement' in page                                              # AC3: the day's list
    assert 'Meeting with Teach' in s.get('/student').text                                                    # in To-do
    s.post(f'/office-hours/booking/{b.id}/cancel')
    content.expire_all()
    assert content.get(OfficeBooking, b.id).status == 'cancelled'                                           # AC2: freed
    make_user(content, 'stu2')
    login('stu2').post(f'/office-hours/{slots[0].id}/book')
    assert OH.taken(content, slots[0].id) == 1
    assert {a for a in content.scalars(select(AuditLog.action))} >= {'office_slots_add', 'office_book', 'office_cancel'}


def test_full_slot_and_cutoff(content, login):
    make_user(content, 'a')
    make_user(content, 'b')
    teach = make_user(content, 'teach', role='faculty')
    full = _slot(content, teach)
    late = _slot(content, teach, hours=1)                                                                    # cut-off is 2 hours
    login('a').post(f'/office-hours/{full.id}/book')
    r = login('b').post(f'/office-hours/{full.id}/book', follow_redirects=True)
    assert 'just taken' in r.text and OH.taken(content, full.id) == 1
    r = login('b').post(f'/office-hours/{late.id}/book', follow_redirects=True)
    assert 'Bookings close 2 hour' in r.text and OH.taken(content, late.id) == 0


def _book_worker(uid, slot_id, results, barrier):
    s = SessionLocal()
    try:
        with ctx.using(1):
            u = s.get(User, uid)
            barrier.wait()
            try:
                OH.book(s, u, slot_id, 1)
                s.commit()
                results.append('ok')
            except OH.BookingError:
                s.rollback()
                results.append('taken')
    finally:
        s.close()


def test_two_students_cannot_book_the_same_one_person_slot(content):
    teach = make_user(content, 'teach', role='faculty')
    ids = [make_user(content, f's{i}').id for i in range(8)]
    slot = _slot(content, teach)
    results, barrier = [], threading.Barrier(len(ids))
    threads = [threading.Thread(target=_book_worker, args=(uid, slot.id, results, barrier)) for uid in ids]
    for th in threads:
        th.start()
    for th in threads:
        th.join(timeout=60)
    assert results.count('ok') == 1 and results.count('taken') == 7                                        # AC1
    assert OH.taken(content, slot.id) == 1


def test_no_show_reminder_calendar_and_removal(content, login):
    stu = make_user(content, 'stu')
    teach = make_user(content, 'teach', role='faculty')
    slot = _slot(content, teach, hours=20)
    s = login('stu')
    s.post(f'/office-hours/{slot.id}/book')
    b = content.scalar(select(OfficeBooking))
    with ctx.using(1):
        assert OH.remind(content) == 1 and OH.remind(content) == 0                                          # once
        content.commit()
        ev = [e for e in calfeed.events(content, stu) if e['kind'] == 'office']
        ev_t = [e for e in calfeed.events(content, teach) if e['kind'] == 'office']
    assert len(ev) == 1 and ev[0]['start'] == slot.starts_at and len(ev_t) == 1                             # both calendars
    te = login('teach')
    te.post(f'/teacher/office-hours/booking/{b.id}/mark', {'status': 'no_show'})
    content.expire_all()
    assert content.get(OfficeBooking, b.id).status == 'no_show'                                            # AC4
    slot2 = _slot(content, teach, hours=40)
    s.post(f'/office-hours/{slot2.id}/book')
    te.post(f'/teacher/office-hours/{slot2.id}/remove')
    content.expire_all()
    b2 = content.scalar(select(OfficeBooking).where(OfficeBooking.slot_id == slot2.id))
    assert b2.status == 'cancelled' and content.scalar(select(Notification).where(Notification.key == f'oh_slot_cancel:{b2.id}'))
    make_user(content, 'helper', role='ta')
    assert login('helper').post('/teacher/office-hours', {'on': '2030-01-01', 'at': '10:00'}).status_code == 403
