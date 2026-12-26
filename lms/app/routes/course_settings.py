"""Faculty set up their own course (/teacher/course): structure (weeks or modules, titles, dates, release, streams, sections,
teams), insights (description, outcomes, CO-PO map, syllabus, schedule, reading, policies), defaults and AI within the
admin's limits, and the daily digest. Students read the insights on /student/course. Every change is audited."""
import re
from datetime import date

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import policy, settings
from ..db import get_db
from ..security import audit, csrf_protect, flash, require_staff, require_student
from ..web import render

router = APIRouter(dependencies=[Depends(csrf_protect)])
INSIGHTS = [('description', 'Description'), ('outcomes', 'Course outcomes (COs)'), ('co_po', 'CO-PO map'), ('syllabus', 'Syllabus'),
            ('schedule', 'Schedule'), ('reading', 'Reading list'), ('policies', 'Course policies')]


def back(request, msg, kind='ok', anchor=''):
    flash(request, msg, kind)
    step = request.query_params.get('step', '')
    if request.query_params.get('return') == 'guided' and step.isdigit():     # 2.10: the guided setup returns to its own step
        return RedirectResponse(f'/teacher/course/guided?step={int(step) + (0 if kind == "error" else 1)}', status_code=303)
    return RedirectResponse('/teacher/course' + anchor, status_code=303)


@router.post('/teacher/course/identity')
async def identity_save(request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    """2.10: the course code and title (faculty of the course, or an administrator). The code stays unique."""
    from ..models import Course
    form = await request.form()
    c = db.get(Course, request.state.course_id)
    if c is None:
        return back(request, 'No course selected.', 'error')
    code = re.sub(r'\s+', '-', (form.get('code') or '').strip())[:40]
    title = ' '.join((form.get('title') or '').split())[:200]
    dept = ' '.join((form.get('department') or '').split())[:200]
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{1,39}', code or '') or len(title) < 3:
        return back(request, 'The code needs 2–40 letters, digits, dots, dashes or underscores; the title at least 3 characters.', 'error', '#identity')
    other = db.scalar(select(Course).where(func.lower(Course.code) == code.lower(), Course.id != c.id))
    if other is not None:
        return back(request, f'Another course already uses the code {code}.', 'error', '#identity')
    before = {'code': c.code, 'title': c.title, 'department': c.department}
    c.code, c.title, c.department = code, title, dept or c.department
    audit(db, request, user, 'course_identity', f'course:{c.id}', before=before, after={'code': code, 'title': title, 'department': c.department})
    db.commit()
    policy.clear()
    return back(request, 'Course code and title saved.', anchor='#identity')


def _list(text, n=60, most=40):
    return [x.strip()[:n] for x in re.split(r'[,\n]+', text or '') if x.strip()][:most]


@router.get('/teacher/course')
def course_page(request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    st = settings.get(db, 'structure')
    return render(request, 'teacher/course.html', user=user, st=st, cal=settings.get(db, 'calendar'), weeks=settings.get(db, 'weeks'),
                  sem=settings.get(db, 'semester'), ins=settings.get(db, 'insights'), insights=INSIGHTS, d=settings.get(db, 'defaults'),
                  ca=settings.get(db, 'course_ai'), admin_ai=policy.get('ai'), ai_audiences=policy.AI_AUDIENCES,
                  ai_audience=policy.ai_audience(settings.get(db, 'course_ai') or {}), features=policy.AI_FEATURES, dg=settings.get(db, 'digest'),
                  teams=settings.get(db, 'teams'), pol=policy.get('policies'), ar=settings.get(db, 'attempt_rules'),
                  feats=settings.get(db, 'features'), feature_names=policy.FEATURES, feature_needs=policy.FEATURE_NEEDS,
                  rem=settings.get(db, 'reminders'), discs=settings.get(db, 'discussions'),
                  msgs=settings.get(db, 'messages') or {}, oh=settings.get(db, 'office_hours') or {},
                  att=settings.get(db, 'attendance') or {}, ck=settings.get(db, 'checkin') or {})


@router.post('/teacher/course/structure')
async def structure_save(request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    form = await request.form()
    unit = (form.get('unit') or 'Week').strip()
    if unit not in ('Week', 'Module', 'Unit', 'Topic'):
        unit = 'Week'
    try:
        n = int(form.get('n') or 14)
        assert 1 <= n <= 52
        start = date.fromisoformat(form['start']).isoformat() if form.get('start') else None
        end = date.fromisoformat(form['end']).isoformat() if form.get('end') else None
        assert not (start and end and end < start)
    except (ValueError, AssertionError):
        return back(request, 'The number of weeks must be 1 to 52 and the dates valid (end after start).', 'error', '#structure')
    titles, weeks = {}, {}
    for w in range(1, n + 1):
        t = (form.get(f'title_{w}') or '').strip()[:120]
        if t:
            titles[str(w)] = t
        rel = (form.get(f'release_{w}') or '').strip()
        if rel:
            try:
                rel = date.fromisoformat(rel).isoformat()
            except ValueError:
                return back(request, f'{unit} {w}: the release date is not valid.', 'error', '#structure')
        weeks[str(w)] = {'visible': bool(form.get(f'visible_{w}')), 'release': rel or None}
    before = {k: settings.get(db, k) for k in ('structure', 'calendar', 'weeks', 'semester', 'teams')}
    st = settings.get(db, 'structure')
    st.update(unit=unit, titles=titles, streams=_list(form.get('streams')), sections=_list(form.get('sections')))
    cal = settings.get(db, 'calendar')
    cal['weeks'] = n
    settings.put(db, 'structure', st, user)
    settings.put(db, 'calendar', cal, user)
    settings.put(db, 'weeks', weeks, user)
    settings.put(db, 'semester', {'start': start, 'end': end}, user)
    audit(db, request, user, 'course_structure', 'structure', before=before)
    db.commit()
    policy.clear()
    return back(request, 'Structure saved.', anchor='#structure')


@router.post('/teacher/course/insights')
async def insights_save(request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    form = await request.form()
    before = settings.get(db, 'insights')
    after = dict(before or {})                     # 2.10: only the fields sent change (the guided setup sends a few at a time)
    after.update({k: (form.get(k) or '').strip()[:20000] for k, _ in INSIGHTS if k in form})
    settings.put(db, 'insights', after, user)
    audit(db, request, user, 'course_insights', 'insights', changed=[k for k in after if after[k] != before.get(k)])
    db.commit()
    policy.clear()
    return back(request, 'Course insights saved. Students see them on their Course page.', anchor='#insights')


@router.post('/teacher/course/defaults')
async def defaults_save(request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    form = await request.form()
    try:
        ga, lp = int(form.get('graded_attempts') or 1), int(form.get('late_penalty') or 0)
        assert ga in (1, 2) and 0 <= lp <= 100
    except (ValueError, AssertionError):
        return back(request, 'Attempts must be 1 or 2 and the late penalty 0 to 100.', 'error', '#defaults')
    before = {'defaults': settings.get(db, 'defaults'), 'course_ai': settings.get(db, 'course_ai')}
    lpol = form.get('late_policy') if form.get('late_policy') in ('allow', 'penalty', 'daily', 'block') else 'penalty'
    ld = int(form.get('late_max_days')) if str(form.get('late_max_days') or '').isdigit() and int(form.get('late_max_days')) <= 60 else None
    settings.put(db, 'defaults', {'graded_attempts': ga, 'late_penalty': lp, 'late_policy': lpol, 'late_max_days': ld}, user)   # 2.19.0
    admin_ai = policy.get('ai')
    aud = form.get('ai_help') if form.get('ai_help') in dict(policy.AI_AUDIENCES) else policy.ai_audience()
    ca = {'enabled': aud != 'off', 'audience': aud,                  # 2.12.7 (Q-9): the one switch; details under Advanced
          'features': {k: bool(form.get(f'f_{k}')) and bool(admin_ai['features'].get(k, True)) for k in policy.AI_FEATURES}}
    settings.put(db, 'course_ai', ca, user)
    audit(db, request, user, 'course_defaults', 'defaults', before=before, after={'graded_attempts': ga, 'late_penalty': lp, 'course_ai': ca})
    db.commit()
    policy.clear()
    return back(request, 'Defaults and AI settings saved.', anchor='#defaults')


ATTEMPT_RULES = ('void_counts_toward_limit', 'void_excluded_from_grade', 'void_reason_required', 'student_sees_void_note', 'ta_may_void')


@router.post('/teacher/course/attempts')
async def attempt_rules_save(request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    form = await request.form()
    before = settings.get(db, 'attempt_rules')
    after = {k: bool(form.get(k)) for k in ATTEMPT_RULES}
    settings.put(db, 'attempt_rules', after, user)
    audit(db, request, user, 'attempt_rules', 'attempt_rules', before=before, after=after)
    db.commit()
    policy.clear()
    return back(request, 'Rules for voided attempts saved. They apply to every quiz in this course, including attempts voided earlier.',
                anchor='#attempts')


@router.post('/teacher/course/features')
async def features_save(request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    form = await request.form()
    before = settings.get(db, 'features')
    after = {k: bool(form.get(k)) for k in policy.FEATURES}
    try:
        rem = {k: max(0, min(14, int(form.get(k) or 0))) for k in ('team_days', 'reflection_days', 'feedback_days')}
    except ValueError:
        return back(request, 'Reminder days must be whole numbers.', 'error', '#features')
    rem = {**(settings.get(db, 'reminders') or {}), **rem,          # 2.11.4: keep other keys (e.g. email); QW-3 switches
           **{k: bool(form.get(k)) for k in ('task_due', 'task_overdue', 'quiz_window')}}
    settings.put(db, 'features', after, user)
    settings.put(db, 'reminders', rem, user)
    discs = {**(settings.get(db, 'discussions') or {}), 'anonymous': bool(form.get('disc_anonymous'))}   # 2.11.6 (QW-5)
    settings.put(db, 'discussions', discs, user)
    try:                                                              # 2.12.0 (Q-1): expected reply time for private messages
        msgs = {**(settings.get(db, 'messages') or {}), 'reply_days': max(0, min(10, int(form.get('reply_days') or 0)))}
    except ValueError:
        return back(request, 'The reply time must be a whole number of working days.', 'error', '#features')
    settings.put(db, 'messages', msgs, user)
    try:                                                              # 2.12.3 (Q-3): office-hour booking cut-off
        oh = {**(settings.get(db, 'office_hours') or {}), 'cutoff_hours': max(0, min(72, int(form.get('oh_cutoff') or 0)))}
    except ValueError:
        return back(request, 'The office-hour cut-off must be a whole number of hours.', 'error', '#features')
    settings.put(db, 'office_hours', oh, user)
    mp = (form.get('att_min') or '').strip()                        # 2.12.5 (Q-7): shown only, never enforced
    try:
        att = {**(settings.get(db, 'attendance') or {}), 'min_percent': max(0, min(100, int(mp))) if mp else None}
    except ValueError:
        return back(request, 'The attendance minimum must be a whole number from 0 to 100, or empty.', 'error', '#features')
    settings.put(db, 'attendance', att, user)
    ck = {'enabled': bool(form.get('ck_enabled')), 'named': bool(form.get('ck_named'))}   # 2.12.8 (Q-10)
    settings.put(db, 'checkin', ck, user)
    audit(db, request, user, 'course_features', 'features', before=before, after=after, reminders=rem, discussions=discs, messages=msgs, office_hours=oh, attendance=att, checkin=ck)
    db.commit()
    policy.clear()
    off = [policy.FEATURES[k] for k in after if not after[k]]
    return back(request, 'Saved. ' + (('Turned off (records kept, hidden from students): ' + ', '.join(off) + '.') if off else 'Everything is on.'),
                anchor='#features')


@router.post('/teacher/course/digest')
def digest_save(request: Request, time: str = Form('08:00'), recipients: str = Form(''), enabled: str = Form(''),
                user=Depends(require_staff), db: Session = Depends(get_db)):
    from .. import config
    if not re.fullmatch(r'([01]\d|2[0-3]):[0-5]\d', time):
        return back(request, 'Send time must look like 08:00.', 'error', '#digest')
    rcp = sorted({r.strip().lower() for r in re.split(r'[,\s]+', recipients) if r.strip()})
    if any(not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', r) for r in rcp):
        return back(request, 'Recipients must be email addresses.', 'error', '#digest')
    dg = settings.get(db, 'digest')
    before = dict(dg)
    owner = config.OWNER_ADMIN_EMAIL
    if owner and owner in rcp and owner not in (before.get('recipients') or []) and not policy.is_owner(user):
        return back(request, f'Only {owner} can add {owner} to the digest.', 'error', '#digest')
    dg.update(time=time, recipients=rcp, enabled=bool(enabled))
    settings.put(db, 'digest', dg, user)
    audit(db, request, user, 'digest_settings', 'digest', before=before, after=dg)
    db.commit()
    return back(request, 'Digest settings saved.', anchor='#digest')


@router.get('/student/course')
def student_course(request: Request, user=Depends(require_student), db: Session = Depends(get_db)):
    from sqlalchemy import select
    from ..ctx import course_id as _cid
    from ..models import CourseMember, User
    staff = [(u, r) for u, r in db.execute(select(User, CourseMember.role).join(CourseMember, CourseMember.user_id == User.id).where(
        CourseMember.course_id == _cid(), CourseMember.role.in_(('faculty', 'ta')), CourseMember.active.is_(True), User.active.is_(True))
        .order_by(CourseMember.role, User.full_name))]
    from ..models import Course
    c = db.get(Course, _cid())
    return render(request, 'student/course.html', user=user, ins=settings.get(db, 'insights'), insights=INSIGHTS,
                  st=settings.get(db, 'structure'), sem=settings.get(db, 'semester'), staff=staff,
                  plan_published=bool(c and c.status == 'active' and (c.settings or {}).get('plan_published')))
