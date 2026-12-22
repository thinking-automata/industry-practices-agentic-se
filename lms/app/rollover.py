"""New-term rollover of one course (2.0): write a read-only ZIP of the finished offering, then start the course again
in a new term as a new offering (clone) and archive the old one. Nothing is deleted: the old offering stays readable
for its students and teachers (released results, files, feedback) and its students are not carried over.

The ZIP holds the grade spreadsheet and grade book, every quiz's results and scripts, every task's submissions
(with their files), feedback, announcements, the people list and the audit log of that course.
"""
import csv
import io
import os
import re
import zipfile

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import config, courses, ctx, exports, grades, policy
from .models import (Announcement, Archive, Attempt, AuditLog, Course, CourseMember, Feedback, Quiz, Submission, Task, Term, User,
                     now)
from .security import audit


def _csv(rows):
    buf = io.StringIO()
    w = exports.SafeWriter(buf)
    for r in rows:
        w.writerow(r)
    return buf.getvalue()


def build_archive(db: Session, label):
    with ctx.using(ctx.course_id()):
        return _build_archive(db, label, ctx.course_id())


def _build_archive(db: Session, label, cid):
    os.makedirs(config.ARCHIVE_DIR, exist_ok=True)
    safe = re.sub(r'[^A-Za-z0-9._-]+', '-', label).strip('-') or 'semester'
    path = os.path.join(config.ARCHIVE_DIR, f'{safe}-{now().strftime("%Y%m%d-%H%M%S")}.zip')
    counts = {}
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as z:
        root = f'agentic-se-{safe}'
        z.writestr(f'{root}/README.txt', f'Archive of semester {label}, made {now().isoformat()}. Read-only record: grades, scripts, submissions.\n')
        z.writestr(f'{root}/grades.xlsx', grades.xlsx(db))
        z.writestr(f'{root}/gradebook.csv', exports.gradebook_csv(db))
        users = list(db.scalars(select(User).where(User.id.in_(select(CourseMember.user_id).where(CourseMember.course_id == cid))).order_by(User.id)))
        z.writestr(f'{root}/people.csv', _csv([['username', 'email', 'name', 'student_id', 'roles', 'team', 'section', 'active', 'preview', 'last_login']]
                                              + [[u.username, u.email, u.full_name, u.student_id, ','.join(u.roles), u.team, u.section, u.active,
                                                  u.is_preview, u.last_login_at] for u in users]))
        quizzes = list(db.scalars(select(Quiz).where(Quiz.course_id == cid).order_by(Quiz.key)))
        for q in quizzes:
            if db.scalar(select(Attempt.id).where(Attempt.quiz_id == q.id).limit(1)):
                z.writestr(f'{root}/quizzes/{exports.slug(q.key)}.zip', exports.quiz_zip(db, q))
        tasks = list(db.scalars(select(Task).where(Task.course_id == cid).order_by(Task.id)))
        for t in tasks:
            z.writestr(f'{root}/tasks/task-{t.id}-{exports.slug(t.title)}.zip', exports.task_zip(db, t))
        fb = list(db.scalars(select(Feedback).where(Feedback.course_id == cid).order_by(Feedback.id)))
        z.writestr(f'{root}/feedback.csv', _csv([['student', 'author', 'week', 'at', 'text']] + [
            [db.get(User, f.student_id).username, f.author.username if f.author else '', f.week, f.created_at, f.text] for f in fb]))
        ann = list(db.scalars(select(Announcement).where(Announcement.course_id == cid).order_by(Announcement.id)))
        z.writestr(f'{root}/announcements.csv', _csv([['at', 'title', 'target', 'team', 'body']] + [[a.created_at, a.title, a.target, a.target_team, a.body] for a in ann]))
        from . import convos as _convos                   # 2.12.0 (Q-1): private messages are kept with the course record
        z.writestr(f'{root}/messages.csv', _csv(_convos.archive_rows(db, cid)))
        logs = list(db.scalars(select(AuditLog).where(AuditLog.course_id == cid).order_by(AuditLog.id)))
        z.writestr(f'{root}/audit.csv', _csv([['at', 'actor', 'action', 'target', 'detail', 'ip']] + [
            [x.at, x.actor.username if x.actor else '', x.action, x.target, x.detail, x.ip] for x in logs]))
        counts = {'attempts': db.query(Attempt).join(Quiz, Quiz.id == Attempt.quiz_id).filter(Quiz.course_id == cid).count(),
                  'submissions': db.query(Submission).join(Task, Task.id == Submission.task_id).filter(Task.course_id == cid).count(), 'tasks': len(tasks),
                  'quizzes': len(quizzes), 'students': sum(1 for u in users if u.is_student and not u.is_preview)}
    with zipfile.ZipFile(path) as z:          # check the archive before anything is deleted
        if z.testzip() is not None:
            raise RuntimeError('the archive did not verify')
    os.chmod(path, 0o440)
    return path, counts


def rollover(db: Session, request, actor, new_label):
    """Archive the current course offering and start it again in term `new_label` (created if new). Returns (archive, new course)."""
    old = db.get(Course, ctx.course_id())
    old_label = old.term.name
    path, counts = build_archive(db, old_label)
    arch = Archive(label=f'{old.code} {old_label}', created_by=actor.id, path=path, size=os.path.getsize(path), counts=counts,
                   course_id=old.id)
    db.add(arch)
    db.flush()
    term = courses.term_by_name(db, new_label)
    if not term:
        pos = (db.query(Term.position).order_by(Term.position.desc()).first() or (0,))[0] or 0
        term = Term(name=new_label.strip()[:60], position=pos + 1)
        db.add(term)
        db.flush()
    new = courses.clone(db, old, term, take_sync=True)
    new.status = 'active'
    s = dict(new.settings or {})
    for k in ('semester', 'weeks'):
        s.pop(k, None)
    s['digest'] = dict(s.get('digest') or {}, last_sent=None)
    new.settings = s
    old.status = 'archived'
    policy.clear()
    audit(db, request, actor, 'rollover', f'archive:{arch.id}', old=old_label, new=new_label, counts=counts, old_course=old.id,
          new_course=new.id)
    db.commit()
    return arch, new
