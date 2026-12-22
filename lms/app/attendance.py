"""2.12.5 (Q-7): simple course attendance.

A teacher (or TA) opens a class session and records present / absent / late on a phone list where everyone starts as
present, so only the exceptions need a tap. Optionally the teacher shows a 4-digit code that students type within 10
minutes (it marks them present; a teacher's own mark is never overwritten; 5 wrong codes in 10 minutes block more tries).
The percentage counts present and late out of the sessions recorded for that student. The course's minimum percentage
(attendance.min_percent) is shown, never enforced: nothing is blocked automatically."""
import secrets
from datetime import timedelta

from sqlalchemy import func, select

from . import settings
from .models import AttendanceMark, AuditLog, ClassSession, User, now

STATUSES = (('present', 'Present'), ('late', 'Late'), ('absent', 'Absent'))
CODE_MINUTES = 10
MAX_WRONG = 5


def min_percent(db):
    try:
        v = (settings.get(db, 'attendance') or {}).get('min_percent')
        return None if v in (None, '') else max(0, min(100, int(v)))
    except (TypeError, ValueError):
        return None


def sessions(db, course_id):
    return list(db.scalars(select(ClassSession).where(ClassSession.course_id == course_id).order_by(ClassSession.starts_at.desc())))


def marks_for(db, session_id):
    return {m.student_id: m for m in db.scalars(select(AttendanceMark).where(AttendanceMark.session_id == session_id))}


def save(db, actor, session, statuses):
    """statuses: {student id: present|late|absent}. Upserts; returns how many changed."""
    have = marks_for(db, session.id)
    n = 0
    for sid, st in statuses.items():
        if st not in dict(STATUSES):
            continue
        m = have.get(sid)
        if m is None:
            db.add(AttendanceMark(session_id=session.id, student_id=sid, status=st, source='teacher', marked_by=actor.id, marked_at=now()))
            n += 1
        elif m.status != st or m.source != 'teacher':
            m.status, m.source, m.marked_by, m.marked_at = st, 'teacher', actor.id, now()
            n += 1
    session.taken = True
    return n


def new_code(session):
    session.code = f'{secrets.randbelow(10000):04d}'
    session.code_expires_at = now() + timedelta(minutes=CODE_MINUTES)
    return session.code


def wrong_recently(db, user):
    return db.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.actor_id == user.id, AuditLog.action == 'attendance_code_wrong',
                                                                      AuditLog.at > now() - timedelta(minutes=CODE_MINUTES))) or 0


def use_code(db, user, course_id, code):
    """The session the code opens, marking the student present; None for a wrong or expired code."""
    code = (code or '').strip()
    if len(code) != 4 or not code.isdigit():
        return None
    s = db.scalar(select(ClassSession).where(ClassSession.course_id == course_id, ClassSession.code == code,
                                             ClassSession.code_expires_at > now()).order_by(ClassSession.id.desc()).limit(1))
    if s is None:
        return None
    m = db.scalar(select(AttendanceMark).where(AttendanceMark.session_id == s.id, AttendanceMark.student_id == user.id))
    if m is None:
        db.add(AttendanceMark(session_id=s.id, student_id=user.id, status='present', source='code', marked_at=now()))
    s.taken = True
    return s


def summary(db, course_id, student_ids=None):
    """{student id: {'present', 'late', 'absent', 'recorded', 'percent'}} over the course's recorded sessions."""
    q = select(AttendanceMark.student_id, AttendanceMark.status, func.count()).join(ClassSession, ClassSession.id == AttendanceMark.session_id).where(
        ClassSession.course_id == course_id).group_by(AttendanceMark.student_id, AttendanceMark.status)
    if student_ids is not None:
        q = q.where(AttendanceMark.student_id.in_(student_ids or [-1]))
    out = {}
    for sid, st, n in db.execute(q):
        d = out.setdefault(sid, {'present': 0, 'late': 0, 'absent': 0})
        d[st] = d.get(st, 0) + n
    for d in out.values():
        d['recorded'] = d['present'] + d['late'] + d['absent']
        d['percent'] = round(100 * (d['present'] + d['late']) / d['recorded']) if d['recorded'] else None
    return out


def my_record(db, user, course_id):
    rows = db.execute(select(ClassSession, AttendanceMark).outerjoin(AttendanceMark, (AttendanceMark.session_id == ClassSession.id)
                                                                     & (AttendanceMark.student_id == user.id))
                      .where(ClassSession.course_id == course_id, ClassSession.taken.is_(True)).order_by(ClassSession.starts_at.desc())).all()
    return [(s, m) for s, m in rows]
