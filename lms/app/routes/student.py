"""Student portal: dashboard, weeks, graded quizzes, practice sets, tasks, feedback."""
import secrets

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import config, logic, quizfmt, settings
from .. import policy
from ..db import get_db
from ..models import Attempt, Feedback, Quiz, Submission, Task, now
from ..security import audit, csrf_protect, flash, require_student
from ..web import fmt_dt, render
from ..ctx import course_id as cid
from ..scope import scoped

from ..i18n import gettext as _t, has_team_word  # noqa: E402  2.12.6 (Q-5); 2.14.1 team names
router = APIRouter(prefix='/student', dependencies=[Depends(csrf_protect)])


def week_quizzes(db, week=None, user=None):
    q = select(Quiz).where(Quiz.course_id == cid(), Quiz.present.is_(True))
    if week:
        q = q.where(Quiz.week == week)
    out = [x for x in db.scalars(q.order_by(Quiz.week, Quiz.kind, Quiz.set_no)) if policy.week_open(x.week)]
    if user is not None:                                   # 2.17.0: a make-up only for its students; the quiz it replaces not for them
        out = [x for x in out if logic.quiz_for(x, user.id, db)]
    return out


def visible_tasks(db, user):
    return [t for t in logic.tasks_for(db, user) if not t.week or policy.week_open(t.week)]


@router.get('')
def dashboard(request: Request, user=Depends(require_student), db: Session = Depends(get_db)):
    prog = logic.progress(db, [user], for_student=True)[user.id]
    quizzes = week_quizzes(db, user=user)
    open_quizzes = [q for q in quizzes if logic.quiz_state(q) == 'open']
    weeks_with_content = sorted({q.week for q in quizzes} | {w for w, c in prog.items() if c['tasks']})
    t = now()
    tasks = visible_tasks(db, user)
    subs = {s.task_id: s for s in db.scalars(select(Submission).join(Task, Task.id == Submission.task_id)
                                              .where(Submission.user_id == user.id, Task.course_id == cid()))}
    upcoming = [x for x in tasks if x.due_at and x.due_at > t and x.id not in subs][:8]
    closing = [q for q in open_quizzes if q.closes_at]
    feedback = list(db.scalars(select(Feedback).where(Feedback.course_id == cid(), Feedback.student_id == user.id).order_by(Feedback.created_at.desc()).limit(5)))
    graded_subs = [s for s in subs.values() if s.graded_at]
    # what to do next (LMS audit issue 7): one list, most urgent first
    overdue = [x for x in tasks if x.due_at and x.due_at <= t and x.id not in subs and not logic.submission_blocked(x, None, t)]
    quiz_todo = [q for q in open_quizzes if logic.attempts_used(db, q, user) < logic.attempts_allowed(db, q, user)]
    from .. import teams as _teams
    tr = _teams.rules(db)
    my_team = _teams.team_of(db, user.id)
    invites = _teams.pending(db, to_user_id=user.id, kind='invite') if not my_team else []
    needs_team = not my_team and _teams.formation_state(tr) == 'open'
    from datetime import date as _date
    sem = settings.get(db, 'semester')
    cur_week = None
    if sem.get('start'):
        n = (_date.today() - _date.fromisoformat(sem['start'])).days // 7 + 1
        cur_week = n if 1 <= n <= policy.n_units() and policy.week_open(n) else None
    from .. import automation as _auto, forms as _F, peer as _peer
    forms_todo = []
    if policy.feature('reflections') or policy.feature('templates'):
        for i in _F.student_items(db, user, my_team):
            st = _F.status_text(i)
            if st in ('Not started', 'Draft saved') and (i['week'] == 0 or i['week'] == max(_F.open_weeks(i['t']) or [0])):
                i['status_text'] = st
                forms_todo.append(i)
    forms_todo.sort(key=lambda i: (i['due'] is None, i['due'] or t))
    peer_todo = [(f, key, label) for f, rows in (_peer.todo(db, user) if policy.feature('peer_feedback') else []) for key, label, st in rows if st != 'submitted']
    from ..models import Meeting, TeamTask
    meeting = db.scalar(select(Meeting).where(Meeting.course_id == cid(), Meeting.team == my_team, Meeting.status == 'scheduled', Meeting.starts_at >= t)
                        .order_by(Meeting.starts_at).limit(1)) if my_team and policy.feature('meetings') else None
    my_tasks = list(db.scalars(select(TeamTask).where(TeamTask.course_id == cid(), TeamTask.assignee_id == user.id, TeamTask.status != 'done')
                               .order_by(TeamTask.due_at.is_(None), TeamTask.due_at).limit(5))) if my_team and policy.feature('workspace') else []
    nxt = _next_activity(overdue, invites, needs_team and policy.feature('teams'), _teams.deadline(tr), quiz_todo, forms_todo, peer_todo, upcoming, my_tasks, meeting)
    home = _home_extras(db, user, tr, my_team, needs_team and policy.feature('teams'))
    from .. import officehours as _oh, resources as _resources, timeline as _TL   # 2.12.1 (Q-6), 2.12.3 (Q-3)
    todo = _todo_groups(t, overdue, invites, needs_team and policy.feature('teams') and not home.get('team'), _teams.deadline(tr), quiz_todo,
                        forms_todo, peer_todo, my_tasks, meeting, upcoming, sum(1 for f in feedback if not f.read_at), home,
                        [n for n in _auto.unread(db, user) if n.kind not in ('team_invite', 'team_answer')],
                        materials=_resources.required_todo(db, user, cid()) if policy.feature('materials') else (),
                        bookings=_oh.my_bookings(db, user, cid()),
                        revisions=[(x, subs[x.id]) for x in tasks if x.id in subs and subs[x.id].revision_state == 'returned' and not subs[x.id].graded_at],
                        late_extra=[i for i in _TL.items(db, user, cid()) if _TL.state(i, t) == 'overdue'])
    n_todo = sum(len(rows) for _n, rows in todo)                    # 2.13.0 (F1): the count comes from the list it describes
    n_overdue = sum(len(rows) for name, rows in todo if name == 'Overdue')
    from .. import convos as _convos                       # 2.12.0 (Q-1)
    return render(request, 'student/dashboard.html', user=user, unread_msgs=_convos.unread_for_student(db, user, cid()), prog=prog, overdue=overdue, quiz_todo=quiz_todo, invites=invites,
                  home=home, todo_groups=todo, my_team=my_team, n_todo=n_todo, n_overdue=n_overdue,
                  needs_team=needs_team and policy.feature('teams'), team_deadline=_teams.deadline(tr), cur_week=cur_week,
                  forms_todo=forms_todo, peer_todo=peer_todo, meeting=meeting, my_tasks=my_tasks, nxt=nxt, reminders=_auto.unread(db, user), announcements=announcements_for(db, user), weeks=weeks_with_content, open_quizzes=open_quizzes,
                  upcoming=upcoming, closing=closing, feedback=feedback, unread=sum(1 for f in feedback if not f.read_at),
                  graded_subs=sorted(graded_subs, key=lambda s: s.graded_at, reverse=True)[:5], effective_grade=logic.effective_grade)


def _todo_groups(t, overdue, invites, needs_team, team_deadline, quiz_todo, forms_todo, peer_todo, my_tasks, meeting, upcoming, unread, home,
                 reminders=(), materials=(), revisions=(), bookings=(), late_extra=()):
    """2.11.6 (QW-6, S1): ONE To-do list for the student home, grouped Overdue / This week / Later. Each item: badge, title, url,
    when (or None), note, new (changed since the last visit). Items without a date that you can act on now count as This week."""
    from datetime import timedelta
    from ..web import fmt_dt
    changed = {c['url'] for c in home.get('changes', [])}
    items = []
    add = lambda badge, title, url, when=None, note='', late=False: items.append(
        {'badge': badge, 'title': title, 'url': url, 'when': when, 'note': note, 'late': late, 'new': url in changed})
    for i in invites:
        add('Team', (_t('Invitation to {team}') if has_team_word(i.team) else _t('Invitation to team {team}')).format(team=i.team), f'/invite/{i.id}', note=_t('from {name}').format(name=i.from_user.full_name if i.from_user else _t('a classmate')))
    if needs_team and not invites:
        add('Team', _t('Join a project team'), '/student/team', team_deadline)
    for x in overdue:
        add('Overdue', x.title, f'/student/task/{x.id}', x.due_at, _t('late work loses {n}%').format(n=x.late_penalty) if x.late_policy == 'penalty' and x.late_penalty else '', True)
    for q in quiz_todo:
        add('Quiz', q.title, f'/student/quiz/{q.id}', q.closes_at, _t('graded quiz') if q.kind == 'graded' else _t('practice set'))
    for i in forms_todo:
        add('Draft' if i['status_text'] == 'Draft saved' else ('Reflection' if i['t'].kind == 'reflection' else 'Document'), i['t'].title, i['url'], i['due'])
    for f, key, label in peer_todo:
        add('Peer feedback', f'{f.title}: {label}', f'/feedback/{f.id}/{key}', f.closes_at)
    for k in my_tasks:
        add('Team task', k.title, '/team/tasks', k.due_at)
    if meeting:
        add('Meeting', meeting.title, f'/team/meetings/{meeting.id}', meeting.starts_at)
    for x in upcoming:
        add('Assignment', x.title, f'/student/task/{x.id}', x.due_at)
    for b in bookings:                      # 2.12.3 (Q-3): booked office hours
        add('Office hours', _t('Meeting with {name}').format(name=b.slot.staff.full_name if b.slot.staff else _t('your teacher')), '/office-hours', b.slot.starts_at,
            b.slot.place or '')
    for x, s in revisions:                  # 2.12.2 (Q-4): returned for revision, with the student's own due date
        add('Revise', x.title, f'/student/task/{x.id}', s.revision_due_at, _t('returned for revision'))
    for r in materials:                     # 2.12.1 (Q-6): required files and links not marked done
        add('Material', r.title, f'/student/week/{r.week}', note=_t('required'))
    if unread:
        add('Feedback', _t('{n} new feedback notes').format(n=unread) if unread > 1 else _t('1 new feedback note'), '/student/feedback')
    urls = {i['url'] for i in items}
    badge_of = {'assignment': 'Overdue', 'quiz': 'Quiz', 'reflection': 'Reflection', 'feedback': 'Peer feedback', 'team': 'Team', 'meeting': 'Meeting'}
    for i in late_extra:                    # 2.13.0 (F1): everything the Timeline calls overdue (past weeks' forms too) is on the list
        if i['url'] not in urls:
            add(badge_of.get(i['kind'], 'Overdue'), i['title'], i['url'], i['when'], late=True)
            urls.add(i['url'])
    for n in reminders:                     # an unread reminder: on its item, or as its own item when nothing else covers it
        hit = [i for i in items if n.link and i['url'] == n.link]
        if hit:
            hit[0]['note'] = (hit[0]['note'] + ' · ' if hit[0]['note'] else '') + _t('reminder sent')
        elif (n.link or '/notifications') not in urls:
            add('Reminder', n.text, n.link or '/notifications')
            urls.add(n.link or '/notifications')
    week_end = t + timedelta(days=7)
    groups = {'Overdue': [], 'This week': [], 'Later': []}
    for i in items:
        g = 'Overdue' if i['late'] or (i['when'] and i['when'] < t) else ('Later' if i['when'] and i['when'] > week_end else 'This week')
        i['late'] = g == 'Overdue'
        groups[g].append(i)
    for g in groups.values():
        g.sort(key=lambda i: (i['when'] is None, i['when'] or t))
    return [(name, rows) for name, rows in groups.items() if rows]


def _home_extras(db, user, tr, my_team, needs_team):
    """2.3: what the redesigned Home adds: a greeting, the team card's facts, the next two weeks, what changed since the last
    visit, and the student's other courses."""
    from datetime import timedelta
    from .. import courses as _courses, teams as _teams, timeline as TL
    from ..models import Notification
    from ..web import tz
    t = now()
    hour = t.astimezone(tz()).hour
    greet = _t('Good morning') if hour < 12 else (_t('Good afternoon') if hour < 17 else _t('Good evening'))
    team = None
    if needs_team:
        mx = _teams.matrix(db, user.id, tr)
        d = _teams.deadline(tr)
        team = {'teams': len(mx), 'open_teams': sum(1 for x in mx if x['free'] > 0), 'free': sum(x['free'] for x in mx), 'deadline': d,
                'days': (d - t).days if d else None, 'create': tr.get('allow_create', True), 'mode': tr.get('mode') or 'open'}
    soon = [i for i in TL.items(db, user) if not i['done'] and i['when'] <= t + timedelta(days=14)][:8]
    since = user.prev_login_at
    changes = []
    if since:
        for n in db.scalars(select(Notification).where(Notification.user_id == user.id, Notification.created_at > since)
                            .order_by(Notification.created_at.desc()).limit(5)):
            changes.append({'text': n.text, 'url': f'/notifications/{n.id}/open', 'when': n.created_at})
        for a in [a for a in announcements_for(db, user, limit=10) if a.created_at > since][:3]:     # targeting respected
            changes.append({'text': _t('New announcement: {title}').format(title=a.title), 'url': '/student#announcements', 'when': a.created_at})
        n_fb = db.scalar(select(func.count()).select_from(Feedback).where(Feedback.course_id == cid(), Feedback.student_id == user.id,
                                                                          Feedback.created_at > since)) or 0
        if n_fb:
            changes.append({'text': f'{n_fb} new feedback note{"s" if n_fb > 1 else ""} from your teacher', 'url': '/student/feedback', 'when': since})
        changes.sort(key=lambda c: c['when'], reverse=True)
    others = [c for c, roles in _courses.my_courses(db, user) if c.id != cid() and 'student' in roles]
    full = {n for n, k in _teams.sizes(db).items() if k >= tr['max_size']}
    return {'full_teams': full, 'greet': greet, 'first': user.full_name.split()[0], 'team': team, 'soon': soon, 'changes': changes[:6],
            'since': since, 'others': others}


def _next_activity(overdue, invites, needs_team, team_deadline, quiz_todo, forms_todo, peer_todo, upcoming, my_tasks, meeting):
    """The single most useful next step, with the reason (overdue first, then what unblocks team work, then the nearest deadline)."""
    if overdue:
        x = overdue[0]
        return {'title': x.title, 'why': _t('Overdue since {when}.').format(when=fmt_dt(x.due_at)), 'url': f'/student/task/{x.id}', 'action': 'Submit it now'}
    if invites:
        return {'title': (_t('Answer the invitation to {team}') if has_team_word(invites[0].team) else _t('Answer the invitation to team {team}')).format(team=invites[0].team), 'why': _t('A classmate invited you.'), 'url': '/student/team', 'action': 'Answer'}
    if needs_team:
        return {'title': _t('Join a team'), 'why': _t('Choose before {when}.').format(when=fmt_dt(team_deadline)) if team_deadline else _t('Team work starts once you are in a team.'),
                'url': '/student/team', 'action': 'Choose a team'}
    cands = []
    for i in forms_todo:
        cands.append((i['due'], {'title': i['t'].title + (' · ' + _t('week {n}').format(n=i['week']) if i['week'] else ''),
                                 'why': ((_t('Due {when}.').format(when=fmt_dt(i['due'])) + ' ') if i['due'] else '') + (_t('You have a draft.') if i['status_text'] == 'Draft saved' else _t('Not started yet.')),
                                 'url': i['url'], 'action': 'Continue' if i['status_text'] == 'Draft saved' else 'Start'}))
    for q in quiz_todo:
        cands.append((q.closes_at, {'title': q.title, 'why': _t('Closes {when}.').format(when=fmt_dt(q.closes_at)) if q.closes_at else _t('Open now.'),
                                    'url': f'/student/quiz/{q.id}', 'action': 'Open the quiz'}))
    for x in upcoming:
        cands.append((x.due_at, {'title': x.title, 'why': _t('Due {when}.').format(when=fmt_dt(x.due_at)), 'url': f'/student/task/{x.id}', 'action': 'Open'}))
    for f, key, label in peer_todo:
        cands.append((f.closes_at, {'title': f'{f.title}: {label}', 'why': _t('Closes {when}.').format(when=fmt_dt(f.closes_at)) if f.closes_at else _t('Asked of you.'),
                                    'url': f'/feedback/{f.id}/{key}', 'action': 'Give feedback'}))
    for k in my_tasks:
        cands.append((k.due_at, {'title': k.title, 'why': _t('A team task assigned to you, due {when}.').format(when=fmt_dt(k.due_at)) if k.due_at else _t('A team task assigned to you.'),
                                 'url': '/team/tasks', 'action': 'Open tasks'}))
    if not cands:
        return None
    from datetime import datetime as _dt, timezone as _tz
    far = _dt.max.replace(tzinfo=_tz.utc)
    cands.sort(key=lambda c: c[0] or far)
    return cands[0][1]


@router.get('/week/{week}')
def week_page(week: int, request: Request, user=Depends(require_student), db: Session = Depends(get_db)):
    if not 1 <= week <= policy.n_units() or not policy.week_open(week):
        raise HTTPException(404)
    from .. import release                                  # 2.19.0: conditional release of a week
    why = release.check(db, user, 'week', week)
    if why:
        return render(request, 'student/locked.html', user=user, item_title=policy.unit_label(week), reasons=why, back='/student')
    quizzes = week_quizzes(db, week, user=user)
    rows = []
    for q in quizzes:
        atts = logic.attempts_of(db, q, user, include_void=True)          # voided ones are shown, marked "Voided"
        rows.append({'quiz': q, 'state': logic.quiz_state(q), 'used': logic.attempts_used(db, q, user), 'allowed': logic.attempts_allowed(db, q, user),
                     'best': logic.best_attempt(atts), 'attempts': atts, 'visible': logic.results_visible(q)})
    tasks = [t for t in visible_tasks(db, user) if t.week == week]
    subs = {s.task_id: s for s in db.scalars(select(Submission).where(Submission.user_id == user.id))}
    feedback = list(db.scalars(select(Feedback).where(Feedback.course_id == cid(), Feedback.student_id == user.id, Feedback.week == week).order_by(Feedback.created_at.desc())))
    steps = week_steps(db, user, week, rows, tasks, subs)
    from .. import resources as _RS                        # 2.12.1 (Q-6): files and links teachers added to this week
    resources = _RS.for_course(db, cid(), week) if policy.feature('materials') else []
    from .. import materials as _M
    return render(request, 'student/week.html', user=user, week=week, graded=[r for r in rows if r['quiz'].kind == 'graded'],
                  practice=[r for r in rows if r['quiz'].kind == 'practice'], tasks=tasks, subs=subs, feedback=feedback, steps=steps,
                  done=sum(1 for x in steps if x['done']), purpose=_week_purpose(week) if _has_materials(db) else _own_purpose(db, week),
                  more=_M.unit_pages(week) if _has_materials(db) else _own_pages(db, week),
                  locks={**{('quiz', r['quiz'].id): (release.check(db, user, 'quiz', r['quiz'].id) or [None])[0] for r in rows},
                         **{('task', t.id): (release.check(db, user, 'task', t.id) or [None])[0] for t in tasks}},
                  resources=resources, res_done=_RS.done_keys(db, user, cid()), describe=_RS.describe, big=_RS.BIG)


def _own_purpose(db, week):
    from .materials import week_content
    w = week_content(db, cid()).get(str(week))
    return f'{w["title"]}. {w["intro"]}' if w else None


def _own_pages(db, week):
    from .materials import week_content
    return [{'url': f'/materials/week/{week}', 'label': 'This week\'s objectives, lecture, reading, tutorial and practical'}] if week_content(db, cid()).get(str(week)) else []


def _has_materials(db):
    from ..models import Course
    c = db.get(Course, cid())
    return bool(policy.feature('materials') and c and (c.settings or {}).get('sync_repo'))


def _week_purpose(week):
    """The first paragraph of the week's overview (README.md) as the page's opening line, when the course has repo materials."""
    import os
    import re as _re
    p = os.path.join(config.CONTENT_DIR, 'weeks', f'week-{week:02d}', 'README.md')
    try:
        text = open(p, encoding='utf-8').read()
    except OSError:
        return None
    text = _re.sub(r'<!--.*?-->', '', text, flags=_re.S)
    for para in text.split('\n\n'):
        t = para.strip()
        if t and not t.startswith(('#', '<', '|', '!', '*Click', '[', '>', '-', '1.')):
            return _re.sub(r'[*_`]|\[([^\]]*)\]\([^)]*\)', lambda m: m.group(1) or '', t)[:400]
    return None


def week_steps(db, user, week, rows, tasks, subs):
    """'What you need to do' this week, from the course's own records; each step knows if it is done."""
    from .. import forms as _F, peer as _peer, teams as _teams
    from ..models import ProgressMark
    marks = {m.key for m in db.scalars(select(ProgressMark).where(ProgressMark.course_id == cid(), ProgressMark.user_id == user.id))}
    steps = []
    if _has_materials(db):
        key = f'read:week-{week:02d}'
        steps.append({'title': _t('Read the {unit} {week} overview').format(unit=_t(unit_name()), week=week), 'url': f'/materials/weeks/week-{week:02d}/README.md', 'done': key in marks,
                      'mark': key, 'action': 'Read'})
    if policy.feature('materials'):                         # 2.12.1 (Q-6): required files and links are steps
        from .. import resources as _RS
        for r in _RS.for_course(db, cid(), week):
            if r.required:
                steps.append({'title': r.title, 'url': f'/resource/{r.id}', 'done': _RS.mark_key(r) in marks, 'mark': _RS.mark_key(r), 'action': 'Open'})
    if policy.feature('teams') and week == 1 or (policy.feature('teams') and not _teams.team_of(db, user.id) and _teams.formation_state(_teams.rules(db)) == 'open'):
        inteam = bool(_teams.team_of(db, user.id))
        steps.append({'title': _t('Join your team'), 'url': '/student/team', 'done': inteam, 'action': 'Choose a team' if not inteam else 'Open team'})
    for r in rows:
        if r['quiz'].kind == 'graded' and r['state'] == 'open':
            steps.append({'title': r['quiz'].title, 'url': f'/student/quiz/{r["quiz"].id}', 'done': bool(r['attempts'] and any(a.status == 'submitted' for a in r['attempts'])),
                          'action': 'Open the quiz'})
    for t in tasks:
        steps.append({'title': t.title, 'url': f'/student/task/{t.id}', 'done': t.id in subs, 'action': 'Open', 'due': t.due_at})
    if policy.feature('reflections') or policy.feature('templates'):
        team = _teams.team_of(db, user.id)
        for i in _F.student_items(db, user, team):
            in_week = i['week'] == week
            if i['week'] == 0:              # a one-off activity: the week of its due date, else Week 1
                ws = _F.week_start(week)
                due = i['due']
                in_week = (ws and due and ws <= due.date() < ws + __import__('datetime').timedelta(days=7)) or (not due and week == 1)
            if in_week:
                steps.append({'title': i['t'].title, 'url': i['url'], 'done': i['status'] == 'submitted', 'action': 'Write it', 'due': i['due']})
    if policy.feature('peer_feedback'):
        for f, rws in _peer.todo(db, user):
            if f.week == week:
                steps.append({'title': f.title, 'url': '/feedback', 'done': all(st == 'submitted' for _, _, st in rws), 'action': 'Give feedback'})
    return steps


def unit_name():
    return (policy.get('structure') or {}).get('unit') or 'Week'


@router.post('/week/{week}/mark')
def week_mark(week: int, request: Request, key: str = Form(''), undo: str = Form(''), user=Depends(require_student), db: Session = Depends(get_db)):
    from ..models import ProgressMark
    if not key.startswith(('read:', 'res:')) or len(key) > 120:
        raise HTTPException(400)
    if key.startswith('res:'):                              # 2.12.1 (Q-6): only a file or link of this course and week
        from ..models import CourseResource
        r = db.get(CourseResource, int(key[4:])) if key[4:].isdigit() else None
        if r is None or r.course_id != cid() or r.week != week or not r.active:
            raise HTTPException(404)
    m = db.scalar(select(ProgressMark).where(ProgressMark.course_id == cid(), ProgressMark.user_id == user.id, ProgressMark.key == key))
    if undo and m:
        db.delete(m)
    elif not undo and not m:
        db.add(ProgressMark(course_id=cid(), user_id=user.id, key=key))
    db.commit()
    return RedirectResponse(f'/student/week/{week}', status_code=303)


def get_quiz(db, quiz_id, user=None):
    quiz = scoped(db, Quiz, quiz_id, 'student')
    if not quiz or not quiz.present or not policy.week_open(quiz.week) or (user is not None and not logic.quiz_for(quiz, user.id, db)):
        raise HTTPException(404)
    return quiz


@router.get('/quiz/{quiz_id}')
def quiz_page(quiz_id: int, request: Request, user=Depends(require_student), db: Session = Depends(get_db)):
    quiz = get_quiz(db, quiz_id, user)
    from .. import release                                  # 2.19.0: conditional release
    why = release.check(db, user, 'quiz', quiz.id)
    if why:
        return render(request, 'student/locked.html', user=user, item_title=quiz.title, reasons=why, back=f'/student/week/{quiz.week}')
    state = logic.state_for(db, quiz, user)                # 2.17.0: a personal window end keeps it open for this student
    mine = [a for a in logic.attempts_of(db, quiz, user, include_void=True) if a.status == 'in_progress' and logic.time_up(a)]
    if mine and not request.session.get('view_as'):
        for a in mine:
            logic.finalize_expired(db, a)            # LMS-019
        db.commit()
    atts = logic.attempts_of(db, quiz, user, include_void=True)
    allowed = logic.attempts_allowed(db, quiz, user)
    used = logic.attempts_used(db, quiz, user)
    acc = logic.accommodation(db, quiz.id, user.id)
    cacc = logic.course_accommodation(db, quiz.course_id, user.id)      # 2.18.0: course-wide extra time
    ctx = dict(user=user, quiz=quiz, state=state, attempts=atts, used=used, allowed=allowed, visible=logic.results_visible(quiz),
               start_minutes=logic.minutes_on_start(quiz, acc, cacc=cacc) if quiz.kind == 'graded' and state == 'open' else None,
               window_end=logic.window_end(quiz, acc, cacc))
    if quiz.kind == 'practice' and state == 'open' and used < allowed:
        seed = secrets.randbelow(10 ** 6)
        ctx.update(questions=quizfmt.public_quiz(quiz.content, seed), action=f'/student/practice/{quiz.id}', attempt=None)
    return render(request, 'student/quiz.html', **ctx)


@router.post('/quiz/{quiz_id}/start')
def start(quiz_id: int, request: Request, user=Depends(require_student), db: Session = Depends(get_db)):
    quiz = get_quiz(db, quiz_id, user)
    if quiz.kind != 'graded':
        raise HTTPException(400, 'Practice sets have no start step.')
    from .. import release
    if release.check(db, user, 'quiz', quiz.id):
        raise HTTPException(403, 'This quiz is not open for you yet.')
    a = logic.start_attempt(db, quiz, user)
    audit(db, request, user, 'attempt_start', f'attempt:{a.id}', quiz=quiz.key, number=a.number)
    db.commit()
    return RedirectResponse(f'/student/attempt/{a.id}', status_code=303)


def own_attempt(db, attempt_id, user):
    a = scoped(db, Attempt, attempt_id, 'student')
    if not a or a.user_id != user.id:
        raise HTTPException(404)
    return a


@router.get('/attempt/{attempt_id}')
def attempt_page(attempt_id: int, request: Request, user=Depends(require_student), db: Session = Depends(get_db)):
    a = own_attempt(db, attempt_id, user)
    quiz = a.quiz
    if a.status == 'in_progress' and logic.time_up(a) and request.method == 'GET' and not request.session.get('view_as'):
        logic.finalize_expired(db, a)                 # LMS-019: the time ran out; the saved answers were submitted
        audit(db, request, user, 'attempt_auto_submit', f'attempt:{a.id}', quiz=a.quiz.key, score=a.score)
        db.commit()
    if a.status == 'in_progress':
        ok, why = logic.can_submit(a, quiz)
        if not ok:
            raise HTTPException(403, why)
        return render(request, 'student/quiz.html', user=user, quiz=quiz, state='open', attempt=a, deadline=logic.deadline_of(a, grace=False),
                      draft=a.draft or {}, save_url=f'/student/attempt/{a.id}/save',
                      questions=quizfmt.public_quiz(a.snapshot, a.seed), action=f'/student/attempt/{a.id}/submit',
                      attempts=[], used=0, allowed=0, visible=False)
    visible = logic.results_visible(quiz) and a.status == 'submitted'
    left = logic.attempts_allowed(db, quiz, user) - logic.attempts_used(db, quiz, user)
    answers = visible and logic.answers_visible(quiz, attempts_left=left)
    qs = {q['id']: q for q in a.snapshot['questions']} if answers else {}
    explains = {}
    if a.quiz.kind == 'practice':
        from .. import tasks as _t
        for x in a.answers:
            j = _t.latest_job(db, 'explain', f'attempt:{a.id}:{x.question_id}')
            if j:
                explains[x.question_id] = j
    from .. import config as _c
    return render(request, 'student/result.html', user=user, quiz=quiz, attempt=a, visible=visible, rules=logic.attempt_rules(), has_discussions=True, answers_ok=answers, qs=qs, explains=explains, ai_ok=policy.ai_on("explain") and policy.ai_for(user),
                  public={q['id']: quizfmt.public_question(q, a.seed) for q in a.snapshot['questions']})


@router.post('/attempt/{attempt_id}/submit')
async def submit(attempt_id: int, request: Request, user=Depends(require_student), db: Session = Depends(get_db)):
    a = own_attempt(db, attempt_id, user)
    db.refresh(a, with_for_update=True)          # two submits at once (double click, two tabs): the second sees it submitted
    if a.status == 'in_progress' and logic.time_up(a):
        logic.finalize_expired(db, a)            # LMS-019: too late even with the grace; the answers saved in time count
        audit(db, request, user, 'attempt_auto_submit', f'attempt:{a.id}', quiz=a.quiz.key, score=a.score)
        db.commit()
        flash(request, _t('The time limit had passed, so the answers saved before it ran out were submitted.'), 'error')
        return RedirectResponse(f'/student/attempt/{a.id}', status_code=303)
    ok, why = logic.can_submit(a, a.quiz)
    if not ok:
        raise HTTPException(403, why)
    form = await request.form()
    logic.record_answers(db, a, {k: form.getlist(k) for k in form.keys()})
    auto = request.query_params.get('auto') == '1'
    audit(db, request, user, 'attempt_auto_submit' if auto else 'attempt_submit', f'attempt:{a.id}', quiz=a.quiz.key, score=a.score, max=a.max_score)
    if auto:
        a.auto_submitted = True
    db.commit()
    flash(request, _t('The time ran out, so your answers were submitted.') if auto else _t('Your answers were submitted.'))
    return RedirectResponse(f'/student/attempt/{a.id}', status_code=303)


@router.post('/attempt/{attempt_id}/save')
async def save_attempt(attempt_id: int, request: Request, user=Depends(require_student), db: Session = Depends(get_db)):
    """Autosave (LMS-019), called by quiz.js a moment after each change. JSON: {saved, at, time_up}."""
    a = own_attempt(db, attempt_id, user)
    db.refresh(a, with_for_update=True)
    if a.status != 'in_progress':
        return JSONResponse({'saved': False, 'submitted': True})
    form = await request.form()
    ok = logic.save_draft(db, a, {k: form.getlist(k) for k in form.keys()})
    db.commit()
    return JSONResponse({'saved': ok, 'time_up': logic.time_up(a), 'at': a.saved_at.isoformat() if a.saved_at else None})


@router.post('/practice/{quiz_id}')
async def practice(quiz_id: int, request: Request, user=Depends(require_student), db: Session = Depends(get_db)):
    quiz = get_quiz(db, quiz_id, user)
    form = await request.form()
    a = logic.submit_practice(db, quiz, user, {k: form.getlist(k) for k in form.keys()})
    db.commit()
    return RedirectResponse(f'/student/attempt/{a.id}', status_code=303)


# ---------------- tasks ----------------

@router.get('/tasks')
def tasks_page(request: Request, user=Depends(require_student), db: Session = Depends(get_db)):
    tasks = visible_tasks(db, user)
    subs = {s.task_id: s for s in db.scalars(select(Submission).where(Submission.user_id == user.id))}
    return render(request, 'student/tasks.html', user=user, tasks=tasks, subs=subs, now=now(), effective_grade=logic.effective_grade)


def visible_task(db, task_id, user):
    from ..models import Task
    t = scoped(db, Task, task_id, 'student')
    if not t or not logic.task_visible(t, user) or (t.week and not policy.week_open(t.week)):
        raise HTTPException(404)
    return t


def _task_lock(db, task, user):
    from .. import release                                  # 2.19.0: conditional release
    return release.check(db, user, 'task', task.id)


@router.get('/task/{task_id}')
def task_page(task_id: int, request: Request, user=Depends(require_student), db: Session = Depends(get_db)):
    task = visible_task(db, task_id, user)
    why = _task_lock(db, task, user)
    if why:
        return render(request, 'student/locked.html', user=user, item_title=task.title, reasons=why, back='/student/tasks')
    sub = db.scalar(select(Submission).where(Submission.task_id == task.id, Submission.user_id == user.id))
    return render(request, 'student/task.html', user=user, task=task, sub=sub, blocked=logic.submission_blocked(task, sub),
                  now=now(), effective_grade=logic.effective_grade, versions=logic.versions(db, sub) if sub else [])


@router.post('/task/{task_id}')
async def submit_task(task_id: int, request: Request, text: str = Form(''), files: list[UploadFile] = File(default=[]),
                      user=Depends(require_student), db: Session = Depends(get_db)):
    task = visible_task(db, task_id, user)
    if _task_lock(db, task, user):
        raise HTTPException(403, 'This assignment is not open for you yet.')
    sub = db.scalar(select(Submission).where(Submission.task_id == task.id, Submission.user_id == user.id).with_for_update())
    blocked = logic.submission_blocked(task, sub)
    errors = [blocked] if blocked else []
    uploads = []
    if not errors:
        if not task.allow_files:
            files = []
        uploads, errors = await logic.read_uploads(files)
    if not errors and not text.strip() and not uploads and not (sub and sub.files):
        errors = ['Write something or attach at least one file.']
    if errors:
        return render(request, 'student/task.html', status_code=400, user=user, task=task, sub=sub, blocked=blocked, errors=errors,
                      text=text, now=now(), effective_grade=logic.effective_grade, versions=logic.versions(db, sub) if sub else [])
    t = now()
    if not sub:
        sub = Submission(task_id=task.id, user_id=user.id, version=1)
        db.add(sub)
        db.flush()
    else:                                                   # 2.12.2 (Q-4): the earlier version is kept, numbered
        logic.snapshot(db, sub)
        sub.version = (sub.version or 1) + 1
        logic.clear_marking(sub)                            # feedback, AI and similarity belong to the earlier version
        if sub.revision_state == 'returned':
            sub.revision_state = 'resubmitted'
    sub.text = text[:100000]
    sub.submitted_at = t
    due = logic.due_for(task, sub)                          # the individual due date after a return for revision
    sub.is_late = bool(due and t > due)
    if uploads:
        logic.remove_files(sub, keep=logic.kept_files(db, sub))
        for name, data in uploads:
            logic.store_file(sub, name, data)
    audit(db, request, user, 'task_submit', f'submission:{sub.id}', task=task.id, files=len(sub.files), late=sub.is_late, version=sub.version)
    db.commit()
    flash(request, _t('Your work was submitted. It is marked late.') if sub.is_late else _t('Your work was submitted.'))
    return RedirectResponse(f'/student/task/{task.id}', status_code=303)


@router.get('/feedback')
def feedback_page(request: Request, user=Depends(require_student), db: Session = Depends(get_db)):
    items = list(db.scalars(select(Feedback).where(Feedback.course_id == cid(), Feedback.student_id == user.id).order_by(Feedback.created_at.desc())))
    subs = [s for s in db.scalars(select(Submission).join(Task, Task.id == Submission.task_id).where(Submission.user_id == user.id, Task.course_id == cid()))
            if s.feedback or s.graded_at]
    atts = [a for a in db.scalars(select(Attempt).join(Quiz, Quiz.id == Attempt.quiz_id).where(Attempt.user_id == user.id, Attempt.feedback.is_not(None),
                                                                                         Quiz.course_id == cid()))
            if logic.results_visible(a.quiz) and a.status == 'submitted']
    from .. import replies as _R
    from ..models import FormResponse
    resps = list(db.scalars(select(FormResponse).where(FormResponse.course_id == cid(), FormResponse.user_id == user.id,
                                                       FormResponse.feedback_released.is_(True), FormResponse.feedback.is_not(None))))
    page = render(request, 'student/feedback.html', user=user, items=items, subs=subs, atts=atts, resps=resps,
                  counts=_R.counts_for(db, user, cid()), effective_grade=logic.effective_grade)
    if not request.session.get('view_as'):          # an admin viewing as the student changes nothing
        for f in items:
            if not f.read_at:
                f.read_at = now()
        db.commit()
    return page


# ---------------- 1.2: announcements, progress figures, explain my mistake ----------------

import json as _json  # noqa: E402
import statistics as _st  # noqa: E402

from .. import grades, jobs, tasks as ai_tasks  # noqa: E402
from ..models import Announcement, User  # noqa: E402


def announcements_for(db, user, limit=5):
    q = select(Announcement).where(Announcement.course_id == cid(), Announcement.active.is_(True)).order_by(Announcement.created_at.desc()).limit(limit * 3)
    return [a for a in db.scalars(q) if a.target == 'all' or (a.target == 'team' and a.target_team and a.target_team == user.team)][:limit]


def class_medians(db):
    cached = jobs.cache_get(f'student:medians:{cid()}')
    if cached:
        return {int(k): v for k, v in _json.loads(cached).items()}
    studs = list(db.scalars(select(User).where(User.class_member(), User.active.is_(True))))
    prog = logic.progress(db, studs, for_student=True)       # unreleased graded scores never reach a student, not even as a median
    med = {}
    for w in policy.units():
        vals = [p[w]['graded'] for p in prog.values() if p[w]['graded'] is not None]
        pvals = [p[w]['practice_best'] for p in prog.values() if p[w]['practice_best'] is not None]
        med[w] = {'graded': _st.median(vals) if vals else None, 'practice': _st.median(pvals) if pvals else None}
    jobs.cache_set(f'student:medians:{cid()}', _json.dumps(med), 120)
    return med


@router.get('/progress')
def progress_page(request: Request, view: str = '', period: str = '', course: int = 0, user=Depends(require_student), db: Session = Depends(get_db)):
    """2.3: My progress, one view at a time (a dropdown), only this student's own released results."""
    from .. import courses as _courses, learner
    from ..security import switch_course
    mine = [c for c, roles in _courses.my_courses(db, user) if 'student' in roles]
    if course and course != cid() and course in [c.id for c in mine]:
        switch_course(request, db, course)
        user.__dict__.pop('_mcache', None)
    cats = learner.categories(True)
    view = view if view in dict(cats) else cats[0][0]
    period = period if period in dict(learner.PERIODS) else 'term'
    head = learner.header(db, user, True)
    prof = learner.profile(db, user, view, period, True)
    weights, res = grades.compute(db, [user], for_student=True) if view == 'assessments' else (None, None)
    linked = [(t, u) for t, u in head['outstanding'] if u]
    nxt = prof['actions'][0] if prof['actions'] else (linked[0] if linked else None)
    wp = logic.progress(db, [user], for_student=True)[user.id]          # 2.11.6 (QW-6): the week-by-week table moved here from Home
    return render(request, 'student/progress.html', user=user, cats=cats, view=view, period=period, periods=learner.PERIODS, head=head,
                  P=prof, weights=weights, mine=res[user.id] if res else None, courses=mine, nxt=nxt,
                  prog=wp, weeks={q.week for q in week_quizzes(db, user=user)} | {w for w, c in wp.items() if c['tasks']})


@router.post('/attempt/{attempt_id}/explain/{qid}')
def explain(attempt_id: int, qid: str, request: Request, user=Depends(require_student), db: Session = Depends(get_db)):
    a = own_attempt(db, attempt_id, user)
    if a.quiz.kind != 'practice' or a.status != 'submitted' or not policy.ai_on('explain') or not policy.ai_for(user):
        raise HTTPException(400, 'Explanations are available for practice attempts only.')
    ans = next((x for x in a.answers if x.question_id == qid), None)
    if not ans or ans.status not in ('wrong', 'partial'):
        raise HTTPException(404)
    target = f'attempt:{a.id}:{qid}'
    recent = ai_tasks.latest_job(db, 'explain', target)
    if not recent or recent.status == 'failed':
        ai_tasks.start_ai(db, 'explain', target, user, attempt_id=a.id, question_id=qid)
    return RedirectResponse(f'/student/attempt/{a.id}#q_{qid}', status_code=303)


@router.get('/announcements')
def all_announcements(request: Request, user=Depends(require_student), db: Session = Depends(get_db)):
    """2.11.6 (QW-6): the home shows the latest 3; every announcement for you is here."""
    return render(request, 'student/announcements.html', user=user, announcements=announcements_for(db, user, limit=50))
