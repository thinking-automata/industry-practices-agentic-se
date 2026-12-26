"""2.3: one student's learning record as analytics, for two audiences.

- Faculty (Analytics > Individual student): any active student of the course, in a team or not.
- The student (My progress): only themselves, only results already released to them, no class ranking.

Each category returns one primary chart, a few figures, a table, a plain explanation and the next useful action. Figures
come from the same records as the grade book and the student pages; missing data is '–', never 0. Wording is neutral: the
page describes what is outstanding, it never labels a person.
"""
from datetime import timedelta

from sqlalchemy import select

from . import grades, logic, policy, teams
from .analytics import NO, Charts, fmt, table
from .ctx import course_id as cid
from .models import Attempt, Feedback, Quiz, Submission, Task, now

CATS = [('progress', 'Learning progress', 'My learning progress'),
        ('assessments', 'Assessment results', 'My assessment results'),
        ('quizzes', 'Quiz attempts', 'My quiz performance'),
        ('submissions', 'Submission history', 'My submission history'),
        ('reflections', 'Reflections', 'My reflection progress'),
        ('team', 'Team participation', 'My team responsibilities'),
        ('feedback', 'Feedback', 'My feedback'),
        ('upcoming', 'Outstanding and upcoming work', 'My upcoming work')]
PERIODS = [('term', 'Whole term'), ('4w', 'Last 4 weeks')]
MIN_COHORT = 5          # an anonymised class median is shown only when at least this many students have results


def categories(for_student):
    out = []
    for k, staff, mine in CATS:
        if k == 'quizzes' and not policy.feature('quizzes'):
            continue
        if k == 'reflections' and not (policy.feature('reflections') or policy.feature('templates')):
            continue
        if k == 'team' and not policy.feature('teams'):
            continue
        out.append((k, mine if for_student else staff))
    return out


def current_week():
    from datetime import date
    sem = policy.get('semester')
    if not sem.get('start'):
        return None
    n = (date.today() - date.fromisoformat(sem['start'])).days // 7 + 1
    return n if 1 <= n <= policy.n_units() else None


def weeks_in(period):
    ws = list(policy.units())
    cw = current_week()
    if period == '4w' and cw:
        ws = [w for w in ws if cw - 3 <= w <= cw]
    return ws


def _tasks(db, s):
    return [t for t in logic.tasks_for(db, s) if t.due_at or t.week]


def _subs(db, s):
    return {x.task_id: x for x in db.scalars(select(Submission).join(Task, Task.id == Submission.task_id)
                                             .where(Submission.user_id == s.id, Task.course_id == cid()))}


def outstanding(db, s, for_student):
    """Observable facts only: overdue work, missing reflections past their due time, no team while one is needed."""
    t = now()
    subs = _subs(db, s)
    out = []
    for x in _tasks(db, s):
        if x.due_at and x.due_at < t and x.id not in subs:
            out.append((f'{x.title}: not submitted (was due {fmt_dt(x.due_at)})', f'/student/task/{x.id}' if for_student else None))
    if policy.feature('reflections') or policy.feature('templates'):
        from . import forms as F
        for i in F.student_items(db, s):
            if i['due'] and i['due'] < t and F.status_text(i) in ('Not started', 'Draft saved'):
                out.append((f'{i["t"].title}{" · week " + str(i["week"]) if i["week"] else ""}: {F.status_text(i).lower()} (was due {fmt_dt(i["due"])})',
                            i['url'] if for_student else None))
    if policy.feature('teams') and not teams.team_of(db, s.id) and teams.formation_state(teams.rules(db)) == 'open':
        out.append(('Not in a project team yet', '/student/team' if for_student else None))
    return out


def fmt_dt(d):
    from .web import fmt_dt as f
    return f(d)


def header(db, s, for_student):
    _, res = grades.compute(db, [s], for_student=for_student)
    me = res[s.id]
    tasks_ = _tasks(db, s)
    subs = _subs(db, s)
    due = [x for x in tasks_ if x.due_at and x.due_at < now()]
    return {'name': s.full_name, 'sid': s.student_id or s.username, 'team': teams.team_of(db, s.id) if policy.feature('teams') else None,
            'overall': me.get('to_date'), 'submitted': sum(1 for x in tasks_ if x.id in subs), 'set': len(tasks_),
            'due_submitted': sum(1 for x in due if x.id in subs), 'due': len(due), 'outstanding': outstanding(db, s, for_student)}


def profile(db, s, cat, period='term', for_student=False):
    ch = Charts()
    fn = {'progress': _progress, 'assessments': _assessments, 'quizzes': _quizzes, 'submissions': _submissions,
          'reflections': _reflections, 'team': _team, 'feedback': _feedback, 'upcoming': _upcoming}.get(cat, _progress)
    v = fn(db, s, period, for_student, ch)
    v.setdefault('kpis', [])
    v.setdefault('actions', [])
    v.setdefault('details', None)
    return v


def _class_median(db, weeks):
    from .routes.student import class_medians
    med = class_medians(db)
    n = len([x for x in grades.class_students(db) if x.active])
    return {w: med.get(w, {}).get('graded') for w in weeks} if n >= MIN_COHORT else None


def _progress(db, s, period, for_student, ch):
    weeks = weeks_in(period)
    prog = logic.progress(db, [s], for_student=for_student)[s.id]
    rows = [w for w in weeks if prog[w]['graded'] is not None or prog[w]['practice_n'] or prog[w]['tasks']]
    labels = [policy.unit_label(w, titled=False) for w in rows]
    series = [{'name': 'Graded quiz %', 'values': [prog[w]['graded'] for w in rows]},
              {'name': 'Assignments submitted %', 'values': [round(100 * prog[w]['submitted'] / prog[w]['tasks']) if prog[w]['tasks'] else None for w in rows]}]
    med = _class_median(db, rows) if for_student else None
    if med and any(v is not None for v in med.values()):
        series.append({'name': 'Class median, graded quiz %', 'values': [med[w] for w in rows]})
    done = sum(prog[w]['submitted'] for w in rows)
    total = sum(prog[w]['tasks'] for w in rows)
    return {'chart': ch.xy('line', 'Progress week by week', labels, series, top=100, unit='%'),
            'kpis': [('Weeks with activity', fmt(len(rows))), ('Assignments submitted', f'{done} of {total}' if total else NO)],
            'table': table('Week by week', ['Week', 'Graded quiz', 'Practice (best · attempts)', 'Assignments submitted'],
                           [[policy.unit_label(w, titled=False), fmt(prog[w]['graded'], '%') if prog[w]['graded'] is not None else
                             ('awaiting release' if prog[w]['graded_hidden'] else NO),
                             f'{prog[w]["practice_best"]}% · {prog[w]["practice_n"]}' if prog[w]['practice_n'] else NO,
                             f'{prog[w]["submitted"]} of {prog[w]["tasks"]}' if prog[w]['tasks'] else NO] for w in rows]),
            'explain': 'Each point is one week: the best counted graded-quiz score and the share of that week\'s assignments submitted. '
                       'A gap means no data, not zero.' + (' The class median is anonymised and shown only for classes of at least '
                                                            f'{MIN_COHORT} students.' if for_student else '')}


def _assessments(db, s, period, for_student, ch):
    weeks = set(weeks_in(period))
    subs = _subs(db, s)
    rows, labels, vals = [], [], []
    t = now()
    for x in _tasks(db, s):
        if x.week and x.week not in weeks:
            continue
        sub = subs.get(x.id)
        g = logic.effective_grade(sub) if sub else None
        st = ('submitted late' if sub.is_late else 'submitted') if sub else ('missing' if x.due_at and x.due_at < t else 'not due yet')
        rows.append([x.title, fmt_dt(x.due_at) if x.due_at else NO, st, f'{fmt(g)} / {fmt(x.max_points)}' if g is not None else ('not marked yet' if sub else NO)])
        if g is not None:
            labels.append(x.title)
            vals.append(round(100 * g / x.max_points) if x.max_points else None)
    applies = logic.quiz_filter(db)
    for q in db.scalars(select(Quiz).where(Quiz.course_id == cid(), Quiz.kind == 'graded', Quiz.present.is_(True)).order_by(Quiz.week)):
        if q.week not in weeks or (for_student and not logic.results_visible(q)) or not applies(q, s.id):
            continue
        best = [a.percent for a in db.scalars(select(Attempt).where(Attempt.quiz_id == q.id, Attempt.user_id == s.id, logic.graded_attempt_filter()))
                if not a.needs_grading]
        rows.append([q.title, fmt_dt(q.closes_at) if q.closes_at else NO, 'attempted' if best else 'no counted attempt', f'{max(best)}%' if best else NO])
        if best:
            labels.append(q.title)
            vals.append(max(best))
    return {'chart': ch.xy('bar', 'Marked results (% of the maximum)', labels, [{'name': 'Result %', 'values': vals}], top=100, unit='%'),
            'kpis': [('Marked results', fmt(len(vals))), ('Missing', fmt(sum(1 for r in rows if r[2] == 'missing')))],
            'table': table('Assignments and graded quizzes', ['Assessment', 'Due or closes', 'Status', 'Result'], rows),
            'explain': 'Assignment results include any late penalty. Graded quizzes show the best counted attempt'
                       + (' that your teacher has released.' if for_student else ' (voided attempts excluded unless the course counts them).')}


def _quizzes(db, s, period, for_student, ch):
    weeks = set(weeks_in(period))
    quizzes = {q.id: q for q in db.scalars(select(Quiz).where(Quiz.course_id == cid(), Quiz.present.is_(True)))}
    atts = [a for a in db.scalars(select(Attempt).where(Attempt.user_id == s.id, Attempt.quiz_id.in_(list(quizzes) or [-1])).order_by(Attempt.started_at))
            if quizzes[a.quiz_id].week in weeks]
    rows, labels, vals = [], [], []
    for a in atts:
        q = quizzes[a.quiz_id]
        hidden = for_student and q.kind == 'graded' and not logic.results_visible(q)
        score = 'awaiting release' if hidden else ('being marked' if a.needs_grading else (f'{a.percent}%' if a.status != 'in_progress' else 'in progress'))
        rows.append([q.title, str(a.number), {'submitted': 'counted', 'voided': 'voided', 'in_progress': 'in progress'}.get(a.status, a.status),
                     score, fmt_dt(a.submitted_at) if a.submitted_at else NO])
        if a.status == 'submitted' and not hidden and not a.needs_grading:
            labels.append(f'{q.title[:18]} #{a.number}')
            vals.append(a.percent)
    remaining = 0
    for q in quizzes.values():
        if logic.quiz_state(q) == 'open':
            remaining += max(0, logic.attempts_allowed(db, q, s) - logic.attempts_used(db, q, s))
    return {'chart': ch.xy('line', 'Score per submitted attempt, in order', labels, [{'name': 'Score %', 'values': vals}], top=100, unit='%'),
            'kpis': [('Attempts', fmt(len(atts))), ('Voided', fmt(sum(1 for a in atts if a.status == 'voided'))),
                     ('Attempts left in open quizzes', fmt(remaining)), ('Being marked', fmt(sum(1 for a in atts if a.needs_grading)))],
            'table': table('Attempt history', ['Quiz', 'Attempt', 'Status', 'Score', 'Submitted'], rows),
            'explain': 'Every attempt in order, practice and graded. Voided attempts are listed but do not count.'}


def _submissions(db, s, period, for_student, ch):
    weeks = weeks_in(period)
    subs = _subs(db, s)
    tasks_ = _tasks(db, s)
    by_week = {w: [x for x in tasks_ if x.week == w] for w in weeks}
    labels = [policy.unit_label(w, titled=False) for w in weeks if by_week[w]]
    cum, n = [], 0
    for w in weeks:
        if by_week[w]:
            n += sum(1 for x in by_week[w] if x.id in subs)
            cum.append(n)
    rows = [[x.title, fmt_dt(subs[x.id].submitted_at), 'late' if subs[x.id].is_late else 'on time',
             'marked' if subs[x.id].graded_at else 'waiting for marking'] for x in tasks_ if x.id in subs]
    return {'chart': ch.xy('line', 'Submissions so far (cumulative)', labels, [{'name': 'Submitted', 'values': cum}]),
            'kpis': [('Submitted', fmt(len(rows))), ('Late', fmt(sum(1 for r in rows if r[2] == 'late')))],
            'table': table('Submissions', ['Assignment', 'Submitted', 'Timing', 'Marking'], rows),
            'explain': 'The line climbs by one for every assignment handed in, week by week.'}


def _reflections(db, s, period, for_student, ch):
    from . import forms as F
    weeks = set(weeks_in(period)) | {0}
    items = [i for i in F.student_items(db, s) if i['week'] in weeks]
    rows, labels, vals = [], [], []
    for i in sorted(items, key=lambda i: (i['week'], i['t'].id)):
        st = F.status_text(i)
        fb = 'released' if i['r'] and i['r'].feedback and i['r'].feedback_released else ('written, not released' if i['r'] and i['r'].feedback and not for_student else NO)
        rows.append([i['t'].title, policy.unit_label(i['week'], titled=False) if i['week'] else NO, fmt_dt(i['due']) if i['due'] else NO, st, fb])
        if i['t'].kind == 'reflection' and i['week']:
            labels.append(policy.unit_label(i['week'], titled=False))
            vals.append(100 if st.startswith('Submitted') else 0)
    done = sum(1 for r in rows if r[3].startswith('Submitted'))
    return {'chart': ch.xy('bar', 'Weekly reflection submitted (100) or not yet (0)', labels, [{'name': 'Submitted', 'values': vals}], top=100),
            'kpis': [('Submitted', f'{done} of {len(rows)}' if rows else NO), ('Drafts', fmt(sum(1 for r in rows if r[3] == 'Draft saved')))],
            'table': table('Reflections and documents', ['Item', 'Week', 'Due', 'Status', 'Teacher feedback'], rows),
            'explain': 'Weekly reflections and team documents open so far. Draft text is never shown here, only its status.'}


def _team(db, s, period, for_student, ch):
    from .models import Meeting, TeamTask
    team = teams.team_of(db, s.id)
    if not team:
        return {'chart': ch.xy('bar', 'Team tasks', [], []), 'kpis': [('Team', 'none yet')],
                'table': table('Team participation', ['Item', 'Value'], [['Team', 'not in a team yet']]),
                'explain': 'This student is not in a team yet, so there is no team record.' if not for_student else 'You are not in a team yet.',
                'actions': [('Choose a team', '/student/team')] if for_student else []}
    tasks_ = list(db.scalars(select(TeamTask).where(TeamTask.course_id == cid(), TeamTask.team == team, TeamTask.assignee_id == s.id)))
    meets = [m for m in db.scalars(select(Meeting).where(Meeting.course_id == cid(), Meeting.team == team)) if m.attendance]
    att = [(m.attendance or {}).get(str(s.id)) or (m.attendance or {}).get(s.id) for m in meets]
    states = ['todo', 'in_progress', 'review', 'done']
    rows = [['Team', team], ['Team size', str(len(teams.members(db, team)))], ['Team tasks assigned', fmt(len(tasks_))],
            ['Team tasks done', fmt(sum(1 for x in tasks_ if x.status == 'done'))],
            ['Meetings with attendance recorded', fmt(len(meets))], ['Present', fmt(att.count('present'))], ['Apologies', fmt(att.count('apology'))],
            ['Absent', fmt(att.count('absent'))]]
    return {'chart': ch.xy('bar', 'My assigned team tasks by status' if for_student else 'Assigned team tasks by status',
                           ['To do', 'In progress', 'In review', 'Done'], [{'name': 'Tasks', 'values': [sum(1 for x in tasks_ if x.status == k) for k in states]}]),
            'kpis': [('Team', team), ('Tasks done', f'{sum(1 for x in tasks_ if x.status == "done")} of {len(tasks_)}' if tasks_ else NO)],
            'table': table('Team participation (this student\'s own records)', ['Item', 'Value'], rows),
            'explain': 'Only this person\'s own records: tasks assigned to them and their attendance. Team results are not used to judge an individual.',
            'actions': [('Team tasks', '/team/tasks'), ('Meetings', '/team/meetings')] if for_student else []}


def _feedback(db, s, period, for_student, ch):
    notes = list(db.scalars(select(Feedback).where(Feedback.course_id == cid(), Feedback.student_id == s.id).order_by(Feedback.created_at.desc())))
    graded = [x for x in _subs(db, s).values() if x.feedback and x.graded_at]
    rows = [['Teacher note', fmt_dt(n.created_at), (n.text[:120] + ('…' if len(n.text) > 120 else ''))] for n in notes[:20]]
    rows += [['Assignment feedback', fmt_dt(x.graded_at), x.task.title] for x in graded]
    by_month = {}
    for n in notes:
        k = n.created_at.strftime('%Y-%m')
        by_month[k] = by_month.get(k, 0) + 1
    labels = sorted(by_month)
    return {'chart': ch.xy('bar', 'Teacher notes per month', labels, [{'name': 'Notes', 'values': [by_month[k] for k in labels]}]),
            'kpis': [('Teacher notes', fmt(len(notes))), ('Unread by the student' if not for_student else 'Unread', fmt(sum(1 for n in notes if not n.read_at))),
                     ('Assignments with feedback', fmt(len(graded)))],
            'table': table('Feedback received', ['Kind', 'When', 'About'], rows),
            'explain': 'Notes from teachers and feedback on marked assignments. Peer feedback is summarised on the Feedback page.',
            'actions': [('Read all feedback', '/student/feedback')] if for_student else []}


def _upcoming(db, s, period, for_student, ch):
    from . import timeline as TL
    from .models import Course
    course = db.get(Course, cid())
    items = [i for i in TL._course_items(db, s, course) if not i['done']]
    t = now()
    items.sort(key=lambda i: i['when'])
    over = [i for i in items if i['when'] < t]
    nxt = [i for i in items if i['when'] >= t]
    days = [(t + timedelta(days=d)).date() for d in range(14)]
    from .web import tz
    counts = [sum(1 for i in nxt if i['when'].astimezone(tz()).date() == d) for d in days]
    rows = [[fmt_dt(i['when']), i['title'], 'overdue' if i['when'] < t else i['note']] for i in over + nxt]
    return {'chart': ch.xy('bar', 'Items due per day, next 14 days', [d.strftime('%d %b') for d in days], [{'name': 'Items', 'values': counts}]),
            'kpis': [('Overdue', fmt(len(over))), ('Next 14 days', fmt(sum(counts)))],
            'table': table('Outstanding and upcoming', ['When', 'What', 'Status'], rows),
            'explain': 'Everything still open with a date: assignments, quiz windows, reflections, peer feedback, meetings and the team deadline.',
            'actions': [('My timeline', '/timeline')] if for_student else []}
