"""Admin: terms, courses (add, edit, archive, clone into a new term, reassign faculty), spreadsheet bulk setup with a dry run,
site name and logo, and the AI marker model. Admin role only; every change audited."""
import json
import os
import re
import secrets

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import RedirectResponse, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import bulk, config, courses, jobs, policy
from ..db import get_db
from ..models import Course, CourseMember, Term, User
from ..security import audit, check_danger, csrf_protect, flash, hash_password, new_token, random_password, require_admin, switch_course
from ..web import render

router = APIRouter(prefix='/admin', dependencies=[Depends(csrf_protect)])
BULK_DIR = lambda: os.path.join(config.UPLOAD_DIR, '_bulk')        # noqa: E731
TOKEN = re.compile(r'[A-Za-z0-9_-]{20,64}')


def back(url, request, msg=None, kind='ok'):
    if msg:
        flash(request, msg, kind)
    return RedirectResponse(url, status_code=303)


def _date(v):
    from datetime import date
    v = (v or '').strip()
    if not v:
        return None
    try:
        return date.fromisoformat(v)
    except ValueError:
        return False


# ---------------- terms ----------------

@router.get('/terms')
def terms_page(request: Request, user=Depends(require_admin), db: Session = Depends(get_db)):
    terms = list(db.scalars(select(Term).order_by(Term.position.desc(), Term.id.desc())))
    n = dict(db.execute(select(Course.term_id, func.count(Course.id)).group_by(Course.term_id)).all())
    return render(request, 'admin/terms.html', user=user, terms=terms, n=n)


@router.post('/terms')
def term_add(request: Request, name: str = Form(''), start: str = Form(''), end: str = Form(''), position: str = Form(''),
             user=Depends(require_admin), db: Session = Depends(get_db)):
    name = name.strip()[:60]
    s, e = _date(start), _date(end)
    g = Term_grading(e)
    if not name or s is False or e is False or (s and e and e < s):
        return back('/admin/terms', request, 'Give a name, and dates as YYYY-MM-DD with the end after the start.', 'error')
    if courses.term_by_name(db, name):
        return back('/admin/terms', request, f'Term {name} already exists.', 'error')
    pos = int(position) if position.strip().lstrip('-').isdigit() else ((db.query(func.max(Term.position)).scalar() or 0) + 1)
    t = Term(name=name, start=s, end=e, position=pos, grading_until=g)
    db.add(t)
    db.flush()
    audit(db, request, user, 'term_create', f'term:{t.id}', name=name)
    db.commit()
    return back('/admin/terms', request, f'Term {name} added.')


@router.post('/terms/{tid}')
def term_edit(tid: int, request: Request, name: str = Form(''), start: str = Form(''), end: str = Form(''), position: str = Form('0'),
              grading_until: str = Form(''), user=Depends(require_admin), db: Session = Depends(get_db)):
    t = db.get(Term, tid) or _404()
    s, e = _date(start), _date(end)
    g = _date(grading_until)
    if g is False or (g and e and g < e):
        return back('/admin/terms', request, 'Marking must stay open until the term end or later (YYYY-MM-DD).', 'error')
    name = name.strip()[:60] or t.name
    other = courses.term_by_name(db, name)
    if s is False or e is False or (s and e and e < s) or (other and other.id != t.id):
        return back('/admin/terms', request, 'Check the name (must be unique) and the dates.', 'error')
    before = {'name': t.name, 'start': str(t.start), 'end': str(t.end), 'position': t.position, 'grading_until': str(t.grading_until)}
    t.name, t.start, t.end = name, s, e
    t.grading_until = g or Term_grading(e)        # LMS-042: empty means the term end + 14 days
    t.position = int(position) if position.strip().lstrip('-').isdigit() else t.position
    audit(db, request, user, 'term_edit', f'term:{t.id}', before=before)
    db.commit()
    policy.clear()
    dated = []
    if t.start:                                   # 2.7.0: gate deadlines and peer-evaluation windows stored as week rules get dates
        from .. import coursesetup
        for c in db.scalars(select(Course).where(Course.term_id == t.id)):
            dated += coursesetup.resolve_dates(db, c)
        if dated:
            audit(db, request, user, 'course_dates', f'term:{t.id}', items=dated)
            db.commit()
            policy.clear()
    return back('/admin/terms', request, f'Term {name} saved.' + (f' {len(dated)} deadline(s) and window(s) now have dates.' if dated else ''))


@router.post('/terms/{tid}/archive')
def term_archive(tid: int, request: Request, archived: str = Form(''), user=Depends(require_admin), db: Session = Depends(get_db)):
    t = db.get(Term, tid) or _404()
    t.archived = bool(archived)
    audit(db, request, user, 'term_archive' if t.archived else 'term_unarchive', f'term:{t.id}', name=t.name)
    db.commit()
    policy.clear()
    return back('/admin/terms', request, f'Term {t.name} ' + ('archived: its courses are read-only now. Nothing was deleted.' if t.archived
                                                             else 'is open again.'))


def Term_grading(end):
    """LMS-042 default: marking stays open 14 days after the term ends."""
    from datetime import timedelta
    from ..models import GRADING_DAYS
    return end + timedelta(days=GRADING_DAYS) if end else None


def _404():
    raise HTTPException(404)


# ---------------- courses ----------------

@router.get('/courses')
def courses_page(request: Request, term: int = 0, user=Depends(require_admin), db: Session = Depends(get_db)):
    terms = list(db.scalars(select(Term).order_by(Term.position.desc(), Term.id.desc())))
    q = select(Course).order_by(Course.code)
    if term:
        q = q.where(Course.term_id == term)
    cs = list(db.scalars(q))
    members = {}
    for m in db.scalars(select(CourseMember).where(CourseMember.course_id.in_([c.id for c in cs] or [0]))):
        members.setdefault(m.course_id, []).append(m)
    by_term = []
    for t in terms:
        rows = [c for c in cs if c.term_id == t.id]
        if rows:
            by_term.append((t, rows))
    preview = {u.id for u in db.scalars(select(User).where((User.is_preview.is_(True)) | (User.active.is_(False))))}
    n_students = {c: sum(1 for m in ms if m.role == 'student' and m.active and m.user_id not in preview) for c, ms in members.items()}
    return render(request, 'admin/courses.html', user=user, by_term=by_term, terms=terms, term=term, members=members,
                  phase=courses.course_phase, n_students=n_students)


@router.post('/courses')
def course_add(request: Request, code: str = Form(''), title: str = Form(''), department: str = Form(''), institution: str = Form(''),
               term_id: int = Form(0), status: str = Form('active'), user=Depends(require_admin), db: Session = Depends(get_db)):
    code, title = code.strip()[:40], title.strip()[:200]
    t = db.get(Term, term_id)
    if not code or not title or not t or status not in ('draft', 'active', 'archived'):
        return back('/admin/courses', request, 'Give a code, a title and a term.', 'error')
    if db.scalar(select(Course.id).where(func.lower(Course.code) == code.lower(), Course.term_id == t.id)):
        return back('/admin/courses', request, f'{code} already exists in {t.name}.', 'error')
    c = courses.new_course(db, code=code, title=title, department=department.strip()[:120] or None,
                           institution=institution.strip()[:120] or None, term_id=t.id, status=status, settings={}, branding={})
    audit(db, request, user, 'course_create', f'course:{c.id}', code=code, term=t.name)
    db.commit()
    return back(f'/admin/courses/{c.id}', request, f'{code} added to {t.name}. Add its faculty below.')


def get_course(db, cid):
    c = db.get(Course, cid)
    if not c:
        raise HTTPException(404)
    return c


@router.get('/courses/{cid}')
def course_detail(cid: int, request: Request, user=Depends(require_admin), db: Session = Depends(get_db)):
    c = get_course(db, cid)
    staff = list(db.scalars(select(CourseMember).where(CourseMember.course_id == cid, CourseMember.role.in_(('faculty', 'ta')))
                            .order_by(CourseMember.role)))
    n_students = (db.query(CourseMember).join(User, User.id == CourseMember.user_id)
                  .filter(CourseMember.course_id == cid, CourseMember.role == 'student', CourseMember.active.is_(True),
                          User.active.is_(True), User.is_preview.is_(False)).count())     # same rule as the teacher dashboard
    terms = list(db.scalars(select(Term).order_by(Term.position.desc(), Term.id.desc())))
    return render(request, 'admin/course_detail.html', user=user, c=c, staff=staff, n_students=n_students, terms=terms,
                  phase=courses.course_phase(c))


@router.post('/courses/{cid}/edit')
def course_edit(cid: int, request: Request, code: str = Form(''), title: str = Form(''), department: str = Form(''),
                institution: str = Form(''), term_id: int = Form(0), status: str = Form('active'), partner: str = Form(''),
                user=Depends(require_admin), db: Session = Depends(get_db)):
    c = get_course(db, cid)
    t = db.get(Term, term_id) or c.term
    code, title = code.strip()[:40] or c.code, title.strip()[:200] or c.title
    clash = db.scalar(select(Course.id).where(func.lower(Course.code) == code.lower(), Course.term_id == t.id, Course.id != c.id))
    if clash or status not in ('draft', 'active', 'archived'):
        return back(f'/admin/courses/{cid}', request, f'{code} already exists in {t.name}.' if clash else 'Unknown status.', 'error')
    before = {'code': c.code, 'title': c.title, 'term': c.term.name, 'status': c.status}
    c.code, c.title, c.term_id, c.status = code, title, t.id, status
    c.department, c.institution = department.strip()[:120] or None, institution.strip()[:120] or None
    from sqlalchemy.orm.attributes import flag_modified
    c.settings = dict(c.settings or {}, partner=partner.strip()[:80])
    flag_modified(c, 'settings')
    audit(db, request, user, 'course_edit', f'course:{c.id}', before=before, after={'code': code, 'title': title, 'term': t.name, 'status': status})
    db.commit()
    policy.clear()
    return back(f'/admin/courses/{cid}', request, 'Saved.')


@router.post('/courses/{cid}/staff')
def course_staff_add(cid: int, request: Request, email: str = Form(''), name: str = Form(''), role: str = Form('faculty'),
                     user=Depends(require_admin), db: Session = Depends(get_db)):
    c = get_course(db, cid)
    email = email.strip().lower()
    if role not in ('faculty', 'ta') or not bulk.EMAIL.fullmatch(email):
        return back(f'/admin/courses/{cid}', request, 'Give a valid email and the role faculty or TA.', 'error')
    u = courses.user_by_email(db, email)
    pw = None
    if not u:
        if not name.strip():
            return back(f'/admin/courses/{cid}', request, 'This email has no account yet: give the person\'s name too.', 'error')
        pw = random_password()
        u = User(username=email, email=email, full_name=name.strip()[:200], role=role, roles=[role], password_hash=hash_password(pw),
                 must_change_password=True, demo_env_id=c.demo_env_id)       # 2.16.0: a demo course's people belong to the demo
        db.add(u)
        db.flush()
    elif (u.demo_env_id or None) != (c.demo_env_id or None):
        return back(f'/admin/courses/{cid}', request, 'Demo accounts and real accounts cannot be mixed in one course.', 'error')
    courses.enrol(db, u, c.id, role)
    audit(db, request, user, 'course_staff_add', f'course:{c.id}', user=u.id, role=role, new_account=pw is not None)
    db.commit()
    # 2.16.0: the email names the course and the role: a link to choose a password (new account) or to sign in (existing account)
    from .. import enrolmail
    if enrolmail.send(db, u, c, role, new=pw is not None, by=user.full_name):
        return back(f'/admin/courses/{cid}', request, f'{u.full_name} is now {enrolmail.ROLE[role]} in {c.code}. An email with '
                    + ('a link to choose a password' if pw is not None else 'a sign-in link') + f' went to {u.email}.')
    if pw is not None:
        return _invite_or_show(request, db, user, [(u, pw)], f'/admin/courses/{cid}')
    return back(f'/admin/courses/{cid}', request, f'{u.full_name} is now {role} in {c.code}.')


@router.post('/courses/{cid}/staff/{uid}/remove')
def course_staff_remove(cid: int, uid: int, request: Request, role: str = Form('faculty'), user=Depends(require_admin),
                        db: Session = Depends(get_db)):
    c = get_course(db, cid)
    u = db.get(User, uid) or _404()
    courses.unenrol(db, u, c.id, role)
    u.session_version += 1
    audit(db, request, user, 'course_staff_remove', f'course:{c.id}', user=u.id, role=role)
    db.commit()
    return back(f'/admin/courses/{cid}', request, f'{u.full_name} is no longer {role} in {c.code}.')


@router.post('/courses/{cid}/join-code')
def course_join_code(cid: int, request: Request, user=Depends(require_admin), db: Session = Depends(get_db)):
    c = get_course(db, cid)
    c.join_code = courses.join_code()
    while db.scalar(select(Course.id).where(Course.join_code == c.join_code, Course.id != c.id)):
        c.join_code = courses.join_code()
    audit(db, request, user, 'course_join_code', f'course:{c.id}')
    db.commit()
    return back(f'/admin/courses/{cid}', request, f'New join code: {c.join_code}. The old one no longer works.')


@router.post('/courses/{cid}/clone')
def course_clone(cid: int, request: Request, term_id: int = Form(0), code: str = Form(''), user=Depends(require_admin),
                 db: Session = Depends(get_db)):
    c = get_course(db, cid)
    t = db.get(Term, term_id)
    code = code.strip()[:40] or c.code
    if not t:
        return back(f'/admin/courses/{cid}', request, 'Choose the term for the new offering.', 'error')
    if db.scalar(select(Course.id).where(func.lower(Course.code) == code.lower(), Course.term_id == t.id)):
        return back(f'/admin/courses/{cid}', request, f'{code} already exists in {t.name}.', 'error')
    new = courses.clone(db, c, t, code=code)
    audit(db, request, user, 'course_clone', f'course:{new.id}', source=c.id, term=t.name)
    db.commit()
    return back(f'/admin/courses/{new.id}', request, f'{code} cloned into {t.name} as a draft with the same structure, settings, '
                'content and teachers. Students and results are not copied. Set it active when it is ready.')


@router.post('/courses/{cid}/archive')
def course_archive(cid: int, request: Request, password: str = Form(''), typed: str = Form(''), code: str = Form(''), user=Depends(require_admin),
                   db: Session = Depends(get_db)):
    c = get_course(db, cid)
    err = check_danger(user, password, typed, f'ARCHIVE {c.code}', code)
    if err:
        return back(f'/admin/courses/{cid}', request, err, 'error')
    c.status = 'archived'
    audit(db, request, user, 'course_archive', f'course:{c.id}')
    db.commit()
    policy.clear()
    return back(f'/admin/courses/{cid}', request, f'{c.code} is archived: read-only for everyone, nothing deleted.')


@router.post('/courses/{cid}/open')
def course_open(cid: int, request: Request, user=Depends(require_admin), db: Session = Depends(get_db)):
    c = get_course(db, cid)
    switch_course(request, db, c.id)
    return RedirectResponse('/teacher', status_code=303)


def _invite_or_show(request, db, actor, rows, back_url):
    """New staff accounts: an invitation email when email works, else show the first passwords once."""
    if config.email_configured():
        for u, _ in rows:
            raw = new_token(db, u, 'reset', 7 * 24 * 60, {'invite': True})
            db.commit()
            jobs.enqueue('app.tasks.send_email', u.email, f'Your account on {policy.get("site")["name"]}', 'invite',
                         {'name': u.full_name, 'username': u.username, 'link': f'{config.SITE_URL}/reset?token={raw}',
                          'roles': ', '.join(u.roles)})
        return back(back_url, request, f'{len(rows)} new account(s): an invitation link was emailed to each (valid 7 days).')
    return render(request, 'teacher/new_passwords.html', user=actor, rows=rows,
                  title='New accounts (email is not configured, so give these first passwords in person)')


# ---------------- bulk setup ----------------

@router.get('/bulk')
def bulk_page(request: Request, user=Depends(require_admin)):
    return render(request, 'admin/bulk.html', user=user)


@router.get('/bulk/template.xlsx')
def bulk_template(user=Depends(require_admin)):
    return Response(bulk.template_xlsx(), media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                    headers={'Content-Disposition': 'attachment; filename="lms-bulk-setup-template.xlsx"'})


def _token_path(token, suffix='.json'):
    if not TOKEN.fullmatch(token or ''):
        raise HTTPException(404)
    return os.path.join(BULK_DIR(), token + suffix)


@router.post('/bulk/dry-run')
async def bulk_dry_run(request: Request, files: list[UploadFile] = File(...), user=Depends(require_admin), db: Session = Depends(get_db)):
    got = []
    for f in files[:5]:
        raw = await f.read(5_000_001)
        if len(raw) > 5_000_000:
            return back('/admin/bulk', request, f'{f.filename} is larger than 5 MB.', 'error')
        got.append((f.filename, raw))
    data, problems = bulk.read_files(got)
    acts = bulk.plan(db, data) if not problems or any(data.values()) else []
    token = secrets.token_urlsafe(24)
    os.makedirs(BULK_DIR(), exist_ok=True)
    with open(_token_path(token), 'w') as fh:
        json.dump({'data': data, 'by': user.id, 'files': [n for n, _ in got]}, fh)
    with open(_token_path(token, '-dry-run.csv'), 'w') as fh:
        fh.write(bulk.report_csv(acts))
    audit(db, request, user, 'bulk_dry_run', None, files=[n for n, _ in got], summary=bulk.summary(acts), problems=problems)
    db.commit()
    return render(request, 'admin/bulk_preview.html', user=user, acts=acts, problems=problems, token=token, summary=bulk.summary(acts),
                  n_errors=sum(1 for a in acts if a['action'] == 'error'),
                  n_changes=sum(1 for a in acts if a['action'] in ('create', 'update', 'link')), files=[n for n, _ in got])


@router.post('/bulk/apply')
def bulk_apply(request: Request, token: str = Form(''), user=Depends(require_admin), db: Session = Depends(get_db)):
    path = _token_path(token)
    if not os.path.isfile(path):
        return back('/admin/bulk', request, 'That dry run has expired. Upload the file again.', 'error')
    with open(path) as fh:
        saved = json.load(fh)
    if saved.get('by') != user.id:
        raise HTTPException(403)
    acts = bulk.plan(db, saved['data'])       # checked again against the database as it is now
    results, new_accounts = bulk.apply(db, acts, user, random_password)
    audit(db, request, user, 'bulk_apply', None, files=saved.get('files'), summary=bulk.summary(acts), new_accounts=len(new_accounts))
    db.commit()
    with open(_token_path(token, '-report.csv'), 'w') as fh:
        fh.write(bulk.report_csv(results))
    os.remove(path)
    staff_new = [(u, pw) for u, pw, role in new_accounts if role != 'student']
    student_new = [(u, pw) for u, pw, role in new_accounts if role == 'student']
    if config.email_configured():
        for u, _ in staff_new:
            raw = new_token(db, u, 'reset', 7 * 24 * 60, {'invite': True})
            db.commit()
            jobs.enqueue('app.tasks.send_email', u.email, f'Your account on {policy.get("site")["name"]}', 'invite',
                         {'name': u.full_name, 'username': u.username, 'link': f'{config.SITE_URL}/reset?token={raw}', 'roles': ', '.join(u.roles)})
    done = sum(1 for r in results if r.get('result') == 'done' and r['action'] != 'unchanged')
    return render(request, 'admin/bulk_done.html', user=user, results=results, token=token, done=done,
                  invited=len(staff_new) if config.email_configured() else 0,
                  rows=(student_new + ([] if config.email_configured() else staff_new)))


@router.get('/bulk/{token}/report.csv')
def bulk_report(token: str, kind: str = 'report', user=Depends(require_admin)):
    path = _token_path(token, '-dry-run.csv' if kind == 'dry-run' else '-report.csv')
    if not os.path.isfile(path):
        raise HTTPException(404)
    with open(path) as fh:
        return Response(fh.read(), media_type='text/csv', headers={'Content-Disposition': f'attachment; filename="bulk-{kind}.csv"'})


# ---------------- site name and logo ----------------

@router.get('/site')
def site_page(request: Request, user=Depends(require_admin)):
    return render(request, 'admin/site.html', user=user)


@router.post('/site')
async def site_save(request: Request, name: str = Form(''), logo: UploadFile | None = File(None), remove_logo: str = Form(''),
                    user=Depends(require_admin), db: Session = Depends(get_db)):
    site = policy.get('site')
    before = dict(site)
    site['name'] = name.strip()[:60] or site['name']
    if remove_logo:
        site['logo'] = None
    if logo is not None and logo.filename:
        fn = _save_logo(await logo.read(1_000_001), logo.filename, os.path.join(config.UPLOAD_DIR, '_branding', 'site'))
        if not fn:
            return back('/admin/site', request, 'The logo must be a PNG, JPEG or WebP under 1 MB.', 'error')
        site['logo'] = fn
    policy.put(db, 'site', site, user)
    audit(db, request, user, 'site_settings', 'site', before=before, after=site)
    db.commit()
    return back('/admin/site', request, 'Saved.')


MAGIC = {b'\x89PNG': '.png', b'\xff\xd8\xff': '.jpg', b'RIFF': '.webp'}


def _save_logo(raw, filename, folder):
    if len(raw) > 1_000_000:
        return None
    ext = next((e for m, e in MAGIC.items() if raw.startswith(m)), None)
    if not ext or (ext == '.webp' and raw[8:12] != b'WEBP'):
        return None
    os.makedirs(folder, exist_ok=True)
    fn = f'logo-{secrets.token_hex(4)}{ext}'
    with open(os.path.join(folder, fn), 'wb') as fh:
        fh.write(raw)
    return fn


@router.post('/courses/{cid}/logo')
async def course_logo(cid: int, request: Request, logo: UploadFile | None = File(None), remove: str = Form(''),
                      user=Depends(require_admin), db: Session = Depends(get_db)):
    c = get_course(db, cid)
    b = dict(c.branding or {})
    logos = list(b.get('logos') or [])
    if remove:
        logos = [x for x in logos if x != remove]
    if logo is not None and logo.filename:
        fn = _save_logo(await logo.read(1_000_001), logo.filename, os.path.join(config.UPLOAD_DIR, '_branding', f'course-{c.id}'))
        if not fn:
            return back(f'/admin/courses/{cid}', request, 'The logo must be a PNG, JPEG or WebP under 1 MB.', 'error')
        logos = (logos + [fn])[-3:]
    b['logos'] = logos
    c.branding = b
    audit(db, request, user, 'course_logo', f'course:{c.id}', logos=logos)
    db.commit()
    policy.clear()
    return back(f'/admin/courses/{cid}', request, 'Logos saved.')
