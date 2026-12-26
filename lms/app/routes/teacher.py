"""Teacher portal (roles admin and faculty)."""
import csv
import io
import re

from fastapi import APIRouter, Depends, Form, HTTPException, Request, UploadFile, File
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from .. import config, exports, logic, quizfmt, settings, tasks as ai_tasks
from .. import batch as _batch, policy
from ..db import get_db
from ..models import AuditLog, Attempt, Course, CourseMember, AttemptGrant, Feedback, Quiz, Submission, Task, User, now
from ..security import audit, csrf_protect, email_allowed, flash, hash_password, random_password, require_admin, require_staff
from ..sync import sync as run_sync
from ..web import parse_local, render
from ..ctx import course_id as cid
from ..scope import scoped
from .. import discussions as _disc, teams as _teams

router = APIRouter(prefix='/teacher', dependencies=[Depends(csrf_protect)])
USERNAME = re.compile(r'[a-z0-9][a-z0-9._-]{2,59}')
EMAIL = re.compile(r'[^@\s]+@[^@\s]+\.[^@\s]+')


def back(url, request=None, msg=None, kind='ok'):
    if request is not None and msg:
        flash(request, msg, kind)
    return RedirectResponse(url, status_code=303)


def students(db, active_only=False, class_only=False):
    """class_only: leave out staff preview records (for statistics, grade books, digests)."""
    q = select(User).where(User.class_member() if class_only else User.with_role('student'))
    if active_only:
        q = q.where(User.active.is_(True))
    return list(db.scalars(q.order_by(User.student_id, User.username)))


def find_student(db, ident):
    ident = (ident or '').strip()
    if not ident:
        return None
    return db.scalar(select(User).where(User.with_role('student'), or_(func.lower(User.username) == ident.lower(), User.student_id == ident)))


def attachment(data, filename, ctype):
    return Response(data, media_type=ctype, headers={'Content-Disposition': f'attachment; filename="{filename}"'})


# ---------------- dashboard ----------------

def _class_overview(db):
    studs = students(db, active_only=True, class_only=True)
    quizzes = list(db.scalars(select(Quiz).where(Quiz.course_id == cid(), Quiz.present.is_(True)).order_by(Quiz.week, Quiz.kind, Quiz.set_no)))
    weeks = sorted({q.week for q in quizzes} | {t.week for t in db.scalars(select(Task).where(Task.course_id == cid(), Task.active.is_(True))) if t.week})
    stats = [(q, logic.quiz_state(q), logic.quiz_stats(db, q)) for q in quizzes if q.kind == 'graded']
    return dict(students=studs, prog=logic.progress(db, studs), weeks=weeks, stats=stats, n_students=len(studs),
                open_quizzes=[q for q in quizzes if logic.quiz_state(q) == 'open'])


@router.get('/overview')
def class_overview(request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    """2.11.6 (QW-6): the graded-quiz table and the week-by-week class grid, moved off the dashboard."""
    return render(request, 'teacher/overview.html', user=user, **_class_overview(db))


@router.get('')
def dashboard(request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    studs = students(db, active_only=True, class_only=True)
    quizzes = list(db.scalars(select(Quiz).where(Quiz.course_id == cid(), Quiz.present.is_(True)).order_by(Quiz.week, Quiz.kind, Quiz.set_no)))
    pending_attempts = db.scalar(select(func.count()).select_from(Attempt).join(User, User.id == Attempt.user_id).join(Quiz, Quiz.id == Attempt.quiz_id)
                                 .where(Quiz.course_id == cid(), Attempt.needs_grading.is_(True), Attempt.status == 'submitted', User.is_preview.is_(False)))
    pending_subs = db.scalar(select(func.count()).select_from(Submission).join(User, User.id == Submission.user_id).join(Task, Task.id == Submission.task_id)
                             .where(Task.course_id == cid(), Submission.graded_at.is_(None), logic.awaiting_marking(), User.is_preview.is_(False)))
    course_ = db.get(Course, cid())
    cs = (course_.settings or {}) if course_ else {}
    done_ = set((cs.get('start_here_done') or {}).get(str(user.id), []))
    if course_ and course_.term and course_.term.start:
        done_.add('term_dates')
    start_here = [i for i in (cs.get('start_here') or []) if i.get('id') not in done_] if user.is_staff else []
    no_dates = bool(course_ and course_.term and not course_.term.start)
    return render(request, 'teacher/dashboard.html', user=user,
                  start_here=start_here, no_term_dates=no_dates,
                  pending_attempts=pending_attempts, pending_subs=pending_subs,
                  n_students=len(studs), open_quizzes=[q for q in quizzes if logic.quiz_state(q) == 'open'],
                  questions=_disc.unanswered_count(db) if policy.feature('discussions') else 0,
                  no_team=len(_teams.classmates_without_team(db)) if policy.feature('teams') else 0, attention=_attention(db),
                  week=_teaching_week(db), greet=_greeting(user), team_counts=_teams.overview_counts(db) if policy.feature('teams') else None)


def _greeting(user):
    from ..web import tz
    h = now().astimezone(tz()).hour
    return ('Good morning' if h < 12 else 'Good afternoon' if h < 17 else 'Good evening') + ', ' + user.full_name


def _teaching_week(db):
    """2.3: what falls due in this course over the next 7 days (deadlines, quiz windows, reflections, peer feedback, team deadline)."""
    from datetime import timedelta
    from .. import forms as _F, peer as _peer
    t, end = now(), now() + timedelta(days=7)
    out = []
    for x in db.scalars(select(Task).where(Task.course_id == cid(), Task.active.is_(True), Task.due_at >= t, Task.due_at <= end)):
        out.append((x.due_at, f'Assignment due: {x.title}', f'/teacher/task/{x.id}'))
    for q in db.scalars(select(Quiz).where(Quiz.course_id == cid(), Quiz.present.is_(True), Quiz.closes_at >= t, Quiz.closes_at <= end)):
        out.append((q.closes_at, f'Quiz closes: {q.title}', f'/teacher/quiz/{q.id}'))
    if policy.feature('reflections') or policy.feature('templates'):
        for tp in _F.templates_for(db):
            for w in _F.open_weeks(tp) or []:
                d = _F.due_of(tp, w)
                if d and t <= d <= end:
                    out.append((d, f'Due: {tp.title}' + (f' (week {w})' if w else ''), f'/teacher/forms/{tp.id}?week={w}'))
    if policy.feature('peer_feedback'):
        for f in _peer.forms(db):
            if f.closes_at and t <= f.closes_at <= end:
                out.append((f.closes_at, f'Peer feedback closes: {f.title}', f'/teacher/feedback-forms/{f.id}'))
    if policy.feature('teams'):
        d = _teams.deadline(_teams.rules(db))
        if d and t <= d <= end:
            out.append((d, 'Team formation closes', '/teacher/teams'))
    out.sort(key=lambda x: x[0])
    return out[:10]


def _attention(db):
    """Exceptions only (teacher by exception): each with a count, a plain explanation and a link to the filtered list."""
    from .. import forms as _F, peer as _peer
    from ..models import Meeting
    out = []
    from .. import replies as _R                                    # 2.11 (QW-2): student replies waiting for an answer
    n_rep = len(_R.unanswered(db, cid()))
    from .. import convos as _C                                     # 2.12.0 (Q-1): private questions waiting, same queue
    n_rep += len(_C.queue(db, cid(), 'open'))
    if n_rep:
        out.append((n_rep, 'student message' + (' waits' if n_rep == 1 else 's wait') + ' for your answer', '/teacher/messages', 'Answer'))
    from .. import checkins as _CK                                  # 2.12.8 (Q-10): only when the course names check-ins
    for u, wk in _CK.struggling(db, cid()):
        out.append((1, f'{u.full_name} answered "very bad" in the weekly check-in two weeks running (week {wk})', f'/teacher/student/{u.id}', 'Open'))
    risk = logic.at_risk(db, [s for s in students(db, active_only=True, class_only=True)], now())   # 2.11 (QW-1)
    if risk:
        out.append((len(risk), 'student' + ('' if len(risk) == 1 else 's') + ' may need help (missing work, low quiz scores or no login)',
                    '/teacher/message?group=risk', 'Message these students'))
    if policy.feature('teams'):
        c = _teams.overview_counts(db)
        r = _teams.rules(db)
        if c['incomplete']:
            out.append((c['incomplete'], f'team{"s" if c["incomplete"] != 1 else ""} below the minimum of {r["min_size"]}', '/teacher/teams?show=incomplete#teams', 'Review teams'))
    if policy.feature('reflections') or policy.feature('templates'):
        for t in _F.templates_for(db):
            wk = max(_F.open_weeks(t) or [-1])
            if wk < 0:
                continue
            due = _F.due_of(t, wk)
            if due and due < now():
                _, st = _F.completion(db, t, wk)
                if st['none'] + st['draft']:
                    out.append((st['none'] + st['draft'], (f'{"team has" if t.owner == "team" else "student has"} not submitted "{t.title}"' if st['none'] + st['draft'] == 1 else f'{"teams have" if t.owner == "team" else "students have"} not submitted "{t.title}"') + (f' for week {wk}' if wk else '') + ' (due date passed)',
                                f'/teacher/forms/{t.id}?week={wk}&show=none', 'See who'))
        n = _F.awaiting_feedback(db)
        if n:
            out.append((n, ('submitted reflection or document waits' if n == 1 else 'submitted reflections or documents wait') + ' for your feedback', '/teacher/forms', 'Give feedback'))
    if policy.feature('peer_feedback'):
        for f in _peer.forms(db):
            if f.closes_at and f.closes_at < now() and not f.released:
                c = _peer.completion(db, f)
                if c['missing']:
                    out.append((len(c['missing']), ('student' if len(c['missing']) == 1 else 'students') + f' did not finish "{f.title}" before it closed', f'/teacher/feedback-forms/{f.id}', 'See who'))
    if policy.feature('meetings'):
        n = db.scalar(select(func.count()).select_from(Meeting).where(Meeting.course_id == cid(), Meeting.status == 'held', Meeting.minutes_status != 'submitted',
                                                                       Meeting.starts_at < now() - __import__('datetime').timedelta(days=3)))
        if n:
            out.append((n, ('team meeting held over 3 days ago still has no submitted minutes' if n == 1 else 'team meetings held over 3 days ago still have no submitted minutes'), '/teacher/meetings', 'See teams'))
    return out


@router.get('/grading')
def grading(request: Request, group: str = '', show: str = 'all', user=Depends(require_staff), db: Session = Depends(get_db)):
    atts = list(db.scalars(select(Attempt).join(Quiz, Quiz.id == Attempt.quiz_id)
                           .where(Quiz.course_id == cid(), Attempt.needs_grading.is_(True), Attempt.status == 'submitted').order_by(Attempt.submitted_at)))
    subs = list(db.scalars(select(Submission).join(Task, Task.id == Submission.task_id)
                           .where(Task.course_id == cid(), Submission.graded_at.is_(None), logic.awaiting_marking()).order_by(Submission.submitted_at)))
    # 2.4: a teaching assistant starts with their own tutorial group; provisional marks wait for faculty approval
    from ..models import CourseMember as _CM
    ta = db.scalar(select(_CM).where(_CM.course_id == cid(), _CM.user_id == user.id, _CM.role == 'ta')) if not user.is_staff else None
    mine = ta.section if ta and ta.section else None
    groups = sorted({x for x in db.scalars(select(_CM.section).where(_CM.course_id == cid(), _CM.role == 'student', _CM.section.is_not(None)))})
    group = group if group in groups or group == 'all' else (mine or 'all')
    if group != 'all':
        subs = [s for s in subs if s.user.section == group]
    to_approve = [s for s in subs if s.prov_grade is not None] if user.is_staff else []
    # 2.13.1 (staff F6): what needs attention first: not marked (late first), then provisional; a filter by state
    subs.sort(key=lambda s: (s.prov_grade is not None, not s.is_late, s.submitted_at or now()))
    counts = {'all': len(subs), 'unmarked': sum(1 for s in subs if s.prov_grade is None), 'late': sum(1 for s in subs if s.is_late),
              'provisional': sum(1 for s in subs if s.prov_grade is not None)}
    show = show if show in counts else 'all'
    shown = [s for s in subs if show == 'all' or (show == 'unmarked' and s.prov_grade is None) or (show == 'late' and s.is_late)
             or (show == 'provisional' and s.prov_grade is not None)]
    markers = sorted({(s.prov_user.id, s.prov_user.full_name) for s in to_approve if s.prov_user}, key=lambda m: m[1])
    return render(request, 'teacher/grading.html', user=user, atts=atts, subs=shown, counts=counts, show=show, group=group, groups=groups, mine=mine,
                  to_approve=to_approve, markers=markers, is_ta=not user.is_staff)


@router.post('/grading/release')
async def grading_release(request: Request, marker: str = Form(''), user=Depends(require_staff), db: Session = Depends(get_db)):
    """2.13.1 (staff F2): release provisional marks in one step: the ticked ones, or all from one marker. Faculty only; each
    release is audited and the student is told in the LMS, exactly as when one mark is approved on its own page."""
    if not user.is_staff:
        raise HTTPException(403)
    form = await request.form()
    ids = {int(x) for x in form.getlist('sid') if str(x).isdigit()}
    q = select(Submission).join(Task, Task.id == Submission.task_id).where(Task.course_id == cid(), Submission.graded_at.is_(None),
                                                                          Submission.prov_grade.is_not(None), logic.awaiting_marking())
    if marker.isdigit():
        q = q.where(Submission.prov_by == int(marker))
    elif ids:
        q = q.where(Submission.id.in_(ids))
    else:
        flash(request, 'Tick the marks to release, or choose a marker.', 'error')
        return RedirectResponse('/teacher/grading', status_code=303)
    from .. import automation as _auto
    n = 0
    for s in db.scalars(q):
        if s.user_id == user.id:
            continue
        s.grade, s.feedback = s.prov_grade, s.prov_feedback or s.feedback
        s.graded_by, s.graded_at = user.id, now()
        audit(db, request, user, 'submission_grade', f'submission:{s.id}', student=s.user.username, task=s.task_id, before=None, after=s.grade,
              approved_provisional=True, bulk=True)
        _auto.notify(db, s.user, 'notice', f'grade:{s.id}:{s.grade}', f'Your mark for {s.task.title} is released: {s.grade:g} / {s.task.max_points:g}.',
                     f'/student/task/{s.task_id}', email=False)
        n += 1
    db.commit()
    flash(request, f'{n} provisional mark{"s" if n != 1 else ""} approved and released.' if n else 'No provisional mark was released.', 'ok' if n else 'error')
    return RedirectResponse('/teacher/grading', status_code=303)


# ---------------- students ----------------

@router.get('/students')
def students_page(request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    pending = list(db.scalars(select(User).where(User.approval == 'pending', User.with_role('student')).order_by(User.created_at)))
    removed = list(db.scalars(select(User).join(CourseMember, CourseMember.user_id == User.id).where(
        CourseMember.course_id == cid(), CourseMember.role == 'student', CourseMember.active.is_(False)).order_by(User.full_name)))
    return render(request, 'teacher/students.html', user=user, students=[s for s in students(db) if s.approval != 'pending'], pending=pending,
                  removed=removed, course=db.get(Course, cid()))


def check_new_user(db, username, email, student_id, full_name, role='student'):
    from .. import courses as _courses, mailer
    from ..models import Course
    course = db.get(Course, cid())
    demo = bool(course and course.demo_env_id)
    found = _courses.user_by_email(db, email) or _courses.user_by_email(db, username)
    if found and (found.demo_env_id or None) != (course.demo_env_id if course else None):
        return 'demo accounts and real accounts cannot be mixed in one course'
    # 2.16.0: a demo course takes only addresses at the reserved demo domain (and real courses never do)
    if demo and not found:
        if not username.lower().endswith(mailer.DEMO_DOMAIN):
            return f'a demo course takes only addresses at {mailer.DEMO_DOMAIN[1:]}'
    elif not found and not email_allowed(username):
        return 'the username must be the person\'s gmail.com, orangebd.com or mbstu.ac.bd email address'
    if not full_name:
        return 'name is missing'
    if email and not EMAIL.fullmatch(email):
        return 'email does not look right'
    from .. import courses
    existing = courses.user_by_email(db, email) or courses.user_by_email(db, username)
    if existing:
        # one account per person: an existing account is linked into this course, never duplicated
        if role in existing.course_roles(cid()):
            return f'{email or username} is already {"a student" if role == "student" else role} in this course'
    elif db.scalar(select(User).where(func.lower(User.username) == username)):
        return f'username {username} already exists'
    if student_id:
        other = db.scalar(select(CourseMember.user_id).where(CourseMember.course_id == cid(), CourseMember.role == 'student',
                                                             CourseMember.student_id == student_id))
        if other and (not existing or other != existing.id):
            return f'student ID {student_id} already exists in this course'
    return None


def create_student(db, request, actor, student_id, full_name, email, username, team):
    from .. import courses
    existing = courses.user_by_email(db, email) or courses.user_by_email(db, username)
    if existing:
        m, created = courses.enrol(db, existing, cid(), 'student', student_id=student_id or None, team=team or None)
        if created:
            m.linked = True                         # S6: linking an existing account gives no control over it
        audit(db, request, actor, 'student_enrol', f'user:{existing.id}', username=existing.username, linked=True)
        return existing, None
    pw = random_password()
    free = student_id and not db.scalar(select(User.id).where(User.student_id_default == student_id))
    from ..models import Course
    course = db.get(Course, cid())
    u = User(username=username, email=email or None, full_name=full_name, student_id_default=student_id if free else None,
             team_default=team or None, role='student', roles=['student'], password_hash=hash_password(pw), must_change_password=True,
             demo_env_id=course.demo_env_id if course else None)
    db.add(u)
    db.flush()
    courses.enrol(db, u, cid(), 'student', student_id=student_id or None, team=team or None)
    audit(db, request, actor, 'student_create', f'user:{u.id}', username=username)
    return u, pw


@router.post('/students/add')
def add_student(request: Request, student_id: str = Form(''), full_name: str = Form(''), email: str = Form(''), username: str = Form(''),
                team: str = Form(''), user=Depends(require_staff), db: Session = Depends(get_db)):
    student_id, full_name, email, username, team = (x.strip() for x in (student_id, full_name, email, username.lower(), team))
    username = username or email.lower()
    email = email or username
    if not student_id:
        return back('/teacher/students', request, 'Student ID is required.', 'error')
    err = check_new_user(db, username, email, student_id, full_name)
    if err:
        return back('/teacher/students', request, f'Not added: {err}.', 'error')
    u, pw = create_student(db, request, user, student_id, full_name, email, username, team)
    db.commit()
    return _invite_students(request, db, user, [(u, pw)], [], 'Student added')


STUDENT_COLS = ['student_id', 'name', 'email', 'team']


@router.get('/students/template.xlsx')
def students_template(request: Request, user=Depends(require_staff)):
    """2.16.0: the student list template (the same columns as the CSV)."""
    from openpyxl import Workbook
    from openpyxl.styles import Font
    wb = Workbook()
    ws = wb.active
    ws.title = 'Students'
    ws.append(STUDENT_COLS)
    ws.append(['2027-0001', 'Example Student', 'example.student@gmail.com', ''])
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for col, w in zip('ABCD', (14, 30, 36, 14)):
        ws.column_dimensions[col].width = w
    ws2 = wb.create_sheet('Read me')
    for line in ['One row per student: student_id, name, email (the email is the username). team is optional.',
                 'Delete the example row. Upload the file on Students › Import a student list.',
                 'Each new student gets an email with a link to choose a password, the course name and the join code.',
                 'A student who already has an account is added to the course and gets a notice instead.']:
        ws2.append([line])
    ws2.column_dimensions['A'].width = 110
    buf = io.BytesIO()
    from ..exports import safe_workbook
    safe_workbook(wb)
    wb.save(buf)
    return Response(buf.getvalue(), media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                    headers={'Content-Disposition': 'attachment; filename="student-list-template.xlsx"'})


def _rows_of(name, data):
    """An uploaded student list (.xlsx or .csv) -> (lower-case header set, [(line, {column: text})])."""
    if (name or '').lower().endswith('.xlsx'):
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        ws = wb['Students'] if 'Students' in wb.sheetnames else wb.worksheets[0]
        it = ws.iter_rows(values_only=True)
        head = [str(h or '').strip().lower() for h in next(it, [])]

        def txt(v):
            if isinstance(v, float) and v.is_integer():
                v = int(v)
            return '' if v is None else str(v).strip()
        return set(head), [(i, {h: txt(v) for h, v in zip(head, r)}) for i, r in enumerate(it, start=2)]
    reader = csv.DictReader(io.StringIO(data.decode('utf-8-sig', errors='replace')))
    return ({(f or '').strip().lower() for f in (reader.fieldnames or [])},
            [(i, {(k or '').strip().lower(): (v or '').strip() for k, v in row.items()}) for i, row in enumerate(reader, start=2)])


def _invite_students(request, db, actor, rows, problems, title):
    """2.16.0: email each new student a link to choose a password (and each linked account a notice); show first passwords only
    for people email cannot reach."""
    from .. import enrolmail
    from ..models import Course
    course = db.get(Course, cid())
    emailed, shown = [], []
    for u, pw in rows:
        if enrolmail.send(db, u, course, 'student', new=pw is not None, by=actor.full_name):
            emailed.append((u, pw))
        else:
            shown.append((u, pw))
    return render(request, 'teacher/new_passwords.html', user=actor, rows=shown, emailed=emailed, problems=problems, title=title, course=course)


@router.post('/students/import')
async def import_students(request: Request, file: UploadFile = File(...), user=Depends(require_staff), db: Session = Depends(get_db)):
    data = await file.read(2_000_001)
    if len(data) > 2_000_000:
        return back('/teacher/students', request, 'The file is larger than 2 MB.', 'error')
    try:
        fields, rows = _rows_of(file.filename, data)
    except Exception:
        return back('/teacher/students', request, 'That file could not be read. Start from the student list template (.xlsx) or a CSV.', 'error')
    need = {'student_id', 'name', 'email'}
    if not need <= fields:
        return back('/teacher/students', request, 'The list needs the columns student_id, name, email (username and team are optional; the username is the email).', 'error')
    created, problems = [], []
    for i, row in rows:
        if not any(row.values()):
            continue
        sid, name, email, username, team = row.get('student_id', ''), row.get('name', ''), row.get('email', ''), row.get('username', '').lower(), row.get('team', '')
        username = username or email.lower()
        email = email or username
        if not sid:
            problems.append(f'line {i}: student_id is missing')
            continue
        err = check_new_user(db, username, email, sid, name)
        if err:
            problems.append(f'line {i}: {err}')
            continue
        created.append(create_student(db, request, user, sid, name, email, username, team))
        db.flush()
    audit(db, request, user, 'student_import', None, created=len(created), problems=len(problems), file=(file.filename or '')[:100])
    db.commit()
    return _invite_students(request, db, user, created, problems, 'Students imported')


def get_student(db, sid):
    s = db.get(User, sid)
    if not s or s.membership('student') is None:     # a student of this course (also one removed from it, so they can be restored)
        raise HTTPException(404)
    return s


def account_control(db, actor, s):
    """May this teacher change the person's ACCOUNT (password, email, name)? Admins: yes. Faculty: only for a student-only account
    whose every course is one this teacher teaches. Anything else is an admin's job (a teacher must never control a colleague's
    or an admin's account, or a student's account in other teachers' courses)."""
    if actor.has('admin'):
        return True
    if set(s.roles or []) - {'student'}:
        return False
    ms = list(db.scalars(select(CourseMember).where(CourseMember.user_id == s.id)))
    theirs = {m.course_id for m in ms}
    mine = {m.course_id for m in db.scalars(select(CourseMember).where(CourseMember.user_id == actor.id, CourseMember.role == 'faculty',
                                                                       CourseMember.active.is_(True)))}
    # 2.12.14 (S6): never an account with no course at all (the empty set is a subset of everything), and never one that only
    # reached the teacher's courses by being linked: then it was created elsewhere, and only an admin may take it over.
    return bool(theirs) and theirs <= mine and any(not m.linked for m in ms)


@router.get('/student/{sid}')
def student_page(sid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    s = get_student(db, sid)
    atts = list(db.scalars(select(Attempt).join(Quiz, Quiz.id == Attempt.quiz_id).where(Attempt.user_id == s.id, Quiz.course_id == cid())
                           .order_by(Attempt.started_at.desc())))
    subs = list(db.scalars(select(Submission).join(Task, Task.id == Submission.task_id).where(Submission.user_id == s.id, Task.course_id == cid())
                           .order_by(Submission.submitted_at.desc())))
    fb = list(db.scalars(select(Feedback).where(Feedback.course_id == cid(), Feedback.student_id == s.id).order_by(Feedback.created_at.desc())))
    tasks = logic.tasks_for(db, s)
    from .. import attendance as _attendance                # 2.12.5 (Q-7)
    return render(request, 'teacher/student.html', user=user, s=s, prog=logic.progress(db, [s])[s.id], atts=atts, subs=subs, fb=fb,
                  in_course=s.membership('student').active, can_account=account_control(db, user, s),
                  tasks=tasks, submitted={x.task_id for x in subs}, effective_grade=logic.effective_grade,
                  att=_attendance.summary(db, cid(), [s.id]).get(s.id))


@router.post('/student/{sid}/edit')
def edit_student(sid: int, request: Request, full_name: str = Form(''), email: str = Form(''), team: str = Form(''),
                 user=Depends(require_staff), db: Session = Depends(get_db)):
    s = get_student(db, sid)
    email = email.strip()
    if not account_control(db, user, s) and (email != (s.email or '') or (full_name.strip() and full_name.strip() != s.full_name)):
        return back(f'/teacher/student/{sid}', request, 'This account is also used in other courses, so only an admin can change its name or email. '
                    'The team was not changed either; try again without editing the name or email.', 'error')
    if email and (not EMAIL.fullmatch(email) or db.scalar(select(User).where(func.lower(User.email) == email.lower(), User.id != s.id))):
        return back(f'/teacher/student/{sid}', request, 'That email is not valid or is used by someone else.', 'error')
    s.full_name = full_name.strip() or s.full_name
    s.email = email or None
    s.team = team.strip() or None
    audit(db, request, user, 'student_edit', f'user:{s.id}', team=s.team)
    db.commit()
    return back(f'/teacher/student/{sid}', request, 'Saved.')


@router.post('/student/{sid}/reset-password')
def reset_student_password(sid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    s = get_student(db, sid)
    if not account_control(db, user, s):
        raise HTTPException(403, 'This account is also used outside your courses, so only an admin can reset its password.')
    return _reset(request, db, user, s)


def _reset(request, db, actor, target):
    if target.demo_env_id:                                 # QA04 D1: demo personas have no password at all
        raise HTTPException(403, 'Demo personas have no password; they are reached only through the Demo Centre.')
    pw = random_password()
    target.password_hash = hash_password(pw)
    target.must_change_password = True
    target.session_version += 1
    audit(db, request, actor, 'password_reset', f'user:{target.id}', username=target.username)
    db.commit()
    return render(request, 'teacher/new_passwords.html', user=actor, rows=[(target, pw)], title='Password reset')


@router.post('/student/{sid}/active')
def toggle_active(sid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    """Remove the student from THIS course, or bring them back. The account and the work are kept; other courses are untouched."""
    s = get_student(db, sid)
    m = s.membership('student')
    m.active = not m.active
    s.__dict__.pop('_mcache', None)
    audit(db, request, user, 'student_course_restore' if m.active else 'student_course_remove', f'user:{s.id}')
    db.commit()
    return back(f'/teacher/student/{sid}', request, 'The student is back in this course.' if m.active else
                'The student is removed from this course: they no longer see it. Their work and grades are kept; other courses are not affected.')


@router.post('/student/{sid}/feedback')
def give_feedback(sid: int, request: Request, text: str = Form(''), week: str = Form(''), user=Depends(require_staff), db: Session = Depends(get_db)):
    s = get_student(db, sid)
    if not text.strip():
        return back(f'/teacher/student/{sid}', request, 'Write some feedback first.', 'error')
    w = int(week) if week.isdigit() and 1 <= int(week) <= policy.n_units() else None
    db.add(Feedback(course_id=cid(), student_id=s.id, author_id=user.id, week=w, text=text.strip()[:10000]))
    audit(db, request, user, 'feedback_give', f'user:{s.id}', week=w)
    db.commit()
    return back(f'/teacher/student/{sid}', request, 'Feedback sent to the student.')


@router.get('/student/{sid}/record.{fmt}')
def student_record(sid: int, fmt: str, user=Depends(require_staff), db: Session = Depends(get_db)):
    s = get_student(db, sid)
    name = exports.student_label(s)
    if fmt == 'html':
        return attachment(exports.record_html(db, s).encode('utf-8'), f'{name}.html', 'text/html; charset=utf-8')
    if fmt == 'pdf':
        return attachment(exports.record_pdf(db, s), f'{name}.pdf', 'application/pdf')
    raise HTTPException(404)


# ---------------- quizzes ----------------

@router.get('/quizzes')
def quizzes_page(request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    quizzes = list(db.scalars(select(Quiz).where(Quiz.course_id == cid()).order_by(Quiz.week, Quiz.kind, Quiz.set_no)))
    counts = dict(db.execute(select(Attempt.quiz_id, func.count()).where(Attempt.status == 'submitted').group_by(Attempt.quiz_id)).all())
    by_week = {}
    for q in quizzes:
        by_week.setdefault(q.week, []).append((q, logic.quiz_state(q), counts.get(q.id, 0)))
    return render(request, 'teacher/quizzes.html', user=user, by_week=by_week)


def get_quiz(db, qid):
    q = scoped(db, Quiz, qid)
    if not q:
        raise HTTPException(404)
    return q


@router.get('/quiz/{qid}')
def quiz_page(qid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    q = get_quiz(db, qid)
    if logic.finalize_all_expired(db, q):        # LMS-019: time-limit attempts whose time ran out count as submitted
        db.commit()
    atts = list(db.scalars(select(Attempt).where(Attempt.quiz_id == q.id).order_by(Attempt.user_id, Attempt.number)))
    grants = list(db.execute(select(AttemptGrant, User).join(User, User.id == AttemptGrant.user_id).where(AttemptGrant.quiz_id == q.id)).all())
    from ..models import QuizAccommodation                 # 2.17.0: accommodations, make-ups
    accs = list(db.scalars(select(QuizAccommodation).where(QuizAccommodation.quiz_id == q.id).order_by(QuizAccommodation.granted_at)))
    makeups = list(db.scalars(select(Quiz).where(Quiz.replaces_id == q.id).order_by(Quiz.id)))
    for_names = {u.id: u.full_name for u in db.scalars(select(User).where(User.id.in_(q.audience or [-1])))} if q.audience else {}
    return render(request, 'teacher/quiz.html', user=user, q=q, state=logic.quiz_state(q), stats=logic.quiz_stats(db, q), atts=atts,
                  accs=accs, acc_by={a.user_id: a for a in accs}, makeups=makeups, for_names=for_names,
                  cacc_by={m.user_id: m for m in db.scalars(select(CourseMember).where(CourseMember.course_id == q.course_id, CourseMember.role == 'student',
                                                                                      (CourseMember.exam_multiplier.is_not(None)) | (CourseMember.exam_extra_minutes.is_not(None))))},
                  original=db.get(Quiz, q.replaces_id) if q.replaces_id else None,
                  grants=grants, questions=q.content['questions'], qtype=quizfmt.qtype, points=quizfmt.points, ai_ok=policy.ai_on(),
                  has_open=any(quizfmt.qtype(x) == 'open' for x in q.content['questions']), ai_batch=_batch.latest(db, f'quiz:{q.id}'))


@router.post('/quiz/{qid}/settings')
def quiz_settings(qid: int, request: Request, max_attempts: int = Form(1), opens_at: str = Form(''), closes_at: str = Form(''),
                  show_results: str = Form('after_release'), user=Depends(require_staff), db: Session = Depends(get_db)):
    q = get_quiz(db, qid)
    limit = 2 if q.kind == 'graded' else config.PRACTICE_ATTEMPTS
    if not 1 <= max_attempts <= limit:
        return back(f'/teacher/quiz/{qid}', request, f'Attempts must be 1 to {limit}.', 'error')
    o, c = parse_local(opens_at), parse_local(closes_at)
    if (opens_at.strip() and not o) or (closes_at.strip() and not c) or (o and c and c <= o):
        return back(f'/teacher/quiz/{qid}', request, 'Check the dates: the quiz must close after it opens.', 'error')
    before = dict(max_attempts=q.max_attempts, opens_at=str(q.opens_at), closes_at=str(q.closes_at), show_results=q.show_results)
    q.max_attempts, q.opens_at, q.closes_at = max_attempts, o, c
    q.show_results = show_results if show_results in ('immediate', 'after_release') and q.kind == 'graded' else 'immediate'
    q.updated_at = now()
    audit(db, request, user, 'quiz_settings', f'quiz:{q.key}', before=before,
          after=dict(max_attempts=max_attempts, opens_at=str(o), closes_at=str(c), show_results=q.show_results))
    db.commit()
    return back(f'/teacher/quiz/{qid}', request, 'Settings saved.')


@router.post('/quiz/{qid}/unlock')
def quiz_unlock(qid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    q = get_quiz(db, qid)
    if q.source != 'repo':
        errs, _ = quizfmt.validate(q.content, q.kind)
        if errs:
            return back(f'/teacher/author/{qid}', request, 'Not unlocked: the quiz does not pass its checks yet. ' + '; '.join(errs[:5]), 'error')
    q.locked = False
    q.updated_at = now()
    audit(db, request, user, 'quiz_unlock', f'quiz:{q.key}')
    db.commit()
    return back(request.headers.get('referer', '').endswith('/teacher/quizzes') and '/teacher/quizzes' or f'/teacher/quiz/{qid}',
                request, f'{q.title}: unlocked.')


@router.post('/quiz/{qid}/lock')
def quiz_lock(qid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    q = get_quiz(db, qid)
    q.locked = True
    q.updated_at = now()
    audit(db, request, user, 'quiz_lock', f'quiz:{q.key}')
    db.commit()
    return back(request.headers.get('referer', '').endswith('/teacher/quizzes') and '/teacher/quizzes' or f'/teacher/quiz/{qid}',
                request, f'{q.title}: locked.')


@router.post('/week/{week}/practice/{action}')
def week_practice(week: int, action: str, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    if action not in ('unlock', 'lock'):
        raise HTTPException(404)
    qs = list(db.scalars(select(Quiz).where(Quiz.course_id == cid(), Quiz.week == week, Quiz.kind == 'practice', Quiz.present.is_(True))))
    skipped = []
    for q in qs:
        if action == 'unlock' and (q.content or {}).get('ai_draft'):
            skipped.append(q.title)                 # 2.6.3: an AI-drafted set is unlocked one by one, after review
            continue
        if action == 'unlock' and q.source != 'repo' and quizfmt.validate(q.content, q.kind)[0]:
            skipped.append(q.title)
            continue
        q.locked = action == 'lock'
        audit(db, request, user, f'quiz_{action}', f'quiz:{q.key}')
    db.commit()
    return back('/teacher/quizzes', request, f'Week {week}: {len(qs) - len(skipped)} practice set(s) {action}ed.'
                + (f' Not unlocked (AI draft to review, or checks not passed): {", ".join(skipped[:5])}.' if skipped else ''))


@router.post('/quiz/{qid}/reseal')
def quiz_reseal(qid: int, request: Request, reason: str = Form(''), void_attempts: str = Form(''),
                user=Depends(require_staff), db: Session = Depends(get_db)):
    q = get_quiz(db, qid)
    if len(reason.strip()) < 5:
        return back(f'/teacher/quiz/{qid}', request, 'Give a reason for resealing (it is kept in the audit log).', 'error')
    q.locked = True
    q.results_released = False
    q.release_at = None                 # a scheduled release must not bring the results back
    q.show_results = 'after_release'
    q.notify_on_release = False
    voided = 0
    if void_attempts:
        for aid in list(db.scalars(select(Attempt.id).where(Attempt.quiz_id == q.id, Attempt.status != 'voided'))):
            if logic.void_attempt(db, aid, user, f'Quiz resealed: {reason.strip()}')[0]:
                voided += 1
    q.updated_at = now()
    audit(db, request, user, 'quiz_reseal', f'quiz:{q.key}', reason=reason.strip(), voided=voided)
    db.commit()
    return back(f'/teacher/quiz/{qid}', request, f'Quiz resealed (locked).' + (f' {voided} attempt(s) voided; students can attempt again when you unlock it.' if voided else ''))


@router.post('/quiz/{qid}/release')
def quiz_release(qid: int, request: Request, level: str = Form('full'), when: str = Form(''), notify: str = Form(''), back_to: str = Form(''),
                 force: str = Form(''), user=Depends(require_staff), db: Session = Depends(get_db)):
    """Release a graded quiz's results now or at a set time: score only, or score + answers + explanations."""
    q = get_quiz(db, qid)
    url = back_to if back_to.startswith('/teacher/') else f'/teacher/quiz/{qid}'
    if q.kind != 'graded':
        return back(url, request, 'Practice sets always show results.', 'error')
    if level not in ('score', 'full'):
        raise HTTPException(400)
    unmarked = db.scalar(select(func.count()).select_from(Attempt).where(Attempt.quiz_id == q.id, Attempt.status == 'submitted',
                                                                         Attempt.needs_grading.is_(True)))
    if unmarked and not force:
        return back(url, request, f'{unmarked} scripts still have unmarked written answers (their totals would be too low). Mark them or press '
                    '"Accept all" in the AI review first, or tick "release anyway".', 'error')
    at = parse_local(when) if when.strip() else None
    if when.strip() and not at:
        return back(url, request, 'The release time is not valid.', 'error')
    q.release_level, q.notify_on_release = level, bool(notify)
    q.release_notified_at = None
    if at and at > now():
        q.results_released, q.release_at = False, at
        msg = f'Results ({"score only" if level == "score" else "score, answers and explanations"}) will be released {at:%d %b %Y %H:%M}.'
    else:
        q.results_released, q.release_at = True, None
        msg = 'Results released: ' + ('students see their score only.' if level == 'score' else 'students see their score, the answers and the explanations.')
    audit(db, request, user, 'results_release_scheduled' if q.release_at else 'results_release', f'quiz:{q.key}', level=level,
          at=str(q.release_at) if q.release_at else 'now', notify=bool(notify))
    db.commit()
    if q.results_released and q.notify_on_release:
        from ..jobs import enqueue
        enqueue('app.tasks.notify_release', q.id)
        msg += ' Students are being emailed.'
    return back(url, request, msg)


@router.post('/quiz/{qid}/withdraw')
def quiz_withdraw(qid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    q = get_quiz(db, qid)
    q.results_released, q.release_at, q.notify_on_release = False, None, False
    audit(db, request, user, 'results_withdraw', f'quiz:{q.key}')
    db.commit()
    return back(f'/teacher/quiz/{qid}', request, 'Release withdrawn: students no longer see the results.')


@router.post('/quiz/{qid}/grant')
def quiz_grant(qid: int, request: Request, student: str = Form(''), extra: int = Form(1), user=Depends(require_staff), db: Session = Depends(get_db)):
    q = get_quiz(db, qid)
    s = find_student(db, student)
    if not s:
        return back(f'/teacher/quiz/{qid}', request, f'No student with username or ID "{student}".', 'error')
    if not 0 <= extra <= 3:
        return back(f'/teacher/quiz/{qid}', request, 'Extra attempts must be 0 to 3.', 'error')
    g = db.scalar(select(AttemptGrant).where(AttemptGrant.quiz_id == q.id, AttemptGrant.user_id == s.id))
    if extra == 0:
        if g:
            db.delete(g)
    else:
        if not g:
            g = AttemptGrant(quiz_id=q.id, user_id=s.id)
            db.add(g)
        g.extra, g.granted_by, g.granted_at = extra, user.id, now()
    audit(db, request, user, 'attempt_grant', f'quiz:{q.key}', student=s.username, extra=extra)
    db.commit()
    return back(f'/teacher/quiz/{qid}', request, f'{s.full_name} now has {q.max_attempts + extra} attempt(s) on this quiz.')


@router.get('/quiz/{qid}/results.csv')
def quiz_results_csv(qid: int, user=Depends(require_staff), db: Session = Depends(get_db)):
    q = get_quiz(db, qid)
    text, _ = exports.quiz_csv(db, q)
    return attachment(text.encode('utf-8'), f'{exports.slug(q.key)}-results.csv', 'text/csv; charset=utf-8')


@router.get('/quiz/{qid}/scripts.zip')
def quiz_zip(qid: int, user=Depends(require_staff), db: Session = Depends(get_db)):
    q = get_quiz(db, qid)
    return attachment(exports.quiz_zip(db, q), f'{exports.slug(q.key)}-scripts.zip', 'application/zip')


# ---------------- scripts and grading ----------------

def get_attempt(db, aid):
    a = scoped(db, Attempt, aid)
    if not a:
        raise HTTPException(404)
    return a


@router.get('/attempt/{aid}')
def attempt_page(aid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    a = get_attempt(db, aid)
    return render(request, 'teacher/attempt.html', user=user, a=a, items=exports.script_items(a), ai_ok=policy.ai_on(),
                  rules=logic.attempt_rules(), can_void=logic.may_void(user) and not policy.get('course').get('read_only'), voider=db.get(User, a.voided_by) if a.voided_by else None,
                  open_void=request.query_params.get('void') == '1',
                  ai_jobs={x.id: ai_tasks.latest_job(db, 'assess_answer', f'answer:{x.id}') for x in a.answers})


@router.post('/attempt/{aid}/grade')
async def attempt_grade(aid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    a = get_attempt(db, aid)
    if a.user_id == user.id:
        raise HTTPException(403, 'You cannot mark your own attempt.')
    if a.status != 'submitted':
        return back(f'/teacher/attempt/{aid}', request, 'Only submitted attempts can be graded.', 'error')
    form = await request.form()
    changes = []
    for ans in a.answers:
        raw = (form.get(f'pts_{ans.id}') or '').strip()
        fb = (form.get(f'fb_{ans.id}') or '').strip()[:5000] or None
        if raw == '':
            new = ans.manual_points  # left empty: unchanged
        else:
            try:
                new = float(raw)
            except ValueError:
                return back(f'/teacher/attempt/{aid}', request, f'Marks for {ans.question_id} must be a number.', 'error')
            if not 0 <= new <= ans.max_points:
                return back(f'/teacher/attempt/{aid}', request, f'Marks for {ans.question_id} must be 0 to {ans.max_points:g}.', 'error')
        if new is not None and ans.manual_points is None and ans.status != 'manual' and new == ans.auto_points:
            new = None  # the automatic mark, unchanged
        if form.get(f'auto_{ans.id}') and ans.status != 'manual':
            new = None  # back to the automatic mark
        if new != ans.manual_points:
            changes.append({'q': ans.question_id, 'from': ans.points, 'to': new if new is not None else ans.auto_points})
            ans.manual_points = new
        ans.feedback = fb
    a.feedback = (form.get('feedback') or '').strip()[:10000] or None
    before = a.score
    logic.recompute(a)
    a.graded_by, a.graded_at = user.id, now()
    audit(db, request, user, 'attempt_grade', f'attempt:{a.id}', student=a.user.username, quiz=a.quiz.key,
          changes=changes, score_before=before, score_after=a.score)
    db.commit()
    return back(f'/teacher/attempt/{aid}', request, f'Saved. Score is now {a.score:g} / {a.max_score:g}.')


@router.post('/attempt/{aid}/void')
def attempt_void(aid: int, request: Request, reason: str = Form(''), confirm: str = Form(''), next: str = Form(''),
                 user=Depends(require_staff), db: Session = Depends(get_db)):
    a = get_attempt(db, aid)
    back_to = next if next.startswith('/teacher/') else f'/teacher/attempt/{aid}'
    if not logic.may_void(user):
        raise HTTPException(403, 'Only the course faculty can void attempts in this course.')
    if not confirm:
        return back(back_to, request, 'Tick "I understand" to confirm voiding this attempt.', 'error')
    student, quiz = a.user, a.quiz
    done, msg = logic.void_attempt(db, aid, user, reason)
    if not done:
        db.rollback()
        return back(back_to, request, msg, 'error')
    audit(db, request, user, 'attempt_void', f'attempt:{aid}', student=student.username, quiz=quiz.key, number=done.number,
          before=done.void_prev_status, reason=done.void_reason)
    db.commit()
    rules = logic.attempt_rules()
    left = logic.attempts_allowed(db, quiz, student) - logic.attempts_used(db, quiz, student)
    state = logic.quiz_state(quiz)
    if left > 0 and state == 'open':
        after = f'{student.full_name} may start a new attempt now ({left} left).'
    elif left > 0:
        after = f'{student.full_name} has {left} attempt(s) left, usable when the quiz is open (it is {logic.STATE_TEXT[state].lower()} now).'
    else:
        after = f'{student.full_name} has no attempts left; grant an extra attempt on the quiz page if they should try again.'
    grade = 'It no longer counts toward the grade.' if rules.get('void_excluded_from_grade', True) else 'It still counts toward the grade (course rule).'
    return back(back_to, request, f'Attempt {done.number} of {student.full_name} voided. {grade} {after}')


@router.post('/attempt/{aid}/restore')
def attempt_restore(aid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    a = get_attempt(db, aid)
    if not logic.may_void(user):
        raise HTTPException(403, 'Only the course faculty can undo a void in this course.')
    done, msg = logic.restore_attempt(db, aid, user)
    if not done:
        db.rollback()
        return back(f'/teacher/attempt/{aid}', request, msg, 'error')
    audit(db, request, user, 'attempt_restore', f'attempt:{aid}', student=a.user.username, quiz=a.quiz.key, status=done.status)
    db.commit()
    return back(f'/teacher/attempt/{aid}', request, msg)


@router.get('/attempt/{aid}/script.{fmt}')
def attempt_script(aid: int, fmt: str, user=Depends(require_staff), db: Session = Depends(get_db)):
    a = get_attempt(db, aid)
    name = f'{exports.student_label(a.user)}-{exports.slug(a.quiz.key)}-attempt{a.number}'
    if fmt == 'html':
        return attachment(exports.record_html(db, a.user, attempts=[a], submissions=[]).encode('utf-8'), f'{name}.html', 'text/html; charset=utf-8')
    if fmt == 'pdf':
        return attachment(exports.record_pdf(db, a.user, attempts=[a], submissions=[]), f'{name}.pdf', 'application/pdf')
    raise HTTPException(404)


# ---------------- tasks ----------------

@router.get('/tasks')
def tasks_page(request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    tasks = list(db.scalars(select(Task).where(Task.course_id == cid()).order_by(Task.active.desc(), Task.week, Task.due_at, Task.id)))
    counts = dict(db.execute(select(Submission.task_id, func.count()).group_by(Submission.task_id)).all())
    to_mark = dict(db.execute(select(Submission.task_id, func.count()).where(Submission.graded_at.is_(None), Submission.submitted_at.is_not(None),
                                                                           logic.awaiting_marking()).group_by(Submission.task_id)).all())   # 2.13.1 (staff F6)
    teams = sorted({s.team for s in students(db) if s.team})
    return render(request, 'teacher/tasks.html', user=user, tasks=tasks, counts=counts, to_mark=to_mark, teams=teams, late_default=policy.course_default('late_penalty'),
                  late_policy_default=(settings.get(db, 'defaults') or {}).get('late_policy') or 'penalty',
                  late_days_default=(settings.get(db, 'defaults') or {}).get('late_max_days'), categories=settings.categories(db), ai_ok=policy.ai_on(),
                  expected={t.id: len(logic.students_for_task(db, t)) for t in tasks})


@router.post('/tasks')
def create_task(request: Request, title: str = Form(''), description: str = Form(''), week: str = Form(''), target: str = Form('all'),
                team: str = Form(''), student: str = Form(''), due_at: str = Form(''), late_policy: str = Form('allow'),
                late_penalty: int = Form(0), max_points: float = Form(10), allow_files: str = Form(''),
                category: str = Form('other'), rubric: str = Form(''), rubric_hidden: str = Form(''), ai_enabled: str = Form(''), ai_mode: str = Form('draft'),
                opens_at: str = Form(''), work: str = Form('individual'), next: str = Form(''), late_max_days: str = Form(''),
                user=Depends(require_staff), db: Session = Depends(get_db)):
    if not title.strip():
        return back('/teacher/tasks', request, 'A task needs a title.', 'error')
    if target not in ('all', 'team', 'student') or late_policy not in ('allow', 'penalty', 'daily', 'block'):
        raise HTTPException(400)
    t = Task(course_id=cid(), title=title.strip()[:300], description=description.strip()[:20000], target=target, late_policy=late_policy,
             late_penalty=max(0, min(100, late_penalty)), max_points=max(0.0, max_points), allow_files=bool(allow_files), created_by=user.id,
             category=category if category in dict(settings.categories(db)) else 'other', rubric=rubric.strip()[:5000] or None, rubric_hidden=bool(rubric_hidden),
             ai_enabled=bool(ai_enabled), ai_mode='final' if ai_mode == 'final' else 'draft')
    t.week = int(week) if week.isdigit() and 1 <= int(week) <= policy.n_units() else None
    t.due_at = parse_local(due_at)
    if due_at.strip() and not t.due_at:
        return back('/teacher/tasks', request, 'The due date is not valid.', 'error')
    t.opens_at, t.work = parse_local(opens_at), 'team' if work == 'team' else 'individual'     # 2.16.0
    t.late_max_days = int(late_max_days) if late_policy == 'daily' and late_max_days.strip().isdigit() and int(late_max_days) <= 60 else None
    if opens_at.strip() and not t.opens_at:
        return back('/teacher/tasks', request, 'The release date is not valid.', 'error')
    if target == 'team':
        if not team.strip():
            return back('/teacher/tasks', request, 'Choose the team.', 'error')
        t.target_team = team.strip()
    if target == 'student':
        s = find_student(db, student)
        if not s:
            return back('/teacher/tasks', request, f'No student with username or ID "{student}".', 'error')
        t.target_user_id = s.id
    db.add(t)
    db.flush()
    audit(db, request, user, 'task_create', f'task:{t.id}', title=t.title, assigned_to=target)
    db.commit()
    from ..web import guided_next
    return back(guided_next(next) or f'/teacher/task/{t.id}', request, f'Assignment "{t.title}" created.')


def get_task(db, tid):
    t = scoped(db, Task, tid)
    if not t:
        raise HTTPException(404)
    return t


@router.get('/task/{tid}')
def task_page(tid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    t = get_task(db, tid)
    subs = {s.user_id: s for s in db.scalars(select(Submission).where(Submission.task_id == t.id))}
    return render(request, 'teacher/task.html', user=user, t=t, subs=subs, studs=logic.students_for_task(db, t, include_preview=True),
                  effective_grade=logic.effective_grade, sim=ai_tasks.latest_job(db, 'similarity', f'task:{t.id}'), ai_ok=policy.ai_on(),
                  categories=dict(settings.categories(db)), ai_batch=_batch.latest(db, f'task:{t.id}'))


@router.get('/task/{tid}/rubric')
def rubric_editor(tid: int, request: Request, start: str = '', convert: str = '', user=Depends(require_staff), db: Session = Depends(get_db)):
    """2.12.4 (Q-2): the structured rubric editor: start from a template, convert the old text rubric, or edit."""
    from .. import rubrics as RB
    t = get_task(db, tid)
    rub, origin = t.rubric_data, None
    if start in RB.STARTERS:
        rub, origin = RB.starter(start), f'Starter template: {RB.STARTERS[start][0]}. Change anything, then save.'
    elif convert and t.rubric:
        rub, origin = RB.from_text(t.rubric), 'Converted from the text rubric: check the levels, then save. The text rubric stays as it was.'
        if not rub['criteria']:
            rub, origin = None, None
            flash(request, 'The text rubric has no lines like "- Criterion (4)" or "| Criterion | 4 | descriptor |" to convert.', 'error')
    crit = (rub or {}).get('criteria', [])
    rows = crit + [{'id': '', 'name': '', 'cos': [], 'levels': []}] * max(1, min(3, RB.MAX_CRITERIA - len(crit)))
    from ..web import guided_next
    return render(request, 'teacher/rubric.html', user=user, t=t, rows=rows[:RB.MAX_CRITERIA], starters=RB.STARTERS, origin=origin,
                  nxt=guided_next(request.query_params.get('next')),
                  marked=RB.marked_count(db, t), raw_max=RB.max_raw(rub), slots=RB.LEVEL_SLOTS, can_edit=user.is_staff)


@router.post('/task/{tid}/rubric')
async def rubric_save(tid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    from .. import rubrics as RB
    t = get_task(db, tid)
    form = await request.form()
    if form.get('remove'):
        t.rubric_data = None
        audit(db, request, user, 'rubric_remove', f'task:{t.id}')
        db.commit()
        return back(f'/teacher/task/{tid}', request, 'Structured rubric removed. Marks already given are kept.')
    rub, errors = RB.from_form(form.get)
    if errors:
        flash(request, ' '.join(errors[:4]), 'error')
        return RedirectResponse(f'/teacher/task/{tid}/rubric', status_code=303)
    before = RB.version(t.rubric_data) if t.rubric_data else None
    t.rubric_data = rub
    n_old = RB.marked_with_other_version(db, t)
    audit(db, request, user, 'rubric_save', f'task:{t.id}', before=before, after=RB.version(rub), criteria=len(rub['criteria']),
          kept_marks=n_old or None)
    db.commit()
    from ..web import guided_next
    return back(guided_next(form.get('next')) or f'/teacher/task/{tid}', request, f'Structured rubric saved for "{t.title}".' + (
        f' {n_old} submission(s) were marked with the earlier version: their scores are kept as given.' if n_old else ''))


@router.post('/task/{tid}/edit')
def edit_task(tid: int, request: Request, due_at: str = Form(''), active: str = Form(''), opens_at: str = Form(''), late_policy: str = Form(''),
              late_penalty: str = Form(''), late_max_days: str = Form(''), user=Depends(require_staff), db: Session = Depends(get_db)):
    t = get_task(db, tid)
    d, o = parse_local(due_at), parse_local(opens_at)
    if (due_at.strip() and not d) or (opens_at.strip() and not o):
        return back(f'/teacher/task/{tid}', request, 'The date is not valid.', 'error')
    t.due_at, t.active, t.opens_at = d, bool(active), o
    if late_policy in ('allow', 'penalty', 'daily', 'block'):            # 2.19.0: the late rule can be changed later
        t.late_policy = late_policy
        t.late_penalty = max(0, min(100, int(late_penalty))) if late_penalty.strip().isdigit() else t.late_penalty
        t.late_max_days = int(late_max_days) if late_policy == 'daily' and late_max_days.strip().isdigit() and int(late_max_days) <= 60 else None
    audit(db, request, user, 'task_edit', f'task:{t.id}', due_at=str(d), active=t.active)
    db.commit()
    return back(f'/teacher/task/{tid}', request, 'Assignment updated.')


@router.get('/task/{tid}/submissions.zip')
def task_zip(tid: int, user=Depends(require_staff), db: Session = Depends(get_db)):
    t = get_task(db, tid)
    return attachment(exports.task_zip(db, t), f'task-{t.id}-{exports.slug(t.title)}.zip', 'application/zip')


@router.get('/submission/{sid}')
def submission_page(sid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    s = scoped(db, Submission, sid)
    if not s:
        raise HTTPException(404)
    from datetime import timedelta as _td
    from .. import rubrics as _RB
    from ..web import local_input
    from ..assist import grading as _GR
    return render(request, 'teacher/submission.html', user=user, s=s, effective_grade=logic.effective_grade, ai_ok=policy.ai_on(),
                  ai_assess_ok=policy.ai_on('assess'), ai_feedback_ok=policy.ai_on('feedback'),          # 2.12.12: each button follows its switch
                  ai_suggest_ok=_GR.available(db, user, s.task.course_id)[0],
                  rub_version=_RB.version(s.task.rubric_data) if s.task.rubric_data else None, rub_raw_max=_RB.max_raw(s.task.rubric_data),
                  versions=logic.versions(db, s), due_default=local_input(max(d for d in (logic.due_for(s.task, s), now()) if d) + _td(days=7)),
                  ai_job=ai_tasks.latest_job(db, 'assess_submission', f'submission:{s.id}'), fb_job=ai_tasks.latest_job(db, 'draft_feedback', f'submission:{s.id}'))


@router.post('/submission/{sid}/grade')
async def grade_submission(sid: int, request: Request, grade: str = Form(''), feedback: str = Form(''), user=Depends(require_staff), db: Session = Depends(get_db)):
    s = scoped(db, Submission, sid)
    if not s:
        raise HTTPException(404)
    if s.user_id == user.id:
        raise HTTPException(403, 'You cannot mark your own work.')
    if s.task.rubric_data:                                  # 2.12.4 (Q-2): click-to-score; the total fills the mark
        from .. import rubrics as RB
        form = await request.form()
        picks = RB.picks_from(form.get, s.task.rubric_data)
        if picks:
            raw, full, mark, complete = RB.score(s.task.rubric_data, picks, s.task.max_points)
            s.rubric_marks = {'rubric': s.task.rubric_data, 'version': RB.version(s.task.rubric_data), 'picks': picks, 'raw': raw, 'max': full}
            if complete and not grade.strip():
                grade = f'{mark:g}'
    g = None
    if grade.strip():
        try:
            g = float(grade)
        except ValueError:
            g = -1
        if not 0 <= g <= s.task.max_points:
            return back(f'/teacher/submission/{sid}', request, f'Grade must be 0 to {s.task.max_points:g}.', 'error')
    if not user.is_staff:                                   # 2.4: a teaching assistant's mark is provisional until faculty release it
        if g is None:
            return back(f'/teacher/submission/{sid}', request, 'Enter a provisional mark.', 'error')
        s.prov_grade, s.prov_feedback, s.prov_by, s.prov_at = g, feedback.strip()[:10000] or None, user.id, now()
        audit(db, request, user, 'submission_provisional', f'submission:{s.id}', student=s.user.username, task=s.task_id, mark=g)
        db.commit()
        return back(f'/teacher/submission/{sid}', request, 'Provisional mark saved. Faculty review it and release it to the student.')
    before = s.grade
    s.grade, s.feedback = g, feedback.strip()[:10000] or None
    s.graded_by, s.graded_at = (user.id, now()) if g is not None else (None, None)
    approved = g is not None and s.prov_grade is not None
    audit(db, request, user, 'submission_grade', f'submission:{s.id}', student=s.user.username, task=s.task_id, before=before, after=g,
          approved_provisional=approved or None)
    if g is not None and before != g:                      # 2.4: the student is told in the LMS that the mark is released
        from .. import automation as _auto
        _auto.notify(db, s.user, 'notice', f'grade:{s.id}:{g}', f'Your mark for {s.task.title} is released: {g:g} / {s.task.max_points:g}.',
                     f'/student/task/{s.task_id}', email=False)
    db.commit()
    msg = ('Approved and released: the student now sees the mark and feedback.' if approved else 'Saved and released to the student.') if g is not None \
        else 'Feedback saved; no grade yet, so the student can still resubmit.'
    return back(f'/teacher/submission/{sid}', request, msg)


@router.post('/submission/{sid}/return')
def return_submission(sid: int, request: Request, note: str = Form(''), due: str = Form(''), user=Depends(require_staff), db: Session = Depends(get_db)):
    """2.12.2 (Q-4): Return for revision: feedback and a new due date for this student only. Faculty only."""
    from ..web import fmt_dt, parse_local
    s = scoped(db, Submission, sid)
    if not s:
        raise HTTPException(404)
    if not user.is_staff:
        raise HTTPException(403)
    note, d = note.strip()[:10000], parse_local(due)
    if not note:
        return back(f'/teacher/submission/{sid}#revise', request, 'Write what the student should change.', 'error')
    if d is None or d <= now():
        return back(f'/teacher/submission/{sid}#revise', request, 'Choose a new due date in the future.', 'error')
    v = logic.return_for_revision(db, user, s, note, d)
    audit(db, request, user, 'submission_return', f'submission:{s.id}', student=s.user.username, task=s.task_id, version=v.number,
          due=d.isoformat())
    from .. import automation as _auto
    _auto.notify(db, s.user, 'reply', f'revise:{s.id}:{v.number}', f'Returned for revision: {s.task.title}. New due date {fmt_dt(d)}.',
                 f'/student/task/{s.task_id}', email=True,
                 email_text=f'আপনার **{s.task.title}** Revision-এর জন্য ফেরত দেওয়া হয়েছে। নতুন Deadline: {fmt_dt(d)}।\n\n{note}',
                 title=f'Returned for revision: {s.task.title}')
    db.commit()
    return back(f'/teacher/submission/{sid}', request, f'Returned to {s.user.full_name} for revision, due {fmt_dt(d)}. Version {v.number} is kept.')


@router.post('/submission/{sid}/use-version')
def use_version(sid: int, request: Request, number: int = Form(0), user=Depends(require_staff), db: Session = Depends(get_db)):
    """2.12.2 (Q-4): the grade counts for the latest version unless the teacher chooses an earlier version's grade."""
    s = scoped(db, Submission, sid)
    if not s:
        raise HTTPException(404)
    if not user.is_staff:
        raise HTTPException(403)
    before = s.grade
    v = logic.use_version_grade(db, user, s, number)
    if v is None:
        return back(f'/teacher/submission/{sid}', request, 'That version has no grade.', 'error')
    audit(db, request, user, 'submission_grade', f'submission:{s.id}', student=s.user.username, task=s.task_id, before=before, after=v.grade,
          from_version=v.number)
    db.commit()
    return back(f'/teacher/submission/{sid}', request, f'The grade of version {v.number} ({v.grade:g}) now counts and is released.')


# ---------------- grades, audit, staff ----------------

@router.get('/grades.csv')
def grades_csv(user=Depends(require_staff), db: Session = Depends(get_db)):
    return attachment(exports.gradebook_csv(db).encode('utf-8'), 'gradebook.csv', 'text/csv; charset=utf-8')


@router.get('/audit')
def audit_page(request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    rows = list(db.scalars(select(AuditLog).where(AuditLog.course_id == cid(), AuditLog.action != 'login').order_by(AuditLog.at.desc()).limit(300)))
    return render(request, 'teacher/audit.html', user=user, rows=rows)


@router.get('/staff')
def staff_page(request: Request, user=Depends(require_admin)):
    return RedirectResponse('/admin/people?role=faculty', status_code=303)


def _old_staff_page(request: Request, user=Depends(require_admin), db: Session = Depends(get_db)):
    staff = list(db.scalars(select(User).where(User.staff_expr()).order_by(User.role, User.username)))
    quizzes = list(db.scalars(select(Quiz).where(Quiz.course_id == cid()).order_by(Quiz.key)))
    return render(request, 'teacher/staff.html', user=user, staff=staff, quizzes=quizzes)


@router.post('/staff/add')
def add_staff(request: Request, full_name: str = Form(''), email: str = Form(''), username: str = Form(''), role: str = Form('faculty'),
              user=Depends(require_admin), db: Session = Depends(get_db)):
    username, email = username.strip().lower(), email.strip()
    username = username or email.lower()
    if role not in ('faculty', 'admin'):
        raise HTTPException(400)
    err = check_new_user(db, username, email, None, full_name.strip(), role=role)
    if err:
        return back('/teacher/staff', request, f'Not added: {err}.', 'error')
    from .. import courses
    existing = courses.user_by_email(db, email) or courses.user_by_email(db, username)
    if existing:
        if role == 'admin':
            existing.roles = sorted(set(existing.roles) | {'admin'})
        else:
            courses.enrol(db, existing, cid(), role)
        audit(db, request, user, 'staff_link', f'user:{existing.id}', username=existing.username, role=role)
        db.commit()
        return back('/teacher/staff', request, f'{existing.full_name} already had an account and is now {role} here.')
    pw = random_password()
    u = User(username=username, email=email or None, full_name=full_name.strip(), role=role, roles=[role], password_hash=hash_password(pw))
    db.add(u)
    db.flush()
    if role != 'admin':
        courses.enrol(db, u, cid(), role)
    audit(db, request, user, 'staff_create', f'user:{u.id}', username=username, role=role)
    db.commit()
    return render(request, 'teacher/new_passwords.html', user=user, rows=[(u, pw)], title='Teacher added')


@router.post('/staff/{uid}/reset-password')
def reset_staff(uid: int, request: Request, user=Depends(require_admin), db: Session = Depends(get_db)):
    u = db.get(User, uid)
    if not u or not u.is_staff or u.id == user.id:
        raise HTTPException(404)
    return _reset(request, db, user, u)


@router.post('/staff/{uid}/active')
def toggle_staff(uid: int, request: Request, user=Depends(require_admin), db: Session = Depends(get_db)):
    u = db.get(User, uid)
    if not u or not u.is_staff or u.id == user.id:
        raise HTTPException(404)
    u.active = not u.active
    u.session_version += 1
    audit(db, request, user, 'staff_activate' if u.active else 'staff_deactivate', f'user:{u.id}')
    db.commit()
    return back('/teacher/staff', request, f'{u.full_name} is now ' + ('active.' if u.active else 'deactivated.'))


@router.post('/sync')
def sync_content(request: Request, user=Depends(require_admin), db: Session = Depends(get_db)):
    lines = []
    problems = run_sync(db, log=lines.append)
    audit(db, request, user, 'content_sync', None, problems=problems, changes=len(lines))
    db.commit()
    flash(request, 'Content synced from the course files. ' + ('; '.join(lines) if lines else 'Nothing changed.'), 'error' if problems else 'ok')
    return RedirectResponse('/teacher/staff', status_code=303)


@router.get('/preview/{qid}', response_class=HTMLResponse)
def preview(qid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    """See a quiz exactly as students will (nothing is recorded)."""
    q = get_quiz(db, qid)
    return render(request, 'student/quiz.html', user=user, quiz=q, state='open', attempt=None, preview=True,
                  questions=quizfmt.public_quiz(q.content, 1), action='', attempts=[], used=0, allowed=0, visible=False)


@router.post('/start-here/{item}')
def start_here_done(item: str, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    """2.7.0: tick one item of the "Start here" list (per teacher)."""
    from sqlalchemy.orm.attributes import flag_modified
    c = db.get(Course, cid())
    items = {i.get('id') for i in ((c.settings or {}).get('start_here') or [])} if c else set()
    if item not in items:
        raise HTTPException(404)
    s = dict(c.settings)
    d = dict(s.get('start_here_done') or {})
    d[str(user.id)] = sorted(set(d.get(str(user.id), [])) | {item})
    s['start_here_done'] = d
    c.settings = s
    flag_modified(c, 'settings')
    audit(db, request, user, 'start_here_done', f'course:{c.id}', item=item)
    db.commit()
    return RedirectResponse('/teacher', status_code=303)


# ---------------- 2.15.0: the interactive course timeline (class totals only) ----------------

@router.get('/timeline')
def course_timeline(request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    from .. import coursetl
    from ..models import Course
    c = db.get(Course, cid())
    ctl = coursetl.teacher(db, c) if c else None
    return render(request, 'teacher/timeline.html', user=user, ctl=ctl)
