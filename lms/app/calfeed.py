"""2.11.9 (QW-9): one personal calendar feed (iCalendar, RFC 5545) for Google Calendar, Apple Calendar and Outlook.

The secret URL is /calendar/<user id>-<HMAC>.ics; the HMAC covers the user and users.calendar_version, so "Reset the link"
(raise the version) turns the old URL into a 404 at once. Contents: the person's own deadlines, quiz windows, reflections,
peer feedback and team meetings from the personal timeline, plus, for teaching staff, the assignment deadlines and graded
quiz windows of the courses they teach. Nobody else's data; courses of archived or past terms are left out.
"""
import hashlib
import hmac
from datetime import timedelta

from sqlalchemy import func, select

from . import config, timeline
from .models import Course, CourseMember, Quiz, Task, User, now

KIND = {'assignment': 'Due', 'quiz': 'Quiz', 'reflection': 'Due', 'feedback': 'Peer feedback closes', 'meeting': 'Team meeting',
        'team': 'Team'}


def _mac(user):
    key = (config.SECRET_KEY or 'dev-only').encode()
    return hmac.new(key, f'calendar:{user.id}:{user.calendar_version}'.encode(), hashlib.sha256).hexdigest()[:32]


def token(user):
    return f'{user.id}-{_mac(user)}'


def url(user):
    return f'{config.SITE_URL.rstrip("/")}/calendar/{token(user)}.ics'


def find(db, tok):
    uid, _, mac = (tok or '').partition('-')
    if not uid.isdigit() or len(mac) != 32:
        return None
    u = db.get(User, int(uid))
    if u is None or not u.active or not hmac.compare_digest(mac, _mac(u)):
        return None
    return u


def _live(c):
    """A course whose dates still matter: not archived, not in an archived or past term."""
    return c.status != 'archived' and not c.read_only() and not (c.term and c.term.archived)


def events(db, user):
    out, t = [], now()
    since = t - timedelta(days=60)
    live = {c.id for c in db.scalars(select(Course).where(Course.id.in_(
        select(CourseMember.course_id).where(CourseMember.user_id == user.id, CourseMember.active.is_(True))))) if _live(c)}
    for i in timeline.items(db, user):
        if i['cid'] in live and i['when'] and i['when'] >= since:
            out.append(dict(i, label=KIND.get(i['kind'], 'Due')))
    staff = [m.course_id for m in db.scalars(select(CourseMember).where(CourseMember.user_id == user.id, CourseMember.active.is_(True),
                                                                          CourseMember.role.in_(('faculty', 'ta'))))]
    for c in db.scalars(select(Course).where(Course.id.in_(staff or [-1]))):
        if not _live(c):
            continue
        for x in db.scalars(select(Task).where(Task.course_id == c.id, Task.active.is_(True), Task.due_at.is_not(None), Task.due_at >= since)):
            out.append({'when': x.due_at, 'kind': 'assignment', 'label': 'Due', 'title': x.title, 'url': f'/teacher/task/{x.id}',
                        'course': c.code, 'cid': c.id, 'staff': True})
        for q in db.scalars(select(Quiz).where(Quiz.course_id == c.id, Quiz.kind == 'graded', Quiz.present.is_(True),
                                               Quiz.closes_at.is_not(None), Quiz.closes_at >= since)):
            out.append({'when': q.closes_at, 'start': q.opens_at, 'kind': 'quiz', 'label': 'Quiz', 'title': q.title + ' (graded)',
                        'url': f'/teacher/quiz/{q.id}', 'course': c.code, 'cid': c.id, 'staff': True})
    from .models import OfficeBooking, OfficeSlot              # 2.12.3 (Q-3): office hours in both calendars
    for b in db.scalars(select(OfficeBooking).join(OfficeSlot, OfficeSlot.id == OfficeBooking.slot_id).where(
            OfficeBooking.student_id == user.id, OfficeBooking.status == 'booked', OfficeSlot.active.is_(True),
            OfficeSlot.course_id.in_(live or [-1]), OfficeSlot.starts_at >= since)):
        s = b.slot
        out.append({'when': s.starts_at + timedelta(minutes=s.minutes), 'start': s.starts_at, 'kind': 'office', 'label': 'Office hours',
                    'title': 'Office hours' + (f' with {s.staff.full_name}' if s.staff else '') + (f' ({s.place})' if s.place else ''),
                    'url': f'/office-hours#b{b.id}', 'course': db.get(Course, s.course_id).code, 'cid': s.course_id})
    for s in db.scalars(select(OfficeSlot).where(OfficeSlot.staff_id == user.id, OfficeSlot.active.is_(True), OfficeSlot.starts_at >= since)):
        n = db.scalar(select(func.count()).select_from(OfficeBooking).where(OfficeBooking.slot_id == s.id, OfficeBooking.status == 'booked'))
        if n:
            out.append({'when': s.starts_at + timedelta(minutes=s.minutes), 'start': s.starts_at, 'kind': 'office', 'label': 'Office hours',
                        'title': f'Office hours: {n} booked' + (f' ({s.place})' if s.place else ''), 'url': f'/teacher/office-hours#s{s.id}',
                        'course': db.get(Course, s.course_id).code, 'cid': s.course_id, 'staff': True})
    seen, uniq = set(), []
    for e in sorted(out, key=lambda e: e['when']):
        k = (e['url'], e['when'])
        if k not in seen:
            seen.add(k)
            uniq.append(e)
    return uniq


def _esc(s):
    return str(s).replace('\\', '\\\\').replace(';', '\\;').replace(',', '\\,').replace('\r', '').replace('\n', '\\n')


def _fold(line):
    """RFC 5545 3.1: lines of at most 75 octets, continued with CRLF + one space; never split a UTF-8 character."""
    b, out = line.encode('utf-8'), []
    while len(b) > 75:
        cut = 75 if not out else 74
        while (b[cut] & 0xC0) == 0x80:
            cut -= 1
        out.append(b[:cut].decode('utf-8'))
        b = b[cut:]
    out.append(b.decode('utf-8'))
    return '\r\n '.join(out)


def _dt(d):
    return d.astimezone(__import__('datetime').timezone.utc).strftime('%Y%m%dT%H%M%SZ')


def ics(db, user):
    site = config.SITE_URL.rstrip('/')
    host = site.split('//', 1)[-1].split('/', 1)[0]
    stamp = _dt(now())
    lines = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//Orangebd//Orangebd LMS//EN', 'CALSCALE:GREGORIAN', 'METHOD:PUBLISH',
             f'X-WR-CALNAME:{_esc("Orangebd LMS · " + (user.full_name or user.username))}', 'X-WR-TIMEZONE:Asia/Dhaka',
             'REFRESH-INTERVAL;VALUE=DURATION:PT1H', 'X-PUBLISHED-TTL:PT1H']
    for e in events(db, user):
        end = e['when']
        if e['kind'] == 'meeting':
            start, end = e['when'], e['when'] + timedelta(minutes=e.get('minutes') or 60)
        elif e.get('start') and e['start'] < end:
            start = e['start']                                          # a quiz window: open until it closes
        else:
            start = end - timedelta(minutes=30)                         # a deadline: shown as the half hour before it
        uid = hashlib.sha1(f'{user.id}|{e["url"]}|{e["kind"]}'.encode()).hexdigest()[:20]
        summary = f'{e["label"]}: {e["title"]} ({e["course"]})'
        desc = f'{e["course"]} · {site}{e["url"]}'
        lines += ['BEGIN:VEVENT', f'UID:{uid}@{host}', f'DTSTAMP:{stamp}', f'DTSTART:{_dt(start)}', f'DTEND:{_dt(end)}',
                  f'SUMMARY:{_esc(summary)}', f'DESCRIPTION:{_esc(desc)}', f'URL:{site}{e["url"]}', 'TRANSP:TRANSPARENT', 'END:VEVENT']
    lines.append('END:VCALENDAR')
    return '\r\n'.join(_fold(x) for x in lines) + '\r\n'
