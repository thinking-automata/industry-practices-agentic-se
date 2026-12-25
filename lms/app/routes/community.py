"""Teams (students form their own, teachers manage) and course Discussions: the LMS-native replacements for registering a
team in a repo README or asking questions outside the LMS (2.1)."""
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import config, discussions as disc, invitations, policy, teams
from ..db import get_db
from ..models import Post, Task, User
from ..security import NoCourse, audit, csrf_protect, flash, read_only_guard, require_staff, require_student, require_user
from ..web import render
from ..ctx import course_id as cid

router = APIRouter(dependencies=[Depends(csrf_protect)])


def go(url, request, msg=None, kind='ok'):
    if msg:
        flash(request, msg, kind)
    return RedirectResponse(url, status_code=303)


# ---------------- students: my team ----------------

@router.get('/student/team')
def my_team(request: Request, q: str = '', user=Depends(require_student), db: Session = Depends(get_db)):
    policy.require_feature('teams')
    teams.expire_if_closed(db)
    db.commit()
    r = teams.rules(db)
    if policy.get('course').get('read_only'):
        r['locked'] = True                     # a past term's course: show it, change nothing
    mine = teams.team_of(db, user.id)
    team_tasks = list(db.scalars(select(Task).where(Task.course_id == cid(), Task.active.is_(True), Task.target == 'team')))
    sizes = teams.sizes(db)
    ws = _workspace_summary(db, user, mine) if mine else None
    team_done = set()                       # 2.13.0 (F5): a team assignment someone in the team has handed in is not overdue
    if mine and team_tasks:
        from ..models import Submission
        ids = [m.id for m in teams.members(db, mine)]
        team_done = set(db.scalars(select(Submission.task_id).where(Submission.task_id.in_([t.id for t in team_tasks]), Submission.user_id.in_(ids))))
    return render(request, 'student/team.html', user=user, team_done=team_done, rules=r, state=teams.formation_state(r), state_text=teams.STATE_TEXT,
                  deadline=teams.deadline(r), opens=teams._when(r.get('opens_at')), team=mine,
                  members=teams.members(db, mine) if mine else [], roles=_roles(db, mine) if mine else {},
                  matrix=teams.matrix(db, user.id, r),                       # 2.3: members see it too (their place is marked)
                  invite_q=q.strip()[:60], email_text=invitations.EMAIL_TEXT, config_email=config.email_configured(), can_retry=invitations.can_retry,
                  invites_to_me=teams.pending(db, to_user_id=user.id, kind='invite'),
                  my_requests=teams.pending(db, from_user_id=user.id, kind='request'),
                  sent=teams.pending(db, team=mine, kind='invite') if mine else [], answered=_answered(db, mine) if mine else [],
                  requests_to_team=teams.pending(db, team=mine, kind='request') if mine else [],
                  classmates=teams.classmates_for_invite(db, user, q) if mine else [],
                  open_teams=[(n, sizes.get(n, 0)) for n in teams.names(db) if 0 < sizes.get(n, 0) < r['max_size']] if not mine else [],
                  team_tasks=team_tasks, ws=ws, repo=(r.get('repos') or {}).get(mine) if mine else None)


def _answered(db, team, days=14):
    """Invitations from this team answered or closed in the last two weeks (so a decline is visible to the inviter)."""
    from datetime import timedelta
    from ..models import TeamInvite, now as _now
    return list(db.scalars(select(TeamInvite).where(TeamInvite.course_id == cid(), TeamInvite.team == team, TeamInvite.kind == 'invite',
                                                    TeamInvite.status != 'pending', TeamInvite.answered_at >= _now() - timedelta(days=days))
                           .order_by(TeamInvite.answered_at.desc()).limit(10)))


def _roles(db, team):
    from ..models import CourseMember
    return {m.user_id: m.team_role for m in db.scalars(select(CourseMember).where(
        CourseMember.course_id == cid(), CourseMember.role == 'student', CourseMember.team == team))}


def _workspace_summary(db, user, team):
    """What the team overview shows: next meeting, open tasks, the team's documents and reflections."""
    from ..models import Meeting, TeamTask
    from .. import forms as F
    from ..models import now as _now
    nxt = db.scalar(select(Meeting).where(Meeting.course_id == cid(), Meeting.team == team, Meeting.status == 'scheduled',
                                          Meeting.starts_at >= _now()).order_by(Meeting.starts_at).limit(1)) if policy.feature('meetings') else None
    open_tasks = list(db.scalars(select(TeamTask).where(TeamTask.course_id == cid(), TeamTask.team == team, TeamTask.status != 'done')
                                 .order_by(TeamTask.due_at.is_(None), TeamTask.due_at).limit(5))) if policy.feature('workspace') else []
    docs = F.team_documents(db, user, team) if policy.feature('templates') else []
    return {'next_meeting': nxt, 'open_tasks': open_tasks, 'docs': docs}


@router.get('/student/team/matrix.json')
def team_matrix_json(request: Request, user=Depends(require_student), db: Session = Depends(get_db)):
    """Live seat states for the matrix page (it refreshes every few seconds). The server re-checks everything on Confirm."""
    from fastapi.responses import JSONResponse
    policy.require_feature('teams')
    r = teams.rules(db)
    return JSONResponse({'state': teams.formation_state(r), 'mine': teams.team_of(db, user.id),
                         'teams': [{k: x[k] for k in ('name', 'n', 'free', 'full', 'locked', 'places', 'pending')} for x in teams.matrix(db, user.id, r)]},
                        headers={'Cache-Control': 'no-store'})


@router.post('/student/team/join')
def team_join(request: Request, team: str = Form(''), user=Depends(require_student), db: Session = Depends(get_db)):
    policy.require_feature('teams')
    try:
        name, changed = teams.join_seat(db, user, team)
    except teams.TeamError as e:
        db.rollback()
        return go('/student/team', request, str(e), 'error')
    if changed:
        audit(db, request, user, 'team_join', 'team', team=name)
    db.commit()
    return go('/student/team', request, f'You are now in team "{name}". Your team page is below.' if changed else f'You are already in "{name}".')


@router.post('/student/team/repo')
def team_repo(request: Request, url: str = Form(''), user=Depends(require_student), db: Session = Depends(get_db)):
    """The team repository link (a reference only; nothing is read from GitHub)."""
    import re as _re
    policy.require_feature('teams')
    policy.require_feature('github')
    team = teams.team_of(db, user.id)
    if not team:
        return go('/student/team', request, 'Join a team first.', 'error')
    url = url.strip()
    if url and not _re.fullmatch(r'https://[A-Za-z0-9.-]+/[\w./%-]{1,200}', url):
        return go('/student/team', request, 'Give the repository address starting with https://', 'error')
    teams.lock_course(db)
    r = teams.rules(db)
    r['repos'] = dict(r.get('repos') or {}, **{team: url or None})
    from .. import settings as _s
    _s.put(db, 'team_rules', r, user)
    audit(db, request, user, 'team_repo', 'team', team=team, url=url or None)
    db.commit()
    return go('/student/team', request, 'Repository link saved.')


def _student_action(request, db, user, fn, ok, action, **detail):
    policy.require_feature('teams')                     # a switched-off feature refuses its actions too, not only its pages
    try:
        res = fn()
    except teams.TeamError as e:
        db.rollback()
        return go('/student/team', request, str(e), 'error')
    audit(db, request, user, action, 'team', **detail)
    db.commit()
    return go('/student/team', request, ok(res) if callable(ok) else ok)


@router.post('/student/team/create')
def team_create(request: Request, name: str = Form(''), user=Depends(require_student), db: Session = Depends(get_db)):
    return _student_action(request, db, user, lambda: teams.create(db, user, name), lambda n: f'Team "{n}" created. Now invite your classmates.',
                           'team_create', name=name.strip()[:60])


@router.get('/student/team/invite')
def team_invite_confirm(request: Request, to: int = 0, user=Depends(require_student), db: Session = Depends(get_db)):
    """Step 2 of inviting: who, which team, an optional message, and what will happen. Nothing is sent from this page's GET."""
    policy.require_feature('teams')
    mine = teams.team_of(db, user.id)
    pick = next((c for c in teams.classmates_for_invite(db, user) if c['id'] == to), None) if mine else None
    if not mine or not pick:
        return go('/student/team', request, 'Choose a classmate from your course first.', 'error')
    r = teams.rules(db)
    return render(request, 'student/team_invite.html', user=user, team=mine, pick=pick, rules=r, members=len(teams.members(db, mine)),
                  expires=teams.invite_expiry(r), email_on=config.email_configured())


@router.post('/student/team/invite')
def team_invite(request: Request, to: int = Form(0), message: str = Form(''), share: str = Form(''), user=Depends(require_student), db: Session = Depends(get_db)):
    policy.require_feature('teams')
    target = db.get(User, to)
    try:
        inv = teams.invite(db, user, to, message, share_email=share == '1')
        db.flush()
        invitations.notify_invited(db, inv)
        send = invitations.prepare_email(db, inv)
    except teams.TeamError as e:
        db.rollback()
        return go('/student/team', request, str(e), 'error')
    audit(db, request, user, 'team_invite', 'team', to=to, invite=inv.id, email=inv.email_status)
    db.commit()
    if send:
        invitations.queue_email(inv.id)                    # after the commit: the job reads the saved invitation
    name = target.full_name if target else 'your classmate'
    if target is not None and target.demo_env_id:        # 2.5.1: demo mail is only ever captured, even when queued
        how = '; the email is captured in the demo inbox (not sent)'
    else:
        how = ' and by email' if send else ''
    return go('/student/team', request, f'Invitation sent to {name} in the LMS{how}. They join only when they accept it.')


@router.post('/student/team/invite/{inv_id}/resend')
def team_invite_resend(inv_id: int, request: Request, user=Depends(require_student), db: Session = Depends(get_db)):
    """Send the email copy of the SAME invitation again (never a second invitation)."""
    policy.require_feature('teams')
    from ..models import TeamInvite
    inv = db.scalar(select(TeamInvite).where(TeamInvite.id == inv_id, TeamInvite.course_id == cid()).with_for_update())
    if not inv or inv.kind != 'invite' or teams.team_of(db, user.id) != inv.team:
        return go('/student/team', request, 'You can resend only invitations from your team.', 'error')
    if not invitations.can_retry(inv):
        return go('/student/team', request, 'This email cannot be sent again.', 'error')
    send = invitations.prepare_email(db, inv)
    audit(db, request, user, 'team_invite_resend', 'team', invite=inv.id)
    db.commit()
    if send:
        invitations.queue_email(inv.id)
    return go('/student/team', request, 'The email copy is queued again. The invitation itself was not changed.')


@router.post('/student/team/request')
def team_request(request: Request, team: str = Form(''), user=Depends(require_student), db: Session = Depends(get_db)):
    return _student_action(request, db, user, lambda: teams.request_join(db, user, team),
                           f'Request sent. You join "{team}" when one of its members accepts.', 'team_request', team=team[:60])


@router.post('/student/team/answer/{inv_id}')
def team_answer(inv_id: int, request: Request, accept: str = Form(''), user=Depends(require_student), db: Session = Depends(get_db)):
    yes = accept == '1'

    def act():
        inv = teams.answer(db, user, inv_id, yes)
        invitations.notify_answered(db, inv, yes)
        return inv
    return _student_action(request, db, user, act,
                           lambda inv: (f'You are now in team "{inv.team}". Your team page is below.' if inv.kind == 'invite' else f'{inv.to_user.full_name} is now in your team.')
                           if yes else 'Declined. You can still join any team with a free place.', 'team_accept' if yes else 'team_decline', invite=inv_id)


@router.get('/invite/{inv_id}')
def invite_review(inv_id: int, request: Request, user=Depends(require_user), db: Session = Depends(get_db)):
    """The page an invitation email links to (works from any course). Showing it changes nothing: only the Accept or Decline
    button (a POST) does."""
    from ..models import TeamInvite
    from ..security import switch_course
    inv = db.get(TeamInvite, inv_id)
    if inv is None or inv.kind != 'invite' or inv.to_user_id != user.id:
        return render(request, 'message.html', status_code=404, title='Invitation not found',
                      text='This invitation does not exist or is for someone else. Your own invitations are on your Home page.')
    if request.state.course_id != inv.course_id:
        switch_course(request, db, inv.course_id)
    teams.expire_if_closed(db)
    db.commit()
    db.refresh(inv)
    r = teams.rules(db)
    mine = teams.team_of(db, user.id)
    ms = teams.members(db, inv.team)
    problem = None
    if inv.status == 'pending':
        if mine:
            problem = f'You are already in team "{mine}". Leave it first if you want to join {inv.team}.'
        elif teams.team_locked(db, inv.team, r):
            problem = f'{inv.team} is locked by the teacher, so it cannot take new members now.'
        elif len(ms) >= r['max_size']:
            problem = f'{inv.team} is full. An invitation does not hold a place, so you can no longer accept it; choose another team.'
        elif teams.formation_state(r) != 'open':
            problem = 'Team changes are closed in this course.'
    return render(request, 'student/invite_review.html', user=user, inv=inv, members=ms, rules=r, problem=problem,
                  show_names=r.get('show_names'), state=teams.formation_state(r), deadline=teams.deadline(r))


@router.post('/student/team/cancel/{inv_id}')
def team_cancel(inv_id: int, request: Request, user=Depends(require_student), db: Session = Depends(get_db)):
    return _student_action(request, db, user, lambda: teams.cancel(db, user, inv_id), 'Cancelled.', 'team_cancel', invite=inv_id)


@router.post('/student/team/leave')
def team_leave(request: Request, confirm: str = Form(''), user=Depends(require_student), db: Session = Depends(get_db)):
    if not confirm:
        return go('/student/team', request, 'Tick the box to confirm that you want to leave your team.', 'error')
    return _student_action(request, db, user, lambda: teams.leave(db, user), lambda t: f'You left "{t}".', 'team_leave')


# ---------------- teachers: manage teams ----------------

@router.get('/teacher/teams')
def teacher_teams(request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    policy.require_feature('teams')
    teams.expire_if_closed(db)
    db.commit()
    r = teams.rules(db)
    rows, loose = teams.overview(db)
    counts = teams.overview_counts(db)
    from ..web import local_input
    return render(request, 'teacher/teams.html', user=user, rules=r, state=teams.formation_state(r), state_text=teams.STATE_TEXT,
                  deadline_input=local_input(teams.deadline(r)), opens_input=local_input(teams._when(r.get('opens_at'))), rows=rows,
                  loose=loose, names=teams.names(db), pending=teams.pending(db), counts=counts,
                  feas=teams.feasibility(counts['enrolled'], r['min_size'], r['max_size'], r.get('smaller_if_uneven')), show=request.query_params.get('show', ''),
                  roles_text=', '.join(r.get('roles') or []), repos=r.get('repos') or {})


def _teacher_action(request, db, user, fn, ok, action, **detail):
    policy.require_feature('teams')
    try:
        res = fn()
    except teams.TeamError as e:
        db.rollback()
        return go('/teacher/teams', request, str(e), 'error')
    audit(db, request, user, action, 'team', **detail)
    db.commit()
    policy.clear()
    return go('/teacher/teams', request, ok(res) if callable(ok) else ok)


@router.post('/teacher/teams/rules')
def teacher_rules(request: Request, self_formation: str = Form(''), min_size: str = Form('1'), max_size: str = Form('6'),
                  deadline: str = Form(''), locked: str = Form(''), mode: str = Form('open'), allow_create: str = Form(''),
                  allow_invite: str = Form(''), opens_at: str = Form(''), show_names: str = Form(''), roles: str = Form(''),
                  user=Depends(require_staff), db: Session = Depends(get_db)):
    before = teams.rules(db)
    return _teacher_action(request, db, user, lambda: teams.save_rules(db, user, self_formation, min_size, max_size, deadline, locked, mode,
                                                                       allow_create, allow_invite, opens_at, show_names, roles),
                           'Team rules saved.', 'team_rules', before={k: before.get(k) for k in ('mode', 'min_size', 'max_size', 'deadline', 'locked')})


@router.post('/teacher/teams/generate')
def teacher_generate(request: Request, count: int = Form(0), user=Depends(require_staff), db: Session = Depends(get_db)):
    policy.require_feature('teams')
    if not 1 <= count <= 200:
        return go('/teacher/teams', request, 'Create between 1 and 200 teams.', 'error')
    return _teacher_action(request, db, user, lambda: teams.generate(db, user, count),
                           lambda made: f'{len(made)} empty teams created' + (f': {made[0]} to {made[-1]}.' if made else '.'), 'team_generate', count=count)


@router.post('/teacher/teams/place')
def teacher_place(request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    return _teacher_action(request, db, user, lambda: teams.place_unassigned(db, user),
                           lambda pl: f'{pl[0]} students placed in teams with free places.' + (f' {pl[1]} could not be placed: add teams or raise the size.' if pl[1] else ''),
                           'team_place')


@router.post('/teacher/teams/lock-team')
def teacher_lock_team(request: Request, name: str = Form(''), locked: str = Form(''), user=Depends(require_staff), db: Session = Depends(get_db)):
    return _teacher_action(request, db, user, lambda: teams.set_team_lock(db, user, name, bool(locked)),
                           f'"{name}" ' + ('locked.' if locked else 'unlocked.'), 'team_lock', name=name[:60], locked=bool(locked))


@router.post('/teacher/teams/remind')
def teacher_remind(request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    policy.require_feature('teams')
    from .. import automation
    n = automation.remind_unassigned(db, force=True)
    audit(db, request, user, 'team_remind', 'team', sent=n)
    db.commit()
    return go('/teacher/teams', request, f'Reminder sent to {n} students without a team (in the LMS' + (', and by email' if automation.email_on() else '') + ').')


@router.post('/teacher/teams/create')
def teacher_create(request: Request, name: str = Form(''), user=Depends(require_staff), db: Session = Depends(get_db)):
    return _teacher_action(request, db, user, lambda: teams.teacher_create(db, user, name), lambda n: f'Team "{n}" created.',
                           'team_create', name=name.strip()[:60])


@router.post('/teacher/teams/assign')
def teacher_assign(request: Request, student: int = Form(0), team: str = Form(''), user=Depends(require_staff), db: Session = Depends(get_db)):
    s = db.get(User, student)
    return _teacher_action(request, db, user, lambda: teams.teacher_assign(db, user, student, team),
                           lambda ba: f'{s.full_name if s else "Student"}: ' + (f'now in "{ba[1]}".' if ba[1] else 'no team now.'),
                           'team_assign', student=student, team=team.strip()[:60] or None)


@router.post('/teacher/teams/delete')
def teacher_delete(request: Request, name: str = Form(''), user=Depends(require_staff), db: Session = Depends(get_db)):
    return _teacher_action(request, db, user, lambda: teams.teacher_delete(db, user, name), f'Team "{name}" removed.', 'team_delete', name=name[:60])


# ---------------- discussions (students and teaching staff of the course) ----------------

def require_member(request: Request, user=Depends(require_user), db: Session = Depends(get_db)):
    if not request.state.course_id:
        raise NoCourse()
    policy.require_feature('discussions')
    va = request.session.get('view_as')
    if va and user.has('admin'):             # 2.11.6 (QW-5 AC2): an admin viewing as a student sees what that student sees
        if request.method not in ('GET', 'HEAD'):
            raise HTTPException(403, 'You are viewing as a student: this view is read-only. Stop viewing as the student first.')
        target = db.get(User, va)
        if not target or not target.is_student:
            request.session.pop('view_as', None)
            raise HTTPException(404)
        request.state.real_user, request.state.user = user, target
        user = target
    if not (user.is_student or user.is_grader):
        raise HTTPException(403, 'Discussions are for the students and teachers of this course.')
    read_only_guard(request, db)
    return user


def _team(db, user):
    return teams.team_of(db, user.id) if user.is_student else None


@router.get('/discussions')
def discussions(request: Request, kind: str = '', week: int = 0, open: int = 0, user=Depends(require_member), db: Session = Depends(get_db)):
    team = _team(db, user)
    rows = disc.threads(db, user, team, kind or None, week or None, bool(open))
    staff, ids = disc.is_staff(user), [t.id for t in rows]
    starter = {t.id: (disc.shown_name(t.posts[0], staff), t.posts[0].anonymous) if t.posts else ('—', False) for t in rows}
    return render(request, 'discussions/index.html', user=user, rows=rows, counts=disc.reply_counts(db, ids),
                  kinds=disc.KINDS, kind=kind, week=week, only_open=open, team=team, staff=staff, starter=starter,
                  same=disc.mark_counts(db, ids), mine=disc.my_marks(db, user, ids), anon_ok=disc.anonymous_allowed(db),
                  unanswered=disc.unanswered_count(db) if staff else None)


@router.post('/discussions/new')
def discussion_new(request: Request, title: str = Form(''), body: str = Form(''), kind: str = Form('question'), week: str = Form(''),
                   team_only: str = Form(''), anonymous: str = Form(''), user=Depends(require_member), db: Session = Depends(get_db)):
    try:
        w = int(week) if week.strip() else None
        if w is not None and not 1 <= w <= policy.n_units():
            raise ValueError
    except ValueError:
        return go('/discussions', request, 'Choose a week from the list.', 'error')
    try:
        t = disc.create(db, user, _team(db, user), title, body, kind, w, bool(team_only), bool(anonymous))
    except disc.PostError as e:
        db.rollback()
        return go('/discussions', request, str(e), 'error')
    audit(db, request, user, 'thread_new', f'thread:{t.id}', kind=t.kind, team_only=bool(t.team), anonymous=t.posts[0].anonymous)
    db.commit()
    return go(f'/discussions/{t.id}', request, 'Posted.' + (' Your teachers will see it.' if t.kind == 'question' else ''))


def _thread(db, user, tid):
    from ..models import Thread
    from ..security import enter_course
    raw = db.get(Thread, tid)
    if raw is not None and raw.course_id != cid():          # a link from another course of yours: switch to it, as quiz links do
        try:
            enter_course(db, raw.course_id, 'grader')
        except HTTPException:
            try:
                enter_course(db, raw.course_id, 'student')
            except HTTPException:
                raise HTTPException(404)
        user.__dict__.pop('_mcache', None)
    t = disc.get(db, user, _team(db, user), tid)
    if t is None:
        raise HTTPException(404)
    return t


@router.get('/discussions/{tid}')
def discussion_page(tid: int, request: Request, user=Depends(require_member), db: Session = Depends(get_db)):
    t = _thread(db, user, tid)
    staff = disc.is_staff(user)
    posts = [p for p in t.posts if staff or not p.hidden]
    staff_ids = {u.id for u in db.scalars(select(User).where(User.id.in_([p.author_id for p in posts if p.author_id] or [-1])))
                 if u.is_grader}
    marks = disc.my_marks(db, user, [t.id])
    return render(request, 'discussions/thread.html', user=user, t=t, posts=posts, staff=staff, staff_ids=staff_ids,
                  edit=int(request.query_params.get('edit') or 0), names={p.id: disc.shown_name(p, staff) for p in posts},
                  same=disc.mark_counts(db, [t.id]).get(t.id, 0), my_same=(t.id, 'same') in marks,
                  following=(t.id, 'follow') in marks, anon_ok=disc.anonymous_allowed(db))


@router.post('/discussions/{tid}/reply')
def discussion_reply(tid: int, request: Request, body: str = Form(''), anonymous: str = Form(''), user=Depends(require_member),
                     db: Session = Depends(get_db)):
    t = _thread(db, user, tid)
    try:
        p = disc.reply(db, user, t, body, bool(anonymous))
    except disc.PostError as e:
        db.rollback()
        return go(f'/discussions/{tid}', request, str(e), 'error')
    audit(db, request, user, 'thread_reply', f'post:{p.id}', thread=tid, anonymous=p.anonymous)
    db.commit()
    return go(f'/discussions/{tid}#p{p.id}', request, 'Reply posted.')


@router.post('/discussions/{tid}/post/{pid}/edit')
def discussion_edit(tid: int, pid: int, request: Request, body: str = Form(''), user=Depends(require_member), db: Session = Depends(get_db)):
    t = _thread(db, user, tid)
    p = db.get(Post, pid)
    if p is None or p.thread_id != t.id or (p.hidden and not disc.is_staff(user)):
        raise HTTPException(404)
    try:
        disc.edit(db, user, p, body)
    except disc.PostError as e:
        db.rollback()
        return go(f'/discussions/{tid}', request, str(e), 'error')
    audit(db, request, user, 'post_edit', f'post:{p.id}', thread=tid)
    db.commit()
    return go(f'/discussions/{tid}#p{p.id}', request, 'Saved.')


@router.post('/discussions/{tid}/moderate')
def discussion_moderate(tid: int, request: Request, action: str = Form(''), post: int = Form(0), user=Depends(require_member),
                        db: Session = Depends(get_db)):
    t = _thread(db, user, tid)
    p = db.get(Post, post) if post else None
    if post and (p is None or p.thread_id != t.id):
        raise HTTPException(404)
    try:
        disc.moderate(db, user, t, action, p)
    except disc.PostError as e:
        raise HTTPException(403, str(e))           # nothing was changed; no rollback (the error page still needs the user)
    audit(db, request, user, 'thread_moderate', f'thread:{tid}', op=action, post=post or None)
    db.commit()
    return go(f'/discussions/{tid}', request, 'Done.')


@router.post('/discussions/{tid}/mark')
def discussion_mark(tid: int, request: Request, kind: str = Form(''), back: str = Form(''), user=Depends(require_member),
                    db: Session = Depends(get_db)):
    """2.11.6 (QW-5): "Same question" (+1) and Follow, one tap each; pressing again takes it back."""
    t = _thread(db, user, tid)
    try:
        on = disc.toggle_mark(db, user, t, kind)
    except disc.PostError as e:
        return go(f'/discussions/{tid}', request, str(e), 'error')
    audit(db, request, user, 'thread_mark', f'thread:{tid}', kind=kind, on=on)
    db.commit()
    msg = {('same', True): 'Added: you have the same question.', ('same', False): 'Removed your "same question".',
           ('follow', True): 'Following: you will be told about new replies (My notifications decides how).',
           ('follow', False): 'You no longer follow this topic.'}[(kind, on)]
    return go(f'/discussions#t{tid}' if back == 'list' else f'/discussions/{tid}', request, msg)


@router.post('/discussions/{tid}/post/{pid}/endorse')
def discussion_endorse(tid: int, pid: int, request: Request, on: str = Form('1'), user=Depends(require_member),
                       db: Session = Depends(get_db)):
    t = _thread(db, user, tid)
    p = db.get(Post, pid)
    if p is None or p.thread_id != t.id:
        raise HTTPException(404)
    try:
        disc.endorse(db, user, p, on == '1')
    except disc.PostError as e:
        raise HTTPException(403, str(e))
    audit(db, request, user, 'post_endorse', f'post:{p.id}', thread=tid, on=on == '1')
    db.commit()
    return go(f'/discussions/{tid}#p{p.id}', request, 'Endorsed.' if on == '1' else 'Endorsement removed.')
