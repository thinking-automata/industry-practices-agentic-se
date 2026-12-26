"""2.3: one personal timeline across every course a student takes: deadlines, quiz windows, reflections, peer feedback,
team meetings, the team deadline and open invitations. Grouped Overdue / Today / Tomorrow / This week / Next week / Later /
Completed, in course time. Read-only: it only shows what the course pages already hold."""
from datetime import timedelta

from sqlalchemy import select

from . import ctx, logic, policy, teams
from .i18n import gettext as _t
from .models import Attempt, Course, CourseMember, Submission, Task, now

KINDS = [('assignment', 'Assignments'), ('quiz', 'Quizzes'), ('reflection', 'Reflections and documents'), ('feedback', 'Peer feedback'),
         ('meeting', 'Meetings'), ('team', 'Team formation')]
GROUPS = ['Overdue', 'Today', 'Tomorrow', 'This week', 'Next week', 'Later', 'Missed', 'Completed']


def state(i, t=None):
    """2.13.0 (F1, F5): THE overdue rule, shared by the Timeline, the dashboard To do, the Week and the Team pages. Past its date and
    not done is 'overdue' while it can still be done (late work accepted, the form still open), else 'missed' (a closed quiz)."""
    t = t or now()
    if i['done']:
        return 'done'
    if i['when'] >= t:
        return 'upcoming'
    return 'overdue' if i.get('open', True) else 'missed'


def is_overdue(when, done, still_open=True, t=None):
    return state({'when': when, 'done': done, 'open': still_open}, t) == 'overdue' if when else False


def _course_items(db, user, course):
    from . import forms as F, peer
    from .routes.student import visible_tasks, week_quizzes
    out = []
    code = course.code
    t = now()
    tasks = visible_tasks(db, user) if policy.feature('assignments') else []
    subs = {s.task_id for s in db.scalars(select(Submission).join(Task, Task.id == Submission.task_id)
                                          .where(Submission.user_id == user.id, Task.course_id == course.id))}
    for x in tasks:
        if x.due_at:
            done = x.id in subs
            still = done or not logic.submission_blocked(x, None, t)
            out.append({'when': x.due_at, 'kind': 'assignment', 'title': x.title, 'url': f'/student/task/{x.id}', 'done': done, 'open': still,
                        'note': 'submitted' if done else (('overdue' if still else 'missed') if x.due_at < t else 'due'), 'course': code, 'cid': course.id})
    if policy.feature('quizzes'):
        qs = week_quizzes(db, user=user)
        tried = set(db.scalars(select(Attempt.quiz_id).where(Attempt.quiz_id.in_([q.id for q in qs]), Attempt.user_id == user.id,
                                                              Attempt.status == 'submitted'))) if qs else set()   # 2.15.0: one query
        for q in qs:
            if not q.closes_at or logic.quiz_state(q) in ('removed', 'locked'):
                continue
            used = q.id in tried
            closed = q.closes_at < t
            out.append({'when': q.closes_at, 'kind': 'quiz', 'title': q.title + ' ' + (_t('(graded)') if q.kind == 'graded' else _t('(practice)')),   # 2.15.0: in Bangla too
                        'url': f'/student/quiz/{q.id}', 'done': bool(used), 'open': not closed,
                        'note': 'attempted' if used else ('closed · not attempted' if closed else 'closes'), 'course': code, 'cid': course.id,
                        'start': q.opens_at})
    my_team = teams.team_of(db, user.id) if policy.feature('teams') else None
    if policy.feature('reflections') or policy.feature('templates'):
        for i in F.student_items(db, user, my_team):
            if i['due']:
                st = F.status_text(i)
                out.append({'when': i['due'], 'kind': 'reflection', 'title': i['t'].title + (' · ' + _t('week {n}').format(n=i['week']) if i['week'] else ''),
                            'url': i['url'], 'done': st.startswith('Submitted'), 'note': st.lower(), 'course': code, 'cid': course.id})
    if policy.feature('peer_feedback'):
        for f, rows in peer.todo(db, user):
            if f.closes_at:
                for key, label, st in rows:
                    closed = f.closes_at < t
                    out.append({'when': f.closes_at, 'kind': 'feedback', 'title': f'{f.title}: {label}', 'url': f'/feedback/{f.id}/{key}',
                                'done': st == 'submitted', 'open': not closed,
                                'note': 'submitted' if st == 'submitted' else ('closed' if closed else 'closes'), 'course': code, 'cid': course.id})
    if my_team and policy.feature('meetings'):
        from .models import Meeting
        for m in db.scalars(select(Meeting).where(Meeting.course_id == course.id, Meeting.team == my_team, Meeting.status.in_(('scheduled', 'held')),
                                                  Meeting.starts_at >= t - timedelta(days=7))):
            out.append({'when': m.starts_at, 'kind': 'meeting', 'title': m.title, 'url': f'/team/meetings/{m.id}', 'done': m.starts_at < t,
                        'note': 'held' if m.starts_at < t else 'starts', 'course': code, 'cid': course.id, 'minutes': m.duration_min or 60})
    if policy.feature('teams'):
        r = teams.rules(db)
        d = teams.deadline(r)
        if d and teams.formation_state(r) == 'open':
            out.append({'when': d, 'kind': 'team', 'title': _t('Team formation closes'), 'url': '/student/team', 'done': bool(my_team),
                        'note': 'you are in a team' if my_team else 'join or create a team', 'course': code, 'cid': course.id})
        for inv in teams.pending(db, to_user_id=user.id, kind='invite'):
            if inv.expires_at and not my_team:
                out.append({'when': inv.expires_at, 'kind': 'team', 'title': _t('Invitation to {team} expires').format(team=inv.team), 'url': f'/invite/{inv.id}',
                            'done': False, 'open': inv.expires_at >= t, 'note': 'answer it', 'course': code, 'cid': course.id})
    return out


def items(db, user, course_filter=None, kind_filter=None):
    """[{when, kind, title, url, done, note, course, cid}] for every course the user studies in (or one of them)."""
    cids = [m.course_id for m in db.scalars(select(CourseMember).where(CourseMember.user_id == user.id, CourseMember.role == 'student',
                                                                         CourseMember.active.is_(True)))]
    out = []
    for c in db.scalars(select(Course).where(Course.id.in_(cids)).order_by(Course.code)):
        if course_filter and c.id != course_filter:
            continue
        with ctx.using(c.id):
            out += _course_items(db, user, c)
    if kind_filter:
        out = [i for i in out if i['kind'] == kind_filter]
    out.sort(key=lambda i: i['when'])
    return out


def group(rows, tz):
    t = now().astimezone(tz)
    today = t.date()
    end_week = today + timedelta(days=6 - today.weekday() if today.weekday() < 6 else 6)   # through Sunday
    out = {g: [] for g in GROUPS}
    for i in rows:
        d = i['when'].astimezone(tz).date()
        st = state(i)
        if st == 'done':
            out['Completed'].append(i)
        elif st == 'overdue':
            out['Overdue'].append(i)
        elif st == 'missed':
            out['Missed'].append(i)
        elif d == today:
            out['Today'].append(i)
        elif d == today + timedelta(days=1):
            out['Tomorrow'].append(i)
        elif d <= end_week:
            out['This week'].append(i)
        elif d <= end_week + timedelta(days=7):
            out['Next week'].append(i)
        else:
            out['Later'].append(i)
    out['Missed'].sort(key=lambda i: i['when'], reverse=True)
    out['Completed'].sort(key=lambda i: i['when'], reverse=True)
    return [(g, out[g]) for g in GROUPS if out[g]]
