"""Admin portal (/admin): course setup, people, access, communication, content, AI, system.
Every route needs the admin role (checked on the server), every change is audited, every form carries a CSRF token.
Dangerous actions also need the admin's password again and a typed confirmation."""
import csv
import io
import json
import os
import re
import shutil
import urllib.request
from datetime import date, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from sqlalchemy import case, func, or_, select, text
from sqlalchemy.orm import Session

from .. import config, digest, exports, grades, jobs, logic, mailer, policy, rollover, settings
from ..i18n import team_label
from ..db import get_db
from ..models import (AIJob, Archive, CourseMember, Attempt, AuditLog, EmailLog, EmailToken, LoginFailure, Quiz, Submission, SubmissionFile, Task,
                      User, now)
from ..security import (audit, check_danger, csrf_protect, email_allowed, flash, hash_password, new_token, random_password,
                        require_admin)
from ..sync import sync as run_sync
from ..web import parse_local, render
from ..ctx import course_id as cid

router = APIRouter(prefix='/admin', dependencies=[Depends(csrf_protect)])
ROLE_NAMES = ('admin', 'faculty', 'ta', 'student')


def back(url, request, msg=None, kind='ok'):
    if msg:
        flash(request, msg, kind)
    return RedirectResponse(url, status_code=303)


def active_admins(db):
    return list(db.scalars(select(User).where(User.with_role('admin'), User.active.is_(True))))


# ---------------- dashboard ----------------

@router.get('')
def dashboard(request: Request, user=Depends(require_admin), db: Session = Depends(get_db)):
    users = list(db.scalars(select(User).where(User.demo_env_id.is_(None))))    # 2.4: demo data stays out of real figures
    counts = {r: sum(1 for u in users if u.has(r) and u.active and not (r == 'student' and u.is_preview)) for r in ROLE_NAMES}
    pending = sum(1 for u in users if u.approval == 'pending')
    backups = backup_list()
    sem = settings.get(db, 'semester')
    return render(request, 'admin/dashboard.html', user=user, counts=counts, pending=pending, n_users=len(users),
                  email_ok=config.email_configured(), ai_ok=policy.ai_on(), queue=queue_info(), backups=backups[:1], sem=sem,
                  sync=settings.get(db, 'sync_status') or {}, health=health(db, quick=True), course=policy.get('course'),
                  archives=db.query(Archive).count(), weights_locked=policy.get('weights_locked'),
                  ops=_operations(db, users, pending, backups), recent=_recent_admin(db))


def _operations(db, users, pending, backups):
    """2.3: the institution-level picture and the operational exceptions, each with why it matters and where to fix it."""
    import time
    from datetime import timedelta
    from ..models import Course, CourseMember, EmailLog, TeamInvite, Term
    t = now()
    terms = [x for x in db.scalars(select(Term).where(Term.demo_env_id.is_(None))) if x.phase() == 'current']
    current = [c for c in db.scalars(select(Course).where(Course.term_id.in_([x.id for x in terms] or [-1]), Course.demo_env_id.is_(None)))]
    staff = {c for c, in db.execute(select(CourseMember.course_id).where(CourseMember.role == 'faculty', CourseMember.active.is_(True)))}
    alerts = []
    if pending:
        alerts.append((pending, 'self sign-up' + ('s wait' if pending != 1 else ' waits') + ' for approval: those students cannot use the LMS yet', '/admin/people?status=pending', 'Review'))
    nofac = [c for c in current if c.status == 'active' and c.id not in staff]
    if nofac:
        alerts.append((len(nofac), 'current course offering' + ('s have' if len(nofac) != 1 else ' has') + ' no faculty assigned: ' + ', '.join(c.code for c in nofac[:4]), f'/admin/courses/{nofac[0].id}', 'Assign faculty'))
    draft = [c for c in current if c.status == 'draft']
    if draft:
        alerts.append((len(draft), 'course offering' + ('s are' if len(draft) != 1 else ' is') + ' still a draft in the current term (students cannot see it): ' + ', '.join(c.code for c in draft[:4]), '/admin/courses', 'Review courses'))
    failed = db.scalar(select(func.count()).select_from(EmailLog).where(EmailLog.status == 'failed', EmailLog.at >= t - timedelta(days=7))) or 0
    if failed:
        alerts.append((failed, 'email' + ('s' if failed != 1 else '') + ' failed to send in the last 7 days', '/admin/email', 'See the email log'))
    inv = db.scalar(select(func.count()).select_from(TeamInvite).where(TeamInvite.status == 'pending', TeamInvite.email_status == 'failed')) or 0
    if inv:
        alerts.append((inv, 'open team invitation' + ('s' if inv != 1 else '') + ' could not be emailed (the invitation itself is in the LMS; the student can resend)', '/admin/email', 'See the email log'))
    q = queue_info()
    if q.get('ok') and q.get('failed'):
        alerts.append((q['failed'], 'background job' + ('s' if q['failed'] != 1 else '') + ' failed', '/admin/system', 'Open System'))
    if not backups or (time.time() - backups[0]['mtime']) > 2 * 86400:
        alerts.append((None, 'No database backup in the last 2 days', '/admin/system', 'Open System'))
    act = [u for u in users if u.active]
    def held(u, r):                       # every role the account holds in any course (not just the current course)
        return r in (u.roles or [])
    overview = {'terms': len(terms), 'courses': sum(1 for c in current if c.status == 'active'), 'drafts': len(draft),
                'students': sum(1 for u in act if held(u, 'student') and not u.is_preview), 'faculty': sum(1 for u in act if held(u, 'faculty')),
                'admins': sum(1 for u in act if held(u, 'admin'))}
    return {'alerts': alerts, 'overview': overview, 'term_names': ', '.join(x.name for x in terms) or 'none'}


def _recent_admin(db, n=8):
    from ..models import AuditLog
    return list(db.scalars(select(AuditLog).where(AuditLog.action.notin_(('login', 'logout'))).order_by(AuditLog.at.desc()).limit(n)))


# ---------------- course setup ----------------

@router.get('/course')
def course_page(request: Request, user=Depends(require_admin), db: Session = Depends(get_db)):
    """2.1: the course's identity is edited on Admin > Courses > the course, and weeks and calendar in Course setup.
    This old duplicate page now leads there (LMS audit: one source of truth for course details)."""
    from ..ctx import course_id as _cid
    return RedirectResponse(f'/admin/courses/{_cid()}' if _cid() else '/admin/courses', status_code=303)


@router.post('/weeks')
async def weeks_save(request: Request, user=Depends(require_admin), db: Session = Depends(get_db)):
    form = await request.form()
    n = int(policy.get('calendar')['weeks'])
    out = {}
    for w in range(1, n + 1):
        rel = (form.get(f'release_{w}') or '').strip()
        if rel:
            try:
                rel = date.fromisoformat(rel).isoformat()
            except ValueError:
                return back('/admin/course#weeks', request, f'Week {w}: the release date is not valid.', 'error')
        out[str(w)] = {'visible': bool(form.get(f'visible_{w}')), 'release': rel or None}
    before = policy.get('weeks')
    policy.put(db, 'weeks', out, user)
    audit(db, request, user, 'weeks_settings', 'weeks', before=before, after=out)
    db.commit()
    return back('/admin/course#weeks', request, 'Week visibility saved.')


@router.get('/policies')
def policies_page(request: Request, user=Depends(require_admin)):
    return render(request, 'admin/policies.html', user=user, p=policy.get('policies'), all_ext=config.ALLOWED_EXT + ('csv', 'json', 'html', 'mp4'),
                  budget=policy.UPLOAD_BUDGET_MB, nginx=policy.NGINX_BODY_MB)


@router.post('/policies')
def policies_save(request: Request, graded_attempts: int = Form(1), late_penalty: int = Form(10), max_file_mb: int = Form(10),
                  max_files: int = Form(3), allowed_ext: list[str] = Form(default=[]), timezone: str = Form('Asia/Dhaka'),
                  user=Depends(require_admin), db: Session = Depends(get_db)):
    if graded_attempts not in (1, 2) or not 0 <= late_penalty <= 100 or not 1 <= max_file_mb <= 30 or not 1 <= max_files <= 5:
        return back('/admin/policies', request, 'Attempts 1–2, penalty 0–100%, file size 1–30 MB, files 1–5.', 'error')
    if max_file_mb * max_files > policy.UPLOAD_BUDGET_MB:
        return back('/admin/policies', request, f'{max_files} files × {max_file_mb} MB is more than the server accepts in one upload '
                    f'({policy.UPLOAD_BUDGET_MB} MB; nginx limit {policy.NGINX_BODY_MB} MB).', 'error')
    ext = [e for e in allowed_ext if re.fullmatch(r'[a-z0-9]{1,8}', e) and e not in ('exe', 'bat', 'cmd', 'msi', 'html', 'htm', 'svg')]
    if not ext:
        return back('/admin/policies', request, 'Allow at least one file type.', 'error')
    try:
        ZoneInfo(timezone)
    except Exception:
        return back('/admin/policies', request, 'Unknown time zone (use a name like Asia/Dhaka).', 'error')
    before = policy.get('policies')
    after = dict(graded_attempts=graded_attempts, late_penalty=late_penalty, max_file_mb=max_file_mb, max_files=max_files,
                 allowed_ext=sorted(set(ext)), timezone=timezone)
    policy.put(db, 'policies', after, user)
    audit(db, request, user, 'policies', 'policies', before=before, after=after)
    db.commit()
    return back('/admin/policies', request, 'Policies saved.')


@router.get('/teams')
def teams_page(request: Request, user=Depends(require_admin), db: Session = Depends(get_db)):
    studs = list(db.scalars(select(User).where(User.with_role('student')).order_by(User.team, User.section, User.full_name)))
    names = sorted(set(policy.get('teams')) | {s.team for s in studs if s.team})
    sections = sorted({s.section for s in studs if s.section})
    return render(request, 'admin/teams.html', user=user, students=studs, teams=names, sections=sections,
                  sizes={t: sum(1 for s in studs if s.team == t) for t in names})


@router.post('/teams')
def team_create(request: Request, name: str = Form(''), user=Depends(require_admin), db: Session = Depends(get_db)):
    name = name.strip()[:60]
    if not name:
        return back('/admin/teams', request, 'Give the team a name.', 'error')
    teams = policy.get('teams')
    if name not in teams:
        teams.append(name)
        policy.put(db, 'teams', sorted(teams), user)
        audit(db, request, user, 'team_create', f'team:{name}')
        db.commit()
    return back('/admin/teams', request, f'{team_label(name, "Team")} created.')


@router.post('/teams/rename')
def team_rename(request: Request, old: str = Form(''), new: str = Form(''), user=Depends(require_admin), db: Session = Depends(get_db)):
    old, new = old.strip(), new.strip()[:60]
    if not old or not new:
        return back('/admin/teams', request, 'Give the old and the new name.', 'error')
    n = db.query(CourseMember).filter(CourseMember.course_id == cid(), CourseMember.team == old).update({CourseMember.team: new})
    db.query(Task).filter(Task.course_id == cid(), Task.target_team == old).update({Task.target_team: new})
    teams = [new if t == old else t for t in policy.get('teams')]
    policy.put(db, 'teams', sorted(set(teams + [new])), user)
    audit(db, request, user, 'team_rename', f'team:{old}', new=new, students=n)
    db.commit()
    return back('/admin/teams', request, f'{team_label(old, "Team")} is now {new} ({n} students).')


@router.post('/teams/assign')
async def team_assign(request: Request, user=Depends(require_admin), db: Session = Depends(get_db)):
    form = await request.form()
    changed = []
    for key in form.keys():
        m = re.fullmatch(r'team_(\d+)', key)
        if not m:
            continue
        u = db.get(User, int(m.group(1)))
        if not u or not u.is_student:
            continue
        team = (form.get(key) or '').strip()[:60] or None
        section = (form.get(f'section_{u.id}') or '').strip()[:60] or None
        if (team, section) != (u.team, u.section):
            changed.append({'user': u.username, 'team': [u.team, team], 'section': [u.section, section]})
            u.team, u.section = team, section
    if changed:
        audit(db, request, user, 'team_assign', None, changes=changed)
    db.commit()
    return back('/admin/teams', request, f'{len(changed)} students updated.')


@router.post('/teams/import')
async def team_import(request: Request, file: UploadFile = File(...), user=Depends(require_admin), db: Session = Depends(get_db)):
    raw = (await file.read(1_000_000)).decode('utf-8-sig', errors='replace')
    reader = csv.DictReader(io.StringIO(raw))
    fields = {(f or '').strip().lower() for f in (reader.fieldnames or [])}
    if not ({'email', 'student_id'} & fields) or 'team' not in fields:
        return back('/admin/teams', request, 'The CSV needs an email or student_id column and a team column (section is optional).', 'error')
    done, problems = 0, []
    for i, row in enumerate(reader, start=2):
        row = {(k or '').strip().lower(): (v or '').strip() for k, v in row.items()}
        u = None
        if row.get('email'):
            u = db.scalar(select(User).where(func.lower(User.email) == row['email'].lower()))
        if not u and row.get('student_id'):
            u = db.scalar(select(User).where(User.student_id == row['student_id']))
        if not u or not u.is_student:
            problems.append(f'line {i}: no such student')
            continue
        u.team = row.get('team') or None
        if 'section' in row:
            u.section = row.get('section') or None
        done += 1
    audit(db, request, user, 'team_import', None, updated=done, problems=len(problems))
    db.commit()
    return back('/admin/teams', request, f'{done} students assigned.' + (' Problems: ' + '; '.join(problems[:10]) if problems else ''),
                'error' if problems else 'ok')


@router.get('/grading')
def grading_page(request: Request, user=Depends(require_admin), db: Session = Depends(get_db)):
    w = settings.get(db, 'weights')
    return render(request, 'admin/grading.html', user=user, weights=w, total=sum(x['weight'] for x in w), locked=policy.get('weights_locked'))


@router.post('/grading/lock')
def grading_lock(request: Request, user=Depends(require_admin), db: Session = Depends(get_db)):
    locked = not policy.get('weights_locked')
    policy.put(db, 'weights_locked', locked, user)
    audit(db, request, user, 'weights_lock' if locked else 'weights_unlock', 'weights')
    db.commit()
    return back('/admin/grading', request, 'Weighting is now ' + ('locked: only admins can change it.' if locked else 'open to teachers.'))


@router.get('/rollover')
def rollover_page(request: Request, user=Depends(require_admin), db: Session = Depends(get_db)):
    archives = list(db.scalars(select(Archive).order_by(Archive.id.desc())))
    label = policy.get('course').get('semester_label')
    return render(request, 'admin/rollover.html', user=user, archives=archives, label=label,
                  counts={'attempts': db.query(Attempt).join(Quiz, Quiz.id == Attempt.quiz_id).filter(Quiz.course_id == cid()).count(),
                          'submissions': db.query(Submission).join(Task, Task.id == Submission.task_id).filter(Task.course_id == cid()).count(),
                          'tasks': db.query(Task).filter(Task.course_id == cid()).count(),
                          'students': db.query(User).filter(User.class_member(), User.active.is_(True)).count()})


@router.post('/rollover')
def rollover_run(request: Request, new_label: str = Form(''), password: str = Form(''), typed: str = Form(''), code: str = Form(''),
                 user=Depends(require_admin), db: Session = Depends(get_db)):
    old = policy.get('course').get('semester_label') or 'semester'
    new_label = new_label.strip()[:40]
    if not new_label or new_label == old:
        return back('/admin/rollover', request, 'Give the new semester a name different from the current one.', 'error')
    err = check_danger(user, password, typed, f'ROLLOVER {old}', code)
    if err:
        audit(db, request, user, 'rollover_refused', None, reason=err)
        db.commit()
        return back('/admin/rollover', request, err, 'error')
    arch, new = rollover.rollover(db, request, user, new_label)
    from ..security import switch_course
    switch_course(request, db, new.id)
    policy.clear()
    jobs.cache_clear('analysis')
    return back('/admin/rollover', request, f'{old} archived ({arch.size // 1024} KB) and kept read-only. The course now runs in {new_label} '
                f'as a new offering (join code {new.join_code}); enrol this term\'s students there.')


@router.get('/archives/{aid}')
def archive_download(aid: int, request: Request, user=Depends(require_admin), db: Session = Depends(get_db)):
    a = db.get(Archive, aid)
    if not a or not os.path.isfile(a.path):
        raise HTTPException(404)
    audit(db, request, user, 'archive_download', f'archive:{aid}')
    db.commit()
    return FileResponse(a.path, media_type='application/zip', filename=os.path.basename(a.path))


# ---------------- people ----------------

def people_query(db, q='', role='', team='', status='', verified='', login=''):
    stmt = select(User).where(User.demo_env_id.is_(None))      # 2.4: demo personas are not people of the institution
    if q:
        like = f'%{q.lower()}%'
        stmt = stmt.where(or_(func.lower(User.username).like(like), func.lower(User.email).like(like), func.lower(User.full_name).like(like),
                              func.lower(User.student_id).like(like)))
    if role in ROLE_NAMES:
        stmt = stmt.where(User.roles.any(role))            # 2.3: People is institution-wide: any course
    if role == 'preview':
        stmt = stmt.where(User.is_preview.is_(True))
    if team:
        stmt = stmt.where(User.team == team)
    if status == 'active':
        stmt = stmt.where(User.active.is_(True))
    elif status == 'inactive':
        stmt = stmt.where(User.active.is_(False), User.approval != 'pending')
    elif status == 'pending':
        stmt = stmt.where(User.approval == 'pending')
    if verified in ('yes', 'no'):
        stmt = stmt.where(User.email_verified.is_(verified == 'yes'))
    if login == 'never':
        stmt = stmt.where(User.last_login_at.is_(None))
    elif login == '7d':
        stmt = stmt.where(User.last_login_at < now() - timedelta(days=7))
    return list(db.scalars(stmt.order_by(User.full_name)))


@router.get('/people')
def people(request: Request, q: str = '', role: str = '', team: str = '', status: str = '', verified: str = '', login: str = '', page: int = 1,
           user=Depends(require_admin), db: Session = Depends(get_db)):
    from ..web import paginate
    allrows = people_query(db, q.strip(), role, team, status, verified, login)
    pg = paginate(len(allrows), page)                                # 2.13.1 (staff F12): pages of 100
    rows = allrows[pg['start']:pg['end']]
    teams = sorted({u.team for u in db.scalars(select(User)) if u.team})
    locked = {lf for lf, in db.execute(select(LoginFailure.username).where(LoginFailure.at > now() - timedelta(minutes=config.LOGIN_WINDOW_MIN))
                                       .group_by(LoginFailure.username).having(func.count() >= config.LOGIN_MAX_PER_USER))}
    return render(request, 'admin/people.html', user=user, rows=rows, pg=pg, f=dict(q=q, role=role, team=team, status=status, verified=verified, login=login),
                  teams=teams, roles=ROLE_NAMES, locked=locked, email_ok=config.email_configured())


@router.get('/people.csv')
def people_csv(request: Request, user=Depends(require_admin), db: Session = Depends(get_db)):
    buf = io.StringIO()
    w = exports.SafeWriter(buf)
    w.writerow(['username', 'email', 'name', 'student_id', 'roles', 'team', 'section', 'active', 'approval', 'email_verified', 'preview',
                'created', 'last_login'])
    for u in db.scalars(select(User).order_by(User.id)):
        w.writerow([u.username, u.email or '', u.full_name, u.student_id or '', ','.join(u.roles), u.team or '', u.section or '', u.active,
                    u.approval, u.email_verified, u.is_preview, u.created_at, u.last_login_at or ''])
    audit(db, request, user, 'people_export', None)
    db.commit()
    return Response(buf.getvalue(), media_type='text/csv; charset=utf-8', headers={'Content-Disposition': 'attachment; filename="people.csv"'})


def privileged(u):
    """2.12.17 (M-5): accounts whose password reset needs the acting admin's step-up (admins, faculty, TAs)."""
    return bool(set(u.roles or []) & {'admin', 'faculty', 'ta'}) or bool(getattr(u, 'mfa_enabled', False))


def get_person(db, uid):
    u = db.get(User, uid)
    if not u:
        raise HTTPException(404)
    return u


@router.get('/people/{uid}')
def person(uid: int, request: Request, user=Depends(require_admin), db: Session = Depends(get_db)):
    u = get_person(db, uid)
    logs = list(db.scalars(select(AuditLog).where(or_(AuditLog.target == f'user:{u.id}', AuditLog.actor_id == u.id)).order_by(AuditLog.id.desc()).limit(30)))
    fails = db.query(LoginFailure).filter(func.lower(LoginFailure.username).in_([u.username.lower(), (u.email or '').lower()])).count()
    return render(request, 'admin/person.html', user=user, u=u, logs=logs, fails=fails, roles=ROLE_NAMES, owner=policy.is_owner(u), privileged=privileged(u), now=now(),
                  email_ok=config.email_configured())


def _send_invite(db, u, purpose_label='invite'):
    raw = new_token(db, u, 'reset', 7 * 24 * 60, {'invite': True})
    db.commit()
    jobs.enqueue('app.tasks.send_email', u.email, 'Your account on ' + mailer.site_name(), 'invite',
                 {'name': u.full_name, 'username': u.username, 'link': f'{config.SITE_URL}/reset?token={raw}', 'roles': ', '.join(u.roles)})


@router.post('/people/add')
def person_add(request: Request, full_name: str = Form(''), email: str = Form(''), role: str = Form('faculty'),
               user=Depends(require_admin), db: Session = Depends(get_db)):
    email = email.strip().lower()
    if role not in ('faculty', 'ta'):
        return back('/admin/people', request, 'Add faculty or TA accounts here; grant admin on the person\'s page.', 'error')
    if not full_name.strip() or not email_allowed(email):
        return back('/admin/people', request, 'Give a name and an email at an allowed domain.', 'error')
    from .. import courses
    ex = db.scalar(select(User).where(or_(func.lower(User.email) == email, func.lower(User.username) == email)))
    if ex:
        if not cid():
            return back('/admin/people', request, 'Someone already uses that email.', 'error')
        courses.enrol(db, ex, cid(), role)
        audit(db, request, user, 'staff_link', f'user:{ex.id}', role=role, course=cid())
        db.commit()
        return back(f'/admin/people/{ex.id}', request, f'{ex.full_name} already had an account and is now {role} in this course.')
    pw = random_password()
    u = User(username=email, email=email, full_name=full_name.strip()[:200], role=role, roles=[role], password_hash=hash_password(pw),
             must_change_password=True)
    db.add(u)
    db.flush()
    if cid():
        courses.enrol(db, u, cid(), role)
    audit(db, request, user, 'staff_create', f'user:{u.id}', username=email, role=role, invite=config.email_configured())
    db.commit()
    if config.email_configured():
        _send_invite(db, u)
        return back(f'/admin/people/{u.id}', request, f'{u.full_name} added. An invitation link was emailed to {email} (valid 7 days).')
    return render(request, 'teacher/new_passwords.html', user=user, rows=[(u, pw)], title='Account added (email is not configured, so give this first password in person)')


@router.post('/people/{uid}/roles')
async def person_roles(uid: int, request: Request, user=Depends(require_admin), db: Session = Depends(get_db)):
    u = get_person(db, uid)
    form = await request.form()
    new = sorted({r for r in ROLE_NAMES if form.get(f'role_{r}')})
    old = sorted(u.roles)
    if not new:
        return back(f'/admin/people/{uid}', request, 'A person needs at least one role.', 'error')
    admin_change = ('admin' in old) != ('admin' in new)
    if admin_change:
        err = check_danger(user, form.get('password') or '', form.get('typed') or '', f'CHANGE ADMIN {u.username}', form.get('code') or '')
        if err:
            return back(f'/admin/people/{uid}', request, f'Changing who is an admin needs your password and the typed confirmation. {err}', 'error')
    if 'admin' in old and 'admin' not in new:
        if policy.is_owner(u):
            return back(f'/admin/people/{uid}', request, 'The owner admin can never lose the admin role.', 'error')
        if u.active and len(active_admins(db)) <= 1:
            return back(f'/admin/people/{uid}', request, 'This is the last admin: make someone else an admin first.', 'error')
    from .. import courses
    if cid():        # faculty, TA and student are roles in the current course; admin is global
        have = u.course_roles(cid())
        for r in courses.COURSE_ROLES:
            if r in new and r not in have:
                courses.enrol(db, u, cid(), r)
            elif r not in new and r in have:
                courses.unenrol(db, u, cid(), r)
    if cid():
        courses.sync_roles(u, db)
        u.roles = sorted(set(r for r in u.roles if r != 'admin') | ({'admin'} if 'admin' in new else set())) or ['student']
    else:
        u.roles = new
    u.role = 'admin' if 'admin' in u.roles else ('faculty' if 'faculty' in u.roles else u.roles[0])
    u.session_version += 1
    audit(db, request, user, 'roles_change', f'user:{u.id}', before=old, after=new)
    db.commit()
    return back(f'/admin/people/{uid}', request, 'Roles are now: ' + ', '.join(new) + '. The person must log in again.')


@router.post('/people/{uid}/active')
def person_active(uid: int, request: Request, user=Depends(require_admin), db: Session = Depends(get_db)):
    u = get_person(db, uid)
    if u.active:
        if policy.is_owner(u):
            return back(f'/admin/people/{uid}', request, 'The owner admin can never be deactivated.', 'error')
        if u.has('admin') and len(active_admins(db)) <= 1:
            return back(f'/admin/people/{uid}', request, 'This is the last active admin.', 'error')
    u.active = not u.active
    if u.active and u.approval == 'pending':
        u.approval = 'approved'
    u.session_version += 1
    audit(db, request, user, 'user_activate' if u.active else 'user_deactivate', f'user:{u.id}')
    db.commit()
    return back(f'/admin/people/{uid}', request, 'Account is now ' + ('active.' if u.active else 'deactivated.'))


@router.post('/people/{uid}/delete')
def person_delete(uid: int, request: Request, password: str = Form(''), typed: str = Form(''), code: str = Form(''), user=Depends(require_admin), db: Session = Depends(get_db)):
    """Only accounts that never did anything (no attempts or submissions) can be deleted; otherwise deactivate."""
    u = get_person(db, uid)
    if policy.is_owner(u) or u.id == user.id:
        return back(f'/admin/people/{uid}', request, 'This account cannot be deleted.', 'error')
    if u.has('admin') and len(active_admins(db)) <= 1:
        return back(f'/admin/people/{uid}', request, 'This is the last admin.', 'error')
    if db.query(Attempt).filter(Attempt.user_id == u.id).count() or db.query(Submission).filter(Submission.user_id == u.id).count():
        return back(f'/admin/people/{uid}', request, 'This person has work in the system: deactivate the account instead.', 'error')
    err = check_danger(user, password, typed, f'DELETE {u.username}', code)
    if err:
        return back(f'/admin/people/{uid}', request, err, 'error')
    audit(db, request, user, 'user_delete', f'user:{u.id}', username=u.username)
    db.delete(u)
    db.commit()
    return back('/admin/people', request, 'Account deleted.')


@router.post('/people/{uid}/reset')
def person_reset(uid: int, request: Request, mode: str = Form('otp'), password: str = Form(''), typed: str = Form(''), code: str = Form(''),
                 user=Depends(require_admin), db: Session = Depends(get_db)):
    u = get_person(db, uid)
    if policy.is_owner(u) and not policy.is_owner(user):
        return back(f'/admin/people/{uid}', request, 'Only the owner can reset the owner\'s password (use "Forgot password").', 'error')
    if privileged(u) and u.id != user.id:      # 2.12.17 (M-5): taking over a staff account needs the admin's password and code
        err = check_danger(user, password, typed, f'RESET {u.username}', code)
        if err:
            return back(f'/admin/people/{uid}', request, err, 'error')
    if mode == 'email':
        if not config.email_configured() or not u.email:
            return back(f'/admin/people/{uid}', request, 'Email is not configured, or this person has no email.', 'error')
        raw = new_token(db, u, 'reset', config.RESET_MINUTES)
        audit(db, request, user, 'password_reset_link', f'user:{u.id}')
        db.commit()
        jobs.enqueue('app.tasks.send_email', u.email, 'Reset your password for ' + mailer.site_name(), 'reset',
                     {'name': u.full_name, 'username': u.username, 'link': f'{config.SITE_URL}/reset?token={raw}', 'minutes': config.RESET_MINUTES})
        return back(f'/admin/people/{uid}', request, f'A reset link was emailed to {u.email}.')
    pw = random_password()
    u.password_hash, u.must_change_password = hash_password(pw), True
    u.session_version += 1
    audit(db, request, user, 'password_reset', f'user:{u.id}', username=u.username)
    db.commit()
    from .. import notices
    notices.send(u, 'Your password was reset by an administrator', 'You were given a temporary password and must choose a new one when you sign in.', request)
    return render(request, 'teacher/new_passwords.html', user=user, rows=[(u, pw)], title='Password reset')


@router.post('/people/{uid}/signout')
def person_signout(uid: int, request: Request, user=Depends(require_admin), db: Session = Depends(get_db)):
    """2.8: end every session of this person (the session version changes); the password is not touched."""
    u = get_person(db, uid)
    if policy.is_owner(u) and not policy.is_owner(user):
        return back(f'/admin/people/{uid}', request, 'Only the owner can sign the owner out.', 'error')
    u.session_version += 1
    audit(db, request, user, 'sign_out_everywhere', f'user:{u.id}')
    db.commit()
    msg = 'You are signed out everywhere, here too.' if u.id == user.id else f'{u.full_name} is signed out everywhere.'
    return back(f'/admin/people/{uid}', request, msg)


@router.post('/people/{uid}/unlock')
def person_unlock(uid: int, request: Request, user=Depends(require_admin), db: Session = Depends(get_db)):
    u = get_person(db, uid)
    if policy.is_owner(u) and not policy.is_owner(user):
        return back(f'/admin/people/{uid}', request, 'Only the owner can unlock the owner.', 'error')
    n = db.query(LoginFailure).filter(func.lower(LoginFailure.username).in_([u.username.lower(), (u.email or '').lower(), f'mfa:{u.id}'])).delete(synchronize_session=False)
    was_locked = u.mfa_locked_until is not None or bool(u.mfa_failures)
    u.mfa_failures, u.mfa_locked_until = 0, None        # 2.12.17 (M-1): also the second-step counter and lock
    audit(db, request, user, 'login_unlock', f'user:{u.id}', cleared=n, mfa_unlocked=was_locked)
    db.commit()
    return back(f'/admin/people/{uid}', request, f'Login unlocked ({n} failed tries cleared).')


@router.post('/people/{uid}/resend')
def person_resend(uid: int, request: Request, user=Depends(require_admin), db: Session = Depends(get_db)):
    u = get_person(db, uid)
    if not config.email_configured() or not u.email:
        return back(f'/admin/people/{uid}', request, 'Email is not configured, or this person has no email.', 'error')
    if u.email_verified:
        return back(f'/admin/people/{uid}', request, 'This email is already confirmed.', 'error')
    raw = new_token(db, u, 'verify', config.VERIFY_HOURS * 60)
    audit(db, request, user, 'verification_resend', f'user:{u.id}')
    db.commit()
    jobs.enqueue('app.tasks.send_email', u.email, 'Confirm your email for ' + mailer.site_name(), 'verify',
                 {'name': u.full_name, 'link': f'{config.SITE_URL}/verify?token={raw}', 'hours': config.VERIFY_HOURS, 'pending': u.approval == 'pending'})
    return back(f'/admin/people/{uid}', request, f'Verification email sent again to {u.email}.')


@router.post('/people/{uid}/edit')
def person_edit(uid: int, request: Request, full_name: str = Form(''), email: str = Form(''), student_id: str = Form(''),
                user=Depends(require_admin), db: Session = Depends(get_db)):
    u = get_person(db, uid)
    email, student_id, full_name = email.strip().lower(), student_id.strip()[:40], full_name.strip()[:200]
    if policy.is_owner(u) and email != (u.email or '').lower():
        return back(f'/admin/people/{uid}', request, 'The owner\'s email is fixed (OWNER_ADMIN_EMAIL on the server).', 'error')
    if not full_name or (email and not email_allowed(email)):
        return back(f'/admin/people/{uid}', request, 'Give a name and an email at an allowed domain.', 'error')
    if email and db.scalar(select(User).where(func.lower(User.email) == email, User.id != u.id)):
        return back(f'/admin/people/{uid}', request, 'Someone else uses that email.', 'error')
    if student_id and (db.scalar(select(User).where(User.student_id == student_id, User.id != u.id))
                       or db.scalar(select(User).where(User.student_id_default == student_id, User.id != u.id))):
        return back(f'/admin/people/{uid}', request, 'Someone else has that student ID.', 'error')
    before = {'full_name': u.full_name, 'email': u.email, 'student_id': u.student_id, 'username': u.username}
    if email and email != (u.email or ''):
        if u.username == u.email or not u.username:
            u.username = email
        u.email, u.email_verified = email, False
    u.full_name, u.student_id = full_name, student_id or None
    audit(db, request, user, 'person_edit', f'user:{u.id}', before=before,
          after={'full_name': u.full_name, 'email': u.email, 'student_id': u.student_id, 'username': u.username})
    db.commit()
    return back(f'/admin/people/{uid}', request, 'Saved.')


@router.post('/people/{uid}/approve')
def person_approve(uid: int, request: Request, user=Depends(require_admin), db: Session = Depends(get_db)):
    u = get_person(db, uid)
    if u.approval != 'pending':
        raise HTTPException(404)
    u.approval, u.active = 'approved', True
    audit(db, request, user, 'signup_approve', f'user:{u.id}', email=u.email, verified=u.email_verified)
    db.commit()
    return back('/admin/people?status=pending', request, f'{u.full_name} approved.')


@router.post('/people/{uid}/reject')
def person_reject(uid: int, request: Request, user=Depends(require_admin), db: Session = Depends(get_db)):
    u = get_person(db, uid)
    if u.approval != 'pending':
        raise HTTPException(404)
    audit(db, request, user, 'signup_reject', f'user:{u.id}', email=u.email)
    db.delete(u)
    db.commit()
    return back('/admin/people?status=pending', request, 'Sign-up removed.')


@router.post('/view-as/{uid}')
def view_as(uid: int, request: Request, user=Depends(require_admin), db: Session = Depends(get_db)):
    u = get_person(db, uid)
    if not u.is_student:
        return back(f'/admin/people/{uid}', request, 'You can only view as a student.', 'error')
    request.session['view_as'] = u.id
    audit(db, request, user, 'view_as_start', f'user:{u.id}', username=u.username)
    db.commit()
    return RedirectResponse('/student', status_code=303)


@router.post('/view-as-stop')
def view_as_stop(request: Request, user=Depends(require_admin), db: Session = Depends(get_db)):
    uid = request.session.pop('view_as', None)
    if uid:
        audit(db, request, user, 'view_as_stop', f'user:{uid}')
        db.commit()
    return RedirectResponse(f'/admin/people/{uid}' if uid else '/admin/people', status_code=303)


# ---------------- access and sign-up ----------------

@router.get('/access')
def access_page(request: Request, user=Depends(require_admin)):
    return render(request, 'admin/access.html', user=user, a=policy.get('access'), email_ok=config.email_configured())


@router.post('/access')
def access_save(request: Request, signup_open: str = Form(''), domains: str = Form(''), subdomains: str = Form(''), auto_link_roster: str = Form(''),
                session_minutes: int = Form(720), user=Depends(require_admin), db: Session = Depends(get_db)):
    def parse(textv):
        return sorted({d.strip().lower().lstrip('@') for d in re.split(r'[,\s]+', textv) if d.strip()})
    doms, subs = parse(domains), parse(subdomains)
    if not doms or any(not re.fullmatch(r'[a-z0-9-]+(\.[a-z0-9-]+)+', d) for d in doms + subs):
        return back('/admin/access', request, 'Domains must look like gmail.com (at least one).', 'error')
    if not 15 <= session_minutes <= 60 * 24 * 14:
        return back('/admin/access', request, 'Session timeout: 15 minutes to 14 days.', 'error')
    before = policy.get('access')
    after = {'signup_open': bool(signup_open), 'domains': doms, 'subdomains': subs, 'auto_link_roster': bool(auto_link_roster),
             'session_minutes': session_minutes}
    policy.put(db, 'access', after, user)
    audit(db, request, user, 'access_settings', 'access', before=before, after=after)
    db.commit()
    return back('/admin/access', request, 'Access settings saved.')


@router.post('/access/logout-all')
def logout_all(request: Request, confirm: str = Form(''), user=Depends(require_admin), db: Session = Depends(get_db)):
    if confirm != 'yes':
        return back('/admin/access', request, 'Tick the box to confirm.', 'error')
    n = db.query(User).update({User.session_version: User.session_version + 1, User.mfa_pending: None}, synchronize_session=False)   # 2.12.17 (M-2)
    audit(db, request, user, 'logout_all', None, users=n)
    db.commit()
    return RedirectResponse('/login', status_code=303)


# ---------------- communication ----------------

TEMPLATES = {
    'verify': ('Confirm your email', {'name': 'Rahim Uddin', 'link': '#', 'hours': 24, 'pending': True}),
    'reset': ('Reset your password', {'name': 'Rahim Uddin', 'username': 'rahim@gmail.com', 'link': '#', 'minutes': 60}),
    'invite': ('Your account', {'name': 'Md. Shamim Hossain', 'username': 'teacher@orangebd.com', 'link': '#', 'roles': 'faculty'}),
    'announcement': ('Announcement', {'title': 'Lab moved to Room 301', 'body': 'This week\'s lab is in Room 301.', 'author': 'Course team', 'when': 'today'}),
    'test': ('Test email', {'who': 'Admin'}),
}


@router.get('/email')
def email_page(request: Request, user=Depends(require_admin), db: Session = Depends(get_db)):
    log = list(db.scalars(select(EmailLog).order_by(EmailLog.id.desc()).limit(100)))
    return render(request, 'admin/email.html', user=user, dg=settings.get(db, 'digest'), sem=settings.get(db, 'semester'),
                  email_ok=config.email_configured(), smtp_user=config.SMTP_USER, allowlist=config.MAIL_ALLOWLIST, log=log,
                  templates_=list(TEMPLATES) + ['digest'], in_semester=digest.in_semester(db))


@router.post('/email/digest')
def email_digest(request: Request, time: str = Form('08:00'), recipients: str = Form(''), enabled: str = Form(''),
                 user=Depends(require_admin), db: Session = Depends(get_db)):
    if not re.fullmatch(r'([01]\d|2[0-3]):[0-5]\d', time):
        return back('/admin/email', request, 'Send time must look like 08:00.', 'error')
    rcp = sorted({r.strip().lower() for r in re.split(r'[,\s]+', recipients) if r.strip()})
    if any(not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', r) for r in rcp):
        return back('/admin/email', request, 'Recipients must be email addresses.', 'error')
    dg = settings.get(db, 'digest')
    before = dict(dg)
    owner = config.OWNER_ADMIN_EMAIL
    if owner and owner in rcp and owner not in (before.get('recipients') or []) and not policy.is_owner(user):
        return back('/admin/email', request, f'Only {owner} can add {owner} to the digest.', 'error')
    dg.update(time=time, recipients=rcp, enabled=bool(enabled))
    settings.put(db, 'digest', dg, user)
    audit(db, request, user, 'digest_settings', 'digest', before=before, after=dg)
    db.commit()
    return back('/admin/email', request, 'Digest settings saved.')


@router.post('/email/test')
def email_test(request: Request, user=Depends(require_admin), db: Session = Depends(get_db)):
    if not config.email_configured() or not user.email:
        return back('/admin/email', request, 'Email is not configured, or your account has no email.', 'error')
    jobs.enqueue('app.tasks.send_email', user.email, 'Test email from ' + mailer.site_name(), 'test', {'who': user.full_name})
    audit(db, request, user, 'email_test', None, to=user.email)
    db.commit()
    return back('/admin/email', request, f'Test email queued to {user.email} only.')


@router.post('/email/digest-to-me')
def email_digest_me(request: Request, user=Depends(require_admin), db: Session = Depends(get_db)):
    if not config.email_configured() or not user.email:
        return back('/admin/email', request, 'Email is not configured, or your account has no email.', 'error')
    jobs.enqueue('app.tasks.send_digest', True, user.email, cid(), timeout=config.AI_TIMEOUT + 120)
    audit(db, request, user, 'digest_test', None, to=user.email)
    db.commit()
    return back('/admin/email', request, f'Today\'s digest queued to {user.email} only.')


@router.get('/email/preview/{name}', response_class=HTMLResponse)
def email_preview(name: str, user=Depends(require_admin), db: Session = Depends(get_db)):
    from ..web import templates
    if name == 'digest':
        subject, ctx = 'Daily digest', dict(digest.build(db, use_ai=False), name='Shamim')
    elif name in TEMPLATES:
        subject, ctx = TEMPLATES[name]
    else:
        raise HTTPException(404)
    html = templates.get_template(f'email/{name}.html').render(cid_mbstu='x', cid_obd='y', subject=subject, site_url=config.SITE_URL, site_name=mailer.site_name(), **ctx)
    html = html.replace('cid:x', '/static/mbstu-logo.png').replace('cid:y', '/static/orangebd-logo.png')
    return HTMLResponse(html, headers={'Content-Security-Policy': "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'"})


# ---------------- content ----------------

@router.get('/content')
def content_page(request: Request, user=Depends(require_admin), db: Session = Depends(get_db)):
    quizzes = list(db.scalars(select(Quiz).where(Quiz.course_id == cid(), Quiz.present.is_(True))))
    counts = dict(db.execute(select(Attempt.quiz_id, func.count()).where(Attempt.status == 'submitted').group_by(Attempt.quiz_id)).all())
    grid = {w: {'graded': None, 1: None, 2: None, 3: None} for w in policy.units()}
    for q in quizzes:
        if 1 <= q.week <= policy.n_units():
            grid[q.week]['graded' if q.kind == 'graded' else q.set_no] = {'q': q, 'state': logic.quiz_state(q), 'n': counts.get(q.id, 0)}
    tasks = list(db.scalars(select(Task).where(Task.course_id == cid()).order_by(Task.week, Task.id)))
    tcounts = dict(db.execute(select(Submission.task_id, func.count()).group_by(Submission.task_id)).all())
    return render(request, 'admin/content.html', user=user, grid=grid, tasks=tasks, tcounts=tcounts, sync=settings.get(db, 'sync_status') or {},
                  week_open={w: policy.week_open(w) for w in policy.units()})


@router.post('/content/bulk')
def content_bulk(request: Request, action: str = Form(''), week: str = Form('all'), kind: str = Form('all'), user=Depends(require_admin),
                 db: Session = Depends(get_db)):
    if action not in ('lock', 'unlock'):
        raise HTTPException(400)
    stmt = select(Quiz).where(Quiz.course_id == cid(), Quiz.present.is_(True))
    if week != 'all':
        stmt = stmt.where(Quiz.week == int(week))
    if kind in ('graded', 'practice'):
        stmt = stmt.where(Quiz.kind == kind)
    qs = list(db.scalars(stmt))
    from .. import quizfmt as _qf
    if action == 'unlock':      # 2.6.3: AI-drafted sets and sets that fail their checks are unlocked one by one, after review
        held = [q for q in qs if (q.content or {}).get('ai_draft') or (q.source != 'repo' and _qf.validate(q.content, q.kind)[0])]
        qs = [q for q in qs if q not in held]
    else:
        held = []
    for q in qs:
        q.locked = action == 'lock'
        q.updated_at = now()
    audit(db, request, user, f'bulk_{action}', None, week=week, kind=kind, quizzes=[q.key for q in qs], held=[q.key for q in held])
    db.commit()
    return back('/admin/content', request, f'{len(qs)} quizzes {action}ed.' + (f' {len(held)} held for individual review (AI drafts or failing checks).' if held else ''))


@router.post('/content/void')
def content_void(request: Request, quiz_id: int = Form(0), reason: str = Form(''), password: str = Form(''), typed: str = Form(''), code: str = Form(''),
                 user=Depends(require_admin), db: Session = Depends(get_db)):
    q = db.get(Quiz, quiz_id)
    if not q:
        raise HTTPException(404)
    if len(reason.strip()) < 5:
        return back('/admin/content', request, 'Give a reason (5 characters or more).', 'error')
    err = check_danger(user, password, typed, f'VOID {q.key}', code)
    if err:
        return back('/admin/content', request, err, 'error')
    n = 0
    for aid in list(db.scalars(select(Attempt.id).where(Attempt.quiz_id == q.id, Attempt.status != 'voided'))):
        if logic.void_attempt(db, aid, user, f'Voided by admin: {reason.strip()}')[0]:
            n += 1
    audit(db, request, user, 'bulk_void', f'quiz:{q.key}', reason=reason.strip(), voided=n)
    db.commit()
    return back('/admin/content', request, f'{n} attempts on {q.key} voided.')


@router.post('/content/sync')
def content_sync(request: Request, user=Depends(require_admin), db: Session = Depends(get_db)):
    lines = []
    problems = run_sync(db, log=lines.append)
    audit(db, request, user, 'content_sync', None, problems=problems, changes=len(lines))
    db.commit()
    return back('/admin/content', request, 'Synced. ' + ('; '.join(lines) if lines else 'Nothing changed.'), 'error' if problems else 'ok')


# ---------------- AI ----------------

def llm_status(url):
    if not url:
        return {'state': 'not configured'}
    try:
        with urllib.request.urlopen(url.rstrip('/') + '/props', timeout=3) as r:
            props = json.loads(r.read().decode())
        return {'state': 'asleep (model unloaded)' if props.get('is_sleeping') else 'loaded',
                'model': os.path.basename(str(props.get('model_path') or ''))}
    except Exception as e:
        return {'state': f'not reachable ({type(e).__name__})'}


def queue_info():
    q = jobs.queue()
    if q is None:
        return {'ok': False}
    try:
        from rq.registry import FailedJobRegistry, StartedJobRegistry
        return {'ok': True, 'queued': q.count, 'running': StartedJobRegistry(queue=q).count, 'failed': FailedJobRegistry(queue=q).count}
    except Exception as e:
        return {'ok': False, 'error': str(e)[:120]}


@router.get('/ai')
def ai_page(request: Request, user=Depends(require_admin), db: Session = Depends(get_db)):
    since = now() - timedelta(days=30)
    stats = []
    for kind, n, avg, failed in db.execute(select(AIJob.kind, func.count(), func.avg(func.extract('epoch', AIJob.finished_at - AIJob.created_at)),
                                                  func.sum(case((AIJob.status == 'failed', 1), else_=0)))
                                           .where(AIJob.created_at > since).group_by(AIJob.kind)):
        stats.append({'kind': kind, 'n': n, 'avg': round(avg or 0, 1), 'failed': failed or 0})
    return render(request, 'admin/ai.html', user=user, a=policy.get('ai'), features=policy.AI_FEATURES, llm=llm_status(config.LLM_URL),
                  embed=llm_status(config.EMBED_URL), queue=queue_info(), stats=stats, configured=config.ai_configured(),
                  marker=policy.get('llm_model'), models=host_models(), model_req=model_request())


MODEL_FILE = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,120}\.gguf')


def host_models():
    """Chat model files present on the server (listed by the host's status script); embedding models left out."""
    try:
        with open(config.HOST_STATUS_FILE) as fh:
            ms = json.load(fh).get('models') or []
    except (OSError, ValueError):
        ms = []
    return [m for m in ms if MODEL_FILE.fullmatch(str(m.get('file', ''))) and 'embed' not in m['file'].lower()]


def model_request():
    try:
        with open(os.path.join(config.HOST_BACKUPS_DIR, '.model-requested')) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


@router.post('/ai/model')
def ai_model(request: Request, file: str = Form(''), prompt: str = Form('auto'), password: str = Form(''), typed: str = Form(''), code: str = Form(''),
             user=Depends(require_admin), db: Session = Depends(get_db)):
    """Switch the AI marker model: one change, admin only. The host swaps the model within a minute (deploy/model.sh)."""
    names = {m['file'] for m in host_models()}
    if file not in names:
        return back('/admin/ai', request, 'Choose one of the model files on the server.', 'error')
    err = check_danger(user, password, typed, 'SWITCH MODEL', code)
    if err:
        return back('/admin/ai', request, err, 'error')
    alias = re.sub(r'(?i)[-.]?(q\d[_a-z0-9]*|f16|f32|bf16)?\.gguf$', '', file).lower()[:60] or 'model'
    from .. import ai as _ai
    prompt = prompt if prompt in _ai.PROMPTS else ('compact' if 'qwen3' in alias else 'rubric')
    before = policy.get('llm_model')
    try:
        with open(os.path.join(config.HOST_BACKUPS_DIR, '.model-requested'), 'w') as fh:
            json.dump({'file': file, 'alias': alias, 'prompt': prompt, 'by': user.username, 'at': now().isoformat()}, fh)
    except OSError:
        return back('/admin/ai', request, 'The server folder for this request is not available in this installation.', 'error')
    policy.put(db, 'llm_model', {'file': file, 'alias': alias, 'prompt': prompt}, user)
    audit(db, request, user, 'ai_model_switch', 'llm_model', before=before, after={'file': file, 'alias': alias, 'prompt': prompt})
    db.commit()
    return back('/admin/ai', request, f'Marker model set to {file} with the {prompt} prompt. The server loads it within a minute; jobs already queued '
                'use the new model once it is loaded. Results always record which model marked them.')


@router.post('/ai')
async def ai_save(request: Request, user=Depends(require_admin), db: Session = Depends(get_db)):
    form = await request.form()
    before = policy.get('ai')
    after = {'enabled': bool(form.get('enabled')), 'draft_only': bool(form.get('draft_only')),
             'features': {k: bool(form.get(f'f_{k}')) for k in policy.AI_FEATURES}}
    policy.put(db, 'ai', after, user)
    audit(db, request, user, 'ai_policy', 'ai', before=before, after=after)
    db.commit()
    return back('/admin/ai', request, 'AI settings saved.')


# ---------------- system ----------------

def backup_list():
    d = config.HOST_BACKUPS_DIR
    try:
        files = [f for f in os.listdir(d) if f.startswith('lms-') and f.endswith('.dump')]
    except OSError:
        return []
    out = []
    for f in sorted(files, reverse=True):
        st = os.stat(os.path.join(d, f))
        out.append({'name': f, 'size': st.st_size, 'mtime': st.st_mtime})
    return out


def meminfo():
    try:
        vals = {}
        for line in open('/proc/meminfo'):
            k, v = line.split(':', 1)
            vals[k] = int(v.split()[0]) * 1024
        return {'total': vals['MemTotal'], 'available': vals['MemAvailable'], 'swap_total': vals.get('SwapTotal', 0),
                'swap_used': vals.get('SwapTotal', 0) - vals.get('SwapFree', 0)}
    except Exception:
        return None


def dir_size(path):
    total = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total


def health(db, quick=False):
    h = {'app': 'ok'}
    try:
        db.execute(text('select 1'))
        h['db'] = 'ok'
    except Exception as e:
        h['db'] = f'error: {type(e).__name__}'
    r = jobs.redis()
    try:
        h['redis'] = 'ok' if r and r.ping() else 'not configured'
    except Exception as e:
        h['redis'] = f'error: {type(e).__name__}'
    try:
        from rq import Worker
        ws = Worker.all(connection=r) if r else []
        h['worker'] = f'ok ({len(ws)} running)' if ws else 'not running'
    except Exception as e:
        h['worker'] = f'error: {type(e).__name__}'
    h['llm'] = llm_status(config.LLM_URL)['state']
    h['embed'] = llm_status(config.EMBED_URL)['state']
    return h


@router.get('/system')
def system_page(request: Request, user=Depends(require_admin), db: Session = Depends(get_db)):
    disk = shutil.disk_usage(config.UPLOAD_DIR if os.path.isdir(config.UPLOAD_DIR) else '/')
    try:
        dbsize = db.scalar(text('select pg_database_size(current_database())'))
    except Exception:
        dbsize = None
    host = None
    try:
        with open(config.HOST_STATUS_FILE) as fh:
            host = json.load(fh)
    except (OSError, ValueError):
        pass
    backups = backup_list()
    requested = os.path.exists(os.path.join(config.HOST_BACKUPS_DIR, '.backup-requested'))
    from .. import depcheck
    return render(request, 'admin/system.html', user=user, health=health(db), mem=meminfo(), disk=disk, dbsize=dbsize,
                  uploads=dir_size(config.UPLOAD_DIR), archives=dir_size(config.ARCHIVE_DIR), host=host, backups=backups, requested=requested,
                  deps=depcheck.summary(depcheck.load()))


@router.post('/system/backup')
def backup_now(request: Request, user=Depends(require_admin), db: Session = Depends(get_db)):
    """Asks the server to run its backup script (the host checks for this request every minute)."""
    try:
        with open(os.path.join(config.HOST_BACKUPS_DIR, '.backup-requested'), 'w') as fh:
            fh.write(f'{user.username} {now().isoformat()}\n')
    except OSError:
        return back('/admin/system', request, 'The backup folder is not available in this installation.', 'error')
    audit(db, request, user, 'backup_request', None)
    db.commit()
    return back('/admin/system', request, 'Backup requested: it runs within a minute. Reload this page to see it.')


@router.post('/system/backup/download')
def backup_download(request: Request, password: str = Form(''), typed: str = Form(''), code: str = Form(''), user=Depends(require_admin), db: Session = Depends(get_db)):
    b = backup_list()
    if not b:
        return back('/admin/system', request, 'There is no backup yet.', 'error')
    err = check_danger(user, password, typed, 'DOWNLOAD BACKUP', code)
    if err:
        audit(db, request, user, 'backup_download_refused', None, reason=err)
        db.commit()
        return back('/admin/system', request, err, 'error')
    audit(db, request, user, 'backup_download', b[0]['name'])
    db.commit()
    return FileResponse(os.path.join(config.HOST_BACKUPS_DIR, b[0]['name']), media_type='application/octet-stream', filename=b[0]['name'])


def audit_query(db, action='', actor='', target='', since='', until=''):
    stmt = select(AuditLog)
    if action:
        stmt = stmt.where(AuditLog.action.like(f'%{action}%'))
    if actor:
        stmt = stmt.join(User, User.id == AuditLog.actor_id).where(func.lower(User.username).like(f'%{actor.lower()}%'))
    if target:
        stmt = stmt.where(AuditLog.target.like(f'%{target}%'))
    for val, op in ((since, '>='), (until, '<')):
        if val:
            try:
                d = parse_local(val + 'T00:00') if len(val) == 10 else None
            except Exception:
                d = None
            if d:
                stmt = stmt.where(AuditLog.at >= d if op == '>=' else AuditLog.at < d + timedelta(days=1))
    return stmt.order_by(AuditLog.id.desc())


@router.get('/audit')
def audit_page(request: Request, action: str = '', actor: str = '', target: str = '', since: str = '', until: str = '', page: int = 1,
               user=Depends(require_admin), db: Session = Depends(get_db)):
    from ..web import paginate
    q = audit_query(db, action, actor, target, since, until)
    total = db.scalar(select(func.count()).select_from(q.order_by(None).subquery())) or 0
    pg = paginate(total, page)                                       # 2.13.1 (staff F12): pages of 100, newest first
    rows = list(db.scalars(q.offset(pg['start']).limit(pg['per'])))
    # 2.13.2 (F10): people named, not "user:2180"; the action list for the filter
    ids = {int(r.target.split(':', 1)[1]) for r in rows if (r.target or '').startswith('user:') and r.target.split(':', 1)[1].isdigit()}
    names = {u.id: u.full_name or u.username for u in db.scalars(select(User).where(User.id.in_(ids)))} if ids else {}
    actions = sorted(a for a, in db.execute(select(AuditLog.action).distinct()).all())
    return render(request, 'admin/audit.html', user=user, rows=rows, pg=pg, names=names, actions=actions, f=dict(action=action, actor=actor, target=target, since=since, until=until))


@router.get('/audit.csv')
def audit_csv(request: Request, action: str = '', actor: str = '', target: str = '', since: str = '', until: str = '',
              user=Depends(require_admin), db: Session = Depends(get_db)):
    buf = io.StringIO()
    w = exports.SafeWriter(buf)
    w.writerow(['at', 'actor', 'action', 'target', 'detail', 'ip'])
    for r in db.scalars(audit_query(db, action, actor, target, since, until)):
        w.writerow([r.at.isoformat(), r.actor.username if r.actor else 'system', r.action, r.target or '', json.dumps(r.detail) if r.detail else '', r.ip or ''])
    return Response(buf.getvalue(), media_type='text/csv; charset=utf-8', headers={'Content-Disposition': 'attachment; filename="audit-log.csv"'})


@router.get('/jobs')
def jobs_page(request: Request, user=Depends(require_admin), db: Session = Depends(get_db)):
    q, failed = jobs.queue(), []
    if q is not None:
        from rq.registry import FailedJobRegistry
        reg = FailedJobRegistry(queue=q)
        for jid in reg.get_job_ids()[:50]:
            j = q.fetch_job(jid)
            if j:
                failed.append({'id': jid, 'func': j.func_name, 'at': j.ended_at, 'error': (j.exc_info or '').strip().splitlines()[-1:] or ['']})
    recent = list(db.scalars(select(AIJob).order_by(AIJob.id.desc()).limit(30)))
    return render(request, 'admin/jobs.html', user=user, queue=queue_info(), failed=failed, recent=recent)


@router.post('/jobs/{jid}/retry')
def job_retry(jid: str, request: Request, user=Depends(require_admin), db: Session = Depends(get_db)):
    q = jobs.queue()
    if q is None or not re.fullmatch(r'[\w-]{1,64}', jid):
        raise HTTPException(404)
    from rq.registry import FailedJobRegistry
    FailedJobRegistry(queue=q).requeue(jid)
    audit(db, request, user, 'job_retry', f'job:{jid}')
    db.commit()
    return back('/admin/jobs', request, 'Job queued again.')


@router.post('/ai-jobs/{jid}/retry')
def ai_job_retry(jid: int, request: Request, user=Depends(require_admin), db: Session = Depends(get_db)):
    j = db.get(AIJob, jid)
    if not j or j.status != 'failed':
        raise HTTPException(404)
    j.status, j.error = 'queued', None
    audit(db, request, user, 'ai_job_retry', f'aijob:{jid}')
    db.commit()
    jobs.enqueue('app.tasks.run_ai', j.id)
    return back('/admin/jobs', request, 'AI job queued again.')
