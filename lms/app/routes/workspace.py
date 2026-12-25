"""Team workspace pages (2.2): team meetings with agenda, attendance and minutes; action items that become team tasks;
team tasks; team members and their roles. Students see and change only their own team's records; teachers read all teams.
The rules live in app/workspace.py."""
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from .. import policy, teams, workspace as ws
from ..ctx import course_id as cid  # noqa: F401  (records are filtered by the current course in app/workspace.py)
from ..db import get_db
from ..models import now
from ..security import audit, csrf_protect, flash, require_staff, require_student
from ..web import render

router = APIRouter(dependencies=[Depends(csrf_protect)])


def go(url, request, msg=None, kind='ok'):
    if msg:
        flash(request, msg, kind)
    return RedirectResponse(url, status_code=303)


class _NoTeam(Exception):
    pass


def _my_team(db, user, feature):
    policy.require_feature(feature)
    team = teams.team_of(db, user.id)
    if not team:
        raise _NoTeam()
    return team


def _no_team(request):
    return go('/student/team', request, 'Join a team first.', 'error')


def _base(db, team):
    members = teams.members(db, team)
    return {'team': team, 'members': members, 'names': {u.id: u.full_name for u in members}, 'modes': ws.MODES,
            'attendance_labels': ws.ATTENDANCE, 'statuses': ws.STATUSES}


# ---------------- students: meetings ----------------

@router.get('/team/meetings')
def meetings_page(request: Request, user=Depends(require_student), db: Session = Depends(get_db)):
    try:
        team = _my_team(db, user, 'meetings')
    except _NoTeam:
        return _no_team(request)
    rows = ws.meetings(db, team)
    t = now()
    upcoming = sorted([m for m in rows if ws.is_upcoming(m, t)], key=lambda m: (m.starts_at is not None, m.starts_at or t))
    past = [m for m in rows if not ws.is_upcoming(m, t)]
    return render(request, 'workspace/meetings.html', user=user, upcoming=upcoming, past=past, **_base(db, team))


@router.post('/team/meetings')
def meeting_create(request: Request, title: str = Form(''), starts_at: str = Form(''), duration: str = Form(''),
                   mode: str = Form('online'), location: str = Form(''), agenda: str = Form(''), facilitator: str = Form(''),
                   recorder: str = Form(''), user=Depends(require_student), db: Session = Depends(get_db)):
    try:
        team = _my_team(db, user, 'meetings')
    except _NoTeam:
        return _no_team(request)
    try:
        m = ws.create_meeting(db, user, team, title=title, starts_at=starts_at, duration=duration, mode=mode, location=location,
                              agenda=agenda, facilitator=facilitator, recorder=recorder)
    except ws.WorkspaceError as e:
        db.rollback()
        return go('/team/meetings', request, str(e), 'error')
    audit(db, request, user, 'meeting_create', f'meeting:{m.id}', team=team, title=m.title)
    db.commit()
    return go(f'/team/meetings/{m.id}', request, 'Meeting scheduled. Your teammates see it under Meetings.')


def _meeting_or_404(db, team, mid, lock=False):
    m = ws.get_meeting(db, team, mid, lock=lock)
    if m is None:
        raise HTTPException(404)
    return m


def _meeting_page(request, db, user, team, m, form=None, mine=None, status_code=200):
    from ..models import User
    who = None
    if m.minutes_status == 'submitted' and (m.minutes or {}).get('submitted_by'):
        who = db.get(User, m.minutes['submitted_by'])
    return render(request, 'workspace/meeting.html', status_code=status_code, user=user, m=m, form=form or ws.form_state(db, m),
                  mine=mine, editable=m.minutes_status != 'submitted' and m.status != 'cancelled', submitted_by=who,
                  submitted_at=_iso((m.minutes or {}).get('submitted_at')), items=ws.action_items(db, m), max_items=ws.MAX_ITEMS,
                  **_base(db, team))


def _iso(text):
    from datetime import datetime
    try:
        return datetime.fromisoformat(text) if text else None
    except ValueError:
        return None


@router.get('/team/meetings/{mid}')
def meeting_page(mid: int, request: Request, user=Depends(require_student), db: Session = Depends(get_db)):
    try:
        team = _my_team(db, user, 'meetings')
    except _NoTeam:
        return _no_team(request)
    return _meeting_page(request, db, user, team, _meeting_or_404(db, team, mid))


@router.post('/team/meetings/{mid}/minutes')
def meeting_minutes(mid: int, request: Request, version: int = Form(-1), att: list[str] = Form([]), summary: str = Form(''),
                    decisions: str = Form(''), issues: str = Form(''), next_meeting: str = Form(''), submit: str = Form(''),
                    item_id: list[str] = Form([]), item_title: list[str] = Form([]), item_assignee: list[str] = Form([]),
                    item_due: list[str] = Form([]), user=Depends(require_student), db: Session = Depends(get_db)):
    try:
        team = _my_team(db, user, 'meetings')
    except _NoTeam:
        return _no_team(request)
    m = _meeting_or_404(db, team, mid, lock=True)
    attendance = {}
    for pair in att:                                   # each select posts "user id:state"
        uid, _, state = pair.partition(':')
        if state:
            attendance[uid] = state
    minutes = {'summary': summary, 'decisions': decisions, 'issues': issues, 'next': next_meeting}
    n = max(len(item_id), len(item_title), len(item_assignee), len(item_due))
    col = lambda xs, i: xs[i] if i < len(xs) else ''  # noqa: E731
    items = [{'id': col(item_id, i), 'title': col(item_title, i), 'assignee': col(item_assignee, i), 'due': col(item_due, i)}
             for i in range(n)]
    try:
        created, updated = ws.save_minutes(db, user, m, version, attendance, minutes, items, bool(submit))
    except ws.Conflict:
        db.rollback()
        m = _meeting_or_404(db, team, mid)
        flash(request, 'A teammate saved newer minutes; your text is shown below so you can copy it', 'error')
        return _meeting_page(request, db, user, team, m, mine=ws.posted_state(attendance, minutes, items), status_code=409)
    except ws.WorkspaceError as e:
        db.rollback()
        m = _meeting_or_404(db, team, mid)
        flash(request, str(e), 'error')
        form = ws.posted_state(attendance, minutes, items)
        return _meeting_page(request, db, user, team, m, form=form, status_code=400)
    audit(db, request, user, 'minutes_submit' if submit else 'minutes_save', f'meeting:{m.id}', team=team, version=m.version,
          tasks_created=[t.id for t in created], tasks_updated=[t.id for t in updated])
    for t in created:
        audit(db, request, user, 'team_task_create', f'team_task:{t.id}', team=team, meeting=m.id, title=t.title)
    db.commit()
    msg = 'Minutes submitted. They are now read-only.' if submit else 'Minutes saved as a draft. Any teammate can continue them.'
    if created:
        msg += f' {len(created)} action item{"s" if len(created) != 1 else ""} added to the team tasks.'
    return go(f'/team/meetings/{m.id}', request, msg)


@router.post('/team/meetings/{mid}/cancel')
def meeting_cancel(mid: int, request: Request, user=Depends(require_student), db: Session = Depends(get_db)):
    try:
        team = _my_team(db, user, 'meetings')
    except _NoTeam:
        return _no_team(request)
    m = _meeting_or_404(db, team, mid, lock=True)
    try:
        ws.cancel_meeting(db, user, m)
    except ws.WorkspaceError as e:
        db.rollback()
        return go(f'/team/meetings/{mid}', request, str(e), 'error')
    audit(db, request, user, 'meeting_cancel', f'meeting:{m.id}', team=team)
    db.commit()
    return go(f'/team/meetings/{mid}', request, 'Meeting cancelled. You can reschedule it later.')


@router.post('/team/meetings/{mid}/reschedule')
def meeting_reschedule(mid: int, request: Request, starts_at: str = Form(''), user=Depends(require_student), db: Session = Depends(get_db)):
    try:
        team = _my_team(db, user, 'meetings')
    except _NoTeam:
        return _no_team(request)
    m = _meeting_or_404(db, team, mid, lock=True)
    try:
        before = ws.reschedule_meeting(db, user, m, starts_at)
    except ws.WorkspaceError as e:
        db.rollback()
        return go(f'/team/meetings/{mid}', request, str(e), 'error')
    audit(db, request, user, 'meeting_reschedule', f'meeting:{m.id}', team=team, before=before.isoformat() if before else None,
          after=m.starts_at.isoformat())
    db.commit()
    return go(f'/team/meetings/{mid}', request, 'Meeting rescheduled.')


# ---------------- students: tasks ----------------

@router.get('/team/tasks')
def tasks_page(request: Request, mine: int = 0, user=Depends(require_student), db: Session = Depends(get_db)):
    try:
        team = _my_team(db, user, 'workspace')
    except _NoTeam:
        return _no_team(request)
    rows = ws.tasks(db, team, user.id if mine else None)
    groups = [(k, label, [t for t in rows if t.status == k]) for k, label in ws.STATUSES.items()]
    return render(request, 'workspace/tasks.html', user=user, groups=groups, mine=mine, due_input=ws.due_input,
                  meetings_on=policy.feature('meetings'), **_base(db, team))


@router.post('/team/tasks')
def task_create(request: Request, title: str = Form(''), description: str = Form(''), assignee: str = Form(''), due: str = Form(''),
                user=Depends(require_student), db: Session = Depends(get_db)):
    try:
        team = _my_team(db, user, 'workspace')
    except _NoTeam:
        return _no_team(request)
    try:
        t = ws.create_task(db, user, team, title, description, assignee, due)
    except ws.WorkspaceError as e:
        db.rollback()
        return go('/team/tasks', request, str(e), 'error')
    audit(db, request, user, 'team_task_create', f'team_task:{t.id}', team=team, title=t.title)
    db.commit()
    return go('/team/tasks', request, 'Task added.')


@router.post('/team/tasks/{tid}')
async def task_update(tid: int, request: Request, user=Depends(require_student), db: Session = Depends(get_db)):
    # 2.12.14: read the form itself: a field that was sent empty clears it, a field not sent stays (FastAPI 0.16x turns an
    # empty value of an optional Form parameter into "not sent")
    form = await request.form()
    field = lambda k: form.get(k) if k in form else None   # noqa: E731
    title, description, assignee, due, status = (field(k) for k in ('title', 'description', 'assignee', 'due', 'status'))
    back = form.get('back') or ''
    try:
        team = _my_team(db, user, 'workspace')
    except _NoTeam:
        return _no_team(request)
    task = ws.get_task(db, team, tid)
    if task is None:
        raise HTTPException(404)
    url = '/team/tasks?mine=1' if back == 'mine' else '/team/tasks'
    try:
        changed = ws.update_task(db, user, task, title, description, assignee, due, status)
    except ws.WorkspaceError as e:
        db.rollback()
        return go(url, request, str(e), 'error')
    if not changed:
        return go(url, request, 'Nothing changed.')
    audit(db, request, user, 'team_task_update', f'team_task:{task.id}', team=team, changed=changed)
    db.commit()
    return go(url, request, f'Task "{task.title}" updated.')


# ---------------- students: members and team roles ----------------

@router.get('/team/members')
def members_page(request: Request, user=Depends(require_student), db: Session = Depends(get_db)):
    try:
        team = _my_team(db, user, 'workspace')
    except _NoTeam:
        return _no_team(request)
    rows = ws.roster(db, team)
    my_role = next((r for u, r in rows if u.id == user.id), None)
    return render(request, 'workspace/members.html', user=user, rows=rows, roles=ws.course_roles(), my_role=my_role,
                  meetings_on=policy.feature('meetings'), **_base(db, team))


@router.post('/team/members/role')
def members_role(request: Request, role: str = Form(''), user=Depends(require_student), db: Session = Depends(get_db)):
    try:
        team = _my_team(db, user, 'workspace')
    except _NoTeam:
        return _no_team(request)
    try:
        before, after = ws.set_own_role(db, user, role)
    except ws.WorkspaceError as e:
        db.rollback()
        return go('/team/members', request, str(e), 'error')
    audit(db, request, user, 'team_role', 'team', team=team, before=before, after=after)
    db.commit()
    return go('/team/members', request, f'Your team role is now "{after}".' if after else 'Your team role is cleared.')


# ---------------- teachers: read-only records of every team ----------------

@router.get('/teacher/meetings')
def teacher_meetings(request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    policy.require_feature('meetings')
    return render(request, 'workspace/teacher_meetings.html', user=user, rows=ws.summary(db))


@router.get('/teacher/meetings/{team}')
def teacher_team(team: str, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    policy.require_feature('meetings')
    rows = ws.meetings(db, team)
    tasks = ws.tasks(db, team)
    if not rows and not tasks and team not in teams.names(db):
        raise HTTPException(404)
    items = {}
    for t in tasks:
        if t.meeting_id:
            items.setdefault(t.meeting_id, []).append(t)
    from ..models import User
    people = {u.id: u.full_name for u in teams.members(db, team)}
    extra = {i for m in rows for i in [m.facilitator_id, m.recorder_id, (m.minutes or {}).get('submitted_by'), *map(int, (m.attendance or {}))]
             if i} | {t.assignee_id for t in tasks if t.assignee_id}
    for uid in extra - set(people):
        u = db.get(User, uid)
        if u:
            people[uid] = u.full_name
    return render(request, 'workspace/teacher_team.html', user=user, team=team, meetings=rows, tasks=tasks, items=items, names=people,
                  roster=ws.roster(db, team), modes=ws.MODES, attendance_labels=ws.ATTENDANCE, statuses=ws.STATUSES,
                  iso=_iso)
