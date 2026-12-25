"""Teacher analytics (2.2): one chosen view at a time.

Every view is one function returning a dict:
  {key, label, uses (the filters it reads), kpis, chart, table, extra, drill, definition, scope}
Table and drill cells are display strings, so the page and the CSV show exactly the same values.
Missing data is never shown as 0: it is '–' (no data) or a word such as 'not released'.

Who counts: class students only (User.class_member(): student role in this course, active membership, not a staff
preview record) whose account is active. Every query is limited to the current course (ctx.course_id).
The definitions are written out in docs/lms-enhancements/analytics-metric-definitions.md.
"""
import csv
import io
import math
import statistics
from collections import Counter
from urllib.parse import urlencode

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import grades, logic, policy
from . import teams as teams_mod
from .i18n import team_label
from .ctx import course_id as cid
from .models import Attempt, FormResponse, FormTemplate, Meeting, PeerForm, PeerResponse, Quiz, Submission, Task, TeamTask, now

NO = '–'          # no data (never the same as 0)

VIEWS = (           # key, label, the course feature it needs
    ('overview', 'Overview', None),
    ('progress', 'Weekly progress', None),
    ('quizzes', 'Quizzes', 'quizzes'),
    ('assignments', 'Assignments', 'assignments'),
    ('grades', 'Overall grades', None),
    ('teams', 'Team formation', 'teams'),
    ('reflections', 'Reflections', 'reflections'),
    ('peer_feedback', 'Peer feedback', 'peer_feedback'),
    ('meetings', 'Team meetings', 'meetings'),
    ('support', 'Students who may need help', None),
    ('attendance', 'Attendance', None),
)
LABELS = {k: lab for k, lab, _ in VIEWS}
USES = {'overview': ('team',), 'progress': ('week', 'team'), 'quizzes': ('quiz', 'team'), 'assignments': ('week', 'team'),
        'grades': ('team',), 'teams': (), 'reflections': ('template', 'week', 'team'), 'peer_feedback': ('team',),
        'meetings': ('team',), 'support': ('team',), 'attendance': ('team',)}
FILTER_KEYS = ('week', 'team', 'quiz', 'template')
# 2.3: the explorer's first choice. Individual student is its own scope (any student, in a team or not; no team needed first).
SCOPES = (('course', 'Course'), ('student', 'Individual student'), ('team', 'Team'), ('assessment', 'Assessment'))
SCOPE_VIEWS = {'course': ('overview', 'progress', 'grades', 'reflections', 'peer_feedback', 'support', 'attendance'),
               'team': ('teams', 'progress', 'grades', 'reflections', 'meetings', 'peer_feedback'),
               'assessment': ('quizzes', 'assignments')}


# ---------------- small helpers ----------------

def fmt(v, unit=''):
    if v is None:
        return NO
    if isinstance(v, float):
        v = round(v, 1)
        v = int(v) if v == int(v) else v
    return f'{v}{unit}'


def pct(a, b):
    return round(100 * a / b) if b else None


def median(xs):
    return round(statistics.median(xs), 1) if xs else None


def who(s):
    return f'{s.full_name} ({s.student_id or s.username})'


def kpi(label, value, note=''):
    return {'label': label, 'value': value, 'note': note}


def table(caption, head, rows):
    return {'caption': caption, 'head': head, 'rows': [[c if isinstance(c, str) else fmt(c) for c in r] for r in rows]}


def drill(title, head, rows, empty):
    """rows: [(user id or None, [cells])]; the first cell links to the student page when there is a user id."""
    return {'title': title, 'head': head, 'rows': [{'uid': u, 'cells': [c if isinstance(c, str) else fmt(c) for c in cells]} for u, cells in rows],
            'empty': empty}


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def class_students(db, team=None):
    s = [x for x in grades.class_students(db) if x.active]
    return [x for x in s if x.team == team] if team else s


def graded_quizzes(db):
    return list(db.scalars(select(Quiz).where(Quiz.course_id == cid(), Quiz.kind == 'graded', Quiz.present.is_(True))
                           .order_by(Quiz.week, Quiz.set_no, Quiz.id)))


def active_tasks(db):
    return list(db.scalars(select(Task).where(Task.course_id == cid(), Task.active.is_(True)).order_by(Task.week, Task.due_at, Task.id)))


def reflection_templates(db):
    return list(db.scalars(select(FormTemplate).where(FormTemplate.course_id == cid(), FormTemplate.kind == 'reflection',
                                                      FormTemplate.active.is_(True)).order_by(FormTemplate.id)))


def peer_forms(db):
    return list(db.scalars(select(PeerForm).where(PeerForm.course_id == cid(), PeerForm.active.is_(True)).order_by(PeerForm.id)))


def tpl_weeks(t):
    ws = sorted({w for w in (_int(x) for x in (t.weeks or [])) if w})
    return ws or [0]


# ---------------- charts: inline SVG geometry (drawn by teacher/analytics/_chart.html) ----------------

W, H, PL, PR, PT, PB = 640, 250, 46, 12, 14, 44
COLORS = ('an-s1', 'an-s2', 'an-s3', 'an-s4')


def _nice(v):
    if v <= 0:
        return 1
    p = 10 ** math.floor(math.log10(v))
    n = v / p
    return (1 if n <= 1 else 2 if n <= 2 else 5 if n <= 5 else 10) * p


def _short(text, room):
    n = max(3, int(room / 6.4))
    return text if len(text) <= n else text[:n - 1] + '…'


class Charts:
    """Builds chart dicts with ids unique on the page."""

    def __init__(self):
        self.n = 0

    def _id(self):
        self.n += 1
        return f'an-c{self.n}'

    def xy(self, kind, title, labels, series, top=None, unit=''):
        """kind: bar (grouped) | stacked | line. series: [{name, values, cls?}], values may hold None (no data)."""
        labels = [str(x) for x in labels]
        for i, s in enumerate(series):
            s.setdefault('cls', COLORS[i % len(COLORS)])
        c = {'id': self._id(), 'kind': kind, 'title': title, 'w': W, 'h': H, 'unit': unit, 'labels': labels,
             'legend': [{'name': s['name'], 'cls': s['cls']} for s in series], 'bars': [], 'lines': [], 'dots': [], 'missing': [],
             'cells': [], 'rowlabels': [], 'x0': PL, 'x1': W - PR, 'y0': H - PB}
        vals = [v for s in series for v in s['values'] if v is not None]
        if not labels or not vals:
            c['empty'] = True
            return c
        if kind == 'stacked':
            hi = max(sum(s['values'][i] or 0 for s in series) for i in range(len(labels)))
        else:
            hi = max(vals)
        top = top or _nice(hi)
        pw, ph = W - PL - PR, H - PT - PB
        base = PT + ph

        def y(v):
            return round(base - ph * min(v, top) / top, 1)
        c['yticks'] = [{'y': y(top * i / 4), 'text': fmt(round(top * i / 4, 1)) + unit} for i in range(5)]
        n = len(labels)
        gw = pw / n
        step = 1 if n <= 16 else 2
        c['xlabels'] = [{'x': round(PL + gw * (i + .5), 1), 'y': H - PB + 16, 'text': _short(lab, gw * step), 'full': lab}
                        for i, lab in enumerate(labels) if i % step == 0]
        if kind == 'line':
            for s in series:
                seg = []
                for i, v in enumerate(s['values'] + [None]):
                    if v is None:
                        if seg:
                            c['lines'].append({'cls': s['cls'], 'd': 'M' + ' L'.join(f'{px} {py}' for px, py in seg), 'title': s['name']})
                        seg = []
                        if i < n:
                            c['missing'].append({'x': round(PL + gw * (i + .5), 1), 'y': base - 4, 'title': f'{labels[i]}, {s["name"]}: no data'})
                        continue
                    px, py = round(PL + gw * (i + .5), 1), y(v)
                    seg.append((px, py))
                    c['dots'].append({'cx': px, 'cy': py, 'cls': s['cls'], 'title': f'{labels[i]}, {s["name"]}: {fmt(v, unit)}'})
            return c
        if kind == 'stacked':
            bw = gw * .6
            for i in range(n):
                x = round(PL + gw * i + gw * .2, 1)
                if all(s['values'][i] is None for s in series):
                    c['missing'].append({'x': round(x + bw / 2, 1), 'y': base - 4, 'title': f'{labels[i]}: no data'})
                    continue
                acc = 0
                for s in series:
                    v = s['values'][i]
                    if not v:
                        continue
                    y1, y2 = y(acc), y(acc + v)
                    c['bars'].append({'x': x, 'y': y2, 'w': round(bw, 1), 'h': round(y1 - y2, 1), 'cls': s['cls'],
                                      'title': f'{labels[i]}, {s["name"]}: {fmt(v, unit)}'})
                    acc += v
            return c
        k = len(series)
        bw = gw * .72 / k
        for j, s in enumerate(series):
            for i, v in enumerate(s['values']):
                x = round(PL + gw * i + gw * .14 + bw * j, 1)
                if v is None:
                    c['missing'].append({'x': round(x + bw / 2, 1), 'y': base - 4, 'title': f'{labels[i]}, {s["name"]}: no data'})
                    continue
                h = round(base - y(v), 1) if v else 1          # a hairline marks a real zero
                c['bars'].append({'x': x, 'y': round(base - h, 1), 'w': round(max(1, bw - 1), 1), 'h': h,
                                  'cls': s['cls'] + ('' if v else ' an-zero'), 'title': f'{labels[i]}, {s["name"]}: {fmt(v, unit)}'})
        return c

    def matrix(self, title, rows, places):
        """rows: [(team, [member names], status)] drawn as teams x places."""
        c = {'id': self._id(), 'kind': 'matrix', 'title': title, 'legend': [
            {'name': 'Filled place', 'cls': 'an-filled'}, {'name': 'Open place', 'cls': 'an-open'}, {'name': 'Over the limit', 'cls': 'an-over'}],
            'bars': [], 'lines': [], 'dots': [], 'missing': [], 'xlabels': [], 'yticks': [], 'cells': [], 'rowlabels': []}
        if not rows:
            c['empty'] = True
            return c
        cols = max([places] + [len(m) for _, m, _ in rows])
        lw, cs, gap = 150, 24, 6
        c['w'] = lw + cols * (cs + gap) + 10
        c['h'] = len(rows) * (cs + gap) + 30
        for i in range(cols):
            c['xlabels'].append({'x': lw + i * (cs + gap) + cs / 2, 'y': 14, 'text': str(i + 1), 'full': f'place {i + 1}'})
        for r, (team, ms, status) in enumerate(rows):
            yy = 22 + r * (cs + gap)
            c['rowlabels'].append({'x': lw - 8, 'y': yy + cs / 2 + 4, 'text': _short(team, lw - 10), 'full': f'{team}: {len(ms)} of {places} ({status})'})
            for i in range(cols):
                if i < len(ms):
                    cls, t = ('an-over' if i >= places else 'an-filled'), f'{team}, place {i + 1}: {ms[i]}' + (' (over the limit)' if i >= places else '')
                else:
                    cls, t = 'an-open', f'{team}, place {i + 1}: open'
                c['cells'].append({'x': lw + i * (cs + gap), 'y': yy, 'w': cs, 'h': cs, 'cls': cls, 'title': t})
        return c


# ---------------- filters and the list of views ----------------

def available(db):
    """The views this course uses: a view is hidden when its feature is off or it has no data source at all."""
    has = {'quizzes': bool(graded_quizzes(db)), 'assignments': bool(active_tasks(db)), 'reflections': bool(reflection_templates(db)),
           'peer_feedback': bool(peer_forms(db)),
           'meetings': db.scalar(select(Meeting.id).where(Meeting.course_id == cid()).limit(1)) is not None}
    from .models import ClassSession
    has['attendance'] = db.scalar(select(ClassSession.id).where(ClassSession.course_id == cid(), ClassSession.taken.is_(True)).limit(1)) is not None
    has['grades'] = has['quizzes'] or has['assignments']
    has['progress'] = has['grades']
    out = []
    for k, lab, feat in VIEWS:
        if feat and not policy.feature(feat):
            continue
        if not has.get(k, True):
            continue
        out.append((k, lab))
    return out


def options(db):
    return {'weeks': [(w, policy.unit_label(w, titled=False)) for w in policy.units()],
            'teams': teams_mod.names(db) if policy.feature('teams') else [],
            'quizzes': [(q.id, q.title) for q in graded_quizzes(db)],
            'templates': [(t.id, t.title) for t in reflection_templates(db)]}


def parse(db, params):
    """The view and filters from the query string; unknown values are dropped (never an error)."""
    views = available(db)
    keys = [k for k, _ in views]
    view = params.get('view') or 'overview'
    if view not in keys:
        view = 'overview'
    opt = options(db)
    f = {'week': _int(params.get('week')), 'team': (params.get('team') or '').strip() or None,
         'quiz': _int(params.get('quiz')), 'template': _int(params.get('template'))}
    if f['week'] not in [w for w, _ in opt['weeks']]:
        f['week'] = None
    if f['team'] not in opt['teams']:
        f['team'] = None
    if f['quiz'] not in [i for i, _ in opt['quizzes']]:
        f['quiz'] = None
    if f['template'] not in [i for i, _ in opt['templates']]:
        f['template'] = None
    return view, f, views, opt


def query(view, f, **change):
    q = {'view': view, **{k: f[k] for k in FILTER_KEYS}, **change}
    return urlencode([(k, v) for k, v in q.items() if v not in (None, '')])


# ---------------- the views ----------------

def v_overview(db, f, ch):
    S = class_students(db, f['team'])
    prog = logic.progress(db, S)
    weeks = sorted({w for p in prog.values() for w, c in p.items() if c['graded'] is not None or c['practice_n'] or c['tasks']})
    med_w, sub_w, prac_w, rows = [], [], [], []
    for w in weeks:
        g = [p[w]['graded'] for p in prog.values() if p[w]['graded'] is not None]
        t = sum(p[w]['tasks'] for p in prog.values())
        s = sum(p[w]['submitted'] for p in prog.values())
        m, sp, pr = median(g), pct(s, t), round(sum(p[w]['practice_n'] for p in prog.values()) / len(prog), 1) if prog else None
        med_w.append(m)
        sub_w.append(sp)
        prac_w.append(pr)
        rows.append([policy.unit_label(w, titled=False), fmt(m, '%'), len(g), fmt(sp, '%'), pr])
    _, res = grades.compute(db, S)
    td = [res[s.id]['to_date'] for s in S if res[s.id]['to_date'] is not None]
    tasks_all = sum(c['tasks'] for p in prog.values() for c in p.values())
    subs_all = sum(c['submitted'] for p in prog.values() for c in p.values())
    risk = logic.at_risk(db, S)
    return {
        'kpis': [kpi('Active students', fmt(len(S))),
                 kpi('Median overall grade to date', fmt(median(td), '%'), f'{len(td)} students with marks' if td else 'no marks yet'),
                 kpi('Assignments submitted', fmt(pct(subs_all, tasks_all), '%'), f'{subs_all} of {tasks_all}' if tasks_all else 'none set'),
                 kpi('Students who may need help', fmt(len(risk)), 'see the list below')],
        'chart': ch.xy('line', 'Weekly trend: graded quiz median and assignments submitted',
                       [f'W{w}' for w in weeks], [{'name': 'Graded quiz median %', 'values': med_w},
                                                  {'name': 'Assignments submitted %', 'values': sub_w}], top=100, unit='%'),
        'table': table('Weekly trend', ['Week', 'Graded quiz median', 'Students with a graded score', 'Assignments submitted',
                                        'Practice attempts per student'], rows),
        'drill': drill('Students who may need help', ['Student', 'Why'], [(r['user'].id, [r['name'], '; '.join(r['reasons'])]) for r in risk],
                       'No one is flagged.'),
        'risk': risk,
        'definition': 'Weeks that have any graded score, practice attempt or assignment. Graded quiz median: the median of each '
                      "student's best counted graded attempt in that week (voided attempts do not count). Assignments submitted: "
                      'submissions over the assignments each student was set that week. A week with nothing to measure shows – (no data), not 0.',
    }


def v_progress(db, f, ch):
    S = class_students(db, f['team'])
    prog = logic.progress(db, S)
    qweek = Counter(q.week for q in graded_quizzes(db))
    tweek = Counter(t.week for t in active_tasks(db) if t.week)
    labels, vals, rows, per_week = [], [], [], {}
    for w in policy.units():
        set_work = qweek[w] or tweek[w]
        done = []
        if set_work:
            for s in S:
                c = prog.get(s.id, {}).get(w)
                if c is None:
                    continue
                q_ok = not qweek[w] or c['graded'] is not None
                t_ok = c['submitted'] >= c['tasks']
                if q_ok and t_ok:
                    done.append(s)
                else:
                    why = ([] if q_ok else ['graded quiz not taken']) + ([] if t_ok else [f'{c["tasks"] - c["submitted"]} assignment(s) not submitted'])
                    per_week.setdefault(w, []).append((s, why))
        p = pct(len(done), len(S)) if set_work else None
        per_week.setdefault(w, [])
        labels.append(f'W{w}')
        vals.append(p)
        rows.append([policy.unit_label(w, titled=False), f'{qweek[w]} quiz, {tweek[w]} assignment' if set_work else 'no work set',
                     len(done) if set_work else None, len(S) if set_work else None, fmt(p, '%')])
    known = [v for v in vals if v is not None]
    k = [kpi('Students', fmt(len(S))), kpi('Weeks with set work', fmt(len(known))),
         kpi('Median weekly completion', fmt(median(known), '%'))]
    d = None
    if f['week']:
        w = f['week']
        k.append(kpi(f'{policy.unit_label(w, titled=False)} completion', fmt(vals[w - 1], '%'),
                     'no work set' if vals[w - 1] is None else ''))
        d = drill(f'Students who have not completed {policy.unit_label(w, titled=False)}', ['Student', 'Missing'],
                  [(s.id, [who(s), '; '.join(why)]) for s, why in per_week.get(w, [])],
                  'Everyone has completed this week.' if vals[w - 1] is not None else 'No work was set this week.')
    return {
        'kpis': k,
        'chart': ch.xy('bar', 'Week-by-week completion (% of students)', labels, [{'name': 'Completed %', 'values': vals}], top=100, unit='%'),
        'table': table('Week-by-week completion', ['Week', 'Set work', 'Students complete', 'Students', 'Completion'], rows),
        'drill': d, 'drill_hint': None if f['week'] else 'Choose a week to list the students who have not completed it.',
        'definition': "A student has completed a week when they have a counted attempt on the week's graded quiz (if it has one) and "
                      'have submitted every assignment of that week set for them. Completion = completed students / students. '
                      'Weeks with no graded quiz and no assignment show "no work set" and – (no data), not 0%.',
    }


BINS = [f'{i * 10}–{i * 10 + 9}' if i < 9 else '90–100' for i in range(10)]


def v_quizzes(db, f, ch):
    S = class_students(db, f['team'])
    qs = graded_quizzes(db)
    q = next((x for x in qs if x.id == f['quiz']), qs[0] if qs else None)
    ids = [s.id for s in S]
    by_user = {}
    if q and ids:
        for a in db.scalars(select(Attempt).join(Quiz, Quiz.id == Attempt.quiz_id).where(
                Attempt.quiz_id == q.id, Quiz.course_id == cid(), Attempt.user_id.in_(ids), logic.graded_attempt_filter())):
            by_user.setdefault(a.user_id, []).append(a)
    best = {}
    for uid, atts in by_user.items():
        a, pending = logic.best_for_grade(atts)
        if a:
            best[uid] = (a, pending)
    pcts = [a.percent for a, _ in best.values()]
    bins = [0] * 10
    for p in pcts:
        bins[min(9, p // 10)] += 1
    per_q = {}
    for a, _ in best.values():
        for ans in a.answers:
            d = per_q.setdefault(ans.question_id, [0.0, 0.0])
            d[0] += ans.points
            d[1] += ans.max_points
    qids = [x['id'] for x in (q.content.get('questions') or [])] if q else []
    qv = [round(100 * per_q[x][0] / per_q[x][1]) if x in per_q and per_q[x][1] else None for x in qids]
    pending = sum(1 for _, p in best.values() if p)
    missing = [s for s in S if s.id not in best]
    return {
        'title_note': q.title if q else None,
        'kpis': [kpi('Students with a counted attempt', f'{len(best)} of {len(S)}'),
                 kpi('Median score', fmt(median(pcts), '%'), '' if pcts else 'no data'),
                 kpi('Awaiting marking', fmt(pending), 'best attempt not fully marked'),
                 kpi('Results to students', 'released' if q and logic.results_visible(q) else 'not released')],
        'chart': ch.xy('bar', f'Score distribution: {q.title if q else ""}', BINS, [{'name': 'Students', 'values': bins if pcts else [None] * 10}]),
        'table': table('Score distribution (students per band, best counted attempt)', ['Score band %', 'Students'],
                       [[b, n if pcts else None] for b, n in zip(BINS, bins)]),
        'extra': [{'chart': ch.xy('bar', 'Per-question class score % (lower = harder)', qids, [{'name': 'Class score %', 'values': qv}], top=100, unit='%'),
                   'table': table('Per-question class score', ['Question', 'Class score'], [[x, fmt(v, '%')] for x, v in zip(qids, qv)])}],
        'drill': drill('Students without a counted attempt', ['Student', 'Status'], [(s.id, [who(s), 'no counted attempt']) for s in missing],
                       'Everyone has a counted attempt.'),
        'definition': "Each student's best counted attempt (the same one the grade book uses: logic.best_for_grade). Voided attempts never "
                      'count (unless the course rule counts them). This is the teacher view, so it uses submitted attempts whether or not '
                      'results are released. Per-question score = points earned / points possible over those attempts. A student with no '
                      'attempt is listed below, not counted as 0.',
    }


def v_assignments(db, f, ch):
    S = class_students(db, f['team'])
    from .web import fmt_dt
    ts = [t for t in active_tasks(db) if not f['week'] or t.week == f['week']]
    ids = [s.id for s in S]
    subs = {(x.task_id, x.user_id): x for x in db.scalars(select(Submission).where(
        Submission.user_id.in_(ids or [-1]), Submission.task_id.in_([t.id for t in ts] or [-1])))}
    t_now = now()
    labels, on, late, miss, open_, rows, drows = [], [], [], [], [], [], []
    for t in ts:
        el = [s for s in S if logic.task_visible(t, s)]
        o = la = m = op = 0
        for s in el:
            sub = subs.get((t.id, s.id))
            if sub:
                if sub.is_late:
                    la += 1
                else:
                    o += 1
            elif t.due_at and t.due_at < t_now:
                m += 1
                drows.append((s.id, [who(s), t.title, fmt_dt(t.due_at)]))
            else:
                op += 1
        labels.append(t.title)
        on.append(o)
        late.append(la)
        miss.append(m)
        open_.append(op)
        rows.append([t.title, policy.unit_label(t.week, titled=False) if t.week else NO, fmt_dt(t.due_at) or 'no deadline', len(el), o, la, m, op,
                     fmt(pct(o + la, len(el)), '%')])
    expected = sum(len([s for s in S if logic.task_visible(t, s)]) for t in ts)
    return {
        'kpis': [kpi('Assignments', fmt(len(ts))),
                 kpi('Submitted', fmt(pct(sum(on) + sum(late), expected), '%'), f'{sum(on) + sum(late)} of {expected}' if expected else 'none expected'),
                 kpi('Late', fmt(sum(late))), kpi('Missing after the deadline', fmt(sum(miss)))],
        'chart': ch.xy('stacked', 'Submissions per assignment', labels, [
            {'name': 'On time', 'values': on, 'cls': 'an-s1'}, {'name': 'Late', 'values': late, 'cls': 'an-s4'},
            {'name': 'Missing', 'values': miss, 'cls': 'an-bad'}, {'name': 'Not submitted, not yet due', 'values': open_, 'cls': 'an-s2'}]),
        'table': table('Submissions per assignment', ['Assignment', 'Week', 'Due', 'Expected', 'On time', 'Late', 'Missing',
                                                      'Not yet due', 'Submitted'], rows),
        'drill': drill('Missing submissions (deadline passed)', ['Student', 'Assignment', 'Due'], drows, 'No missing submissions.'),
        'definition': 'Expected = class students the assignment is set for (everyone, their team or them). On time / late = a submission '
                      'exists (a mark entered without a portal submission counts as submitted); late is the flag set at submission. '
                      'Missing = no submission and the deadline has passed. Before the deadline (or with no deadline) a student without a '
                      'submission is "not yet due", not missing.',
    }


def v_grades(db, f, ch):
    S = class_students(db, f['team'])
    _, res = grades.compute(db, S)
    vals = [res[s.id]['to_date'] for s in S if res[s.id]['to_date'] is not None]
    bins = [0] * 10
    for v in vals:
        bins[min(9, int(v // 10))] += 1
    low = sorted([s for s in S if res[s.id]['to_date'] is None or res[s.id]['to_date'] < 50],
                 key=lambda s: (res[s.id]['to_date'] is not None, res[s.id]['to_date'] or 0))
    return {
        'kpis': [kpi('Students with marks', f'{len(vals)} of {len(S)}'), kpi('Median overall to date', fmt(median(vals), '%')),
                 kpi('No marks yet', fmt(len(S) - len(vals)))],
        'chart': ch.xy('bar', "Distribution of overall grade 'to date'", BINS, [{'name': 'Students', 'values': bins if vals else [None] * 10}]),
        'table': table("Overall grade 'to date' (students per band)", ['Overall to date %', 'Students'],
                       [[b, n if vals else None] for b, n in zip(BINS, bins)]),
        'drill': drill('Below 50% to date, or no marks yet', ['Student', 'To date', 'Final (unmarked = 0)'],
                       [(s.id, [who(s), fmt(res[s.id]['to_date'], '%') if res[s.id]['to_date'] is not None else 'no marks yet',
                                fmt(res[s.id]['final'], '%')]) for s in low], 'No one is below 50%.'),
        'definition': "The course weighting applied to marked items only ('to date', the same figure as the Overall grades page): "
                      'each category is earned / possible over its marked items, then weighted over the categories that have marks. '
                      'A student with no marks yet is counted separately, not as 0%.',
    }


def v_teams(db, f, ch):
    S = class_students(db)
    ok = {s.id for s in S}
    r = teams_mod.rules(db)
    rows, trows = [], []
    complete = below = empty = 0
    for n in teams_mod.names(db):
        ms = [m for m in teams_mod.members(db, n) if m.id in ok]
        if not ms:
            status = 'empty'
            empty += 1
        elif teams_mod.is_complete(len(ms), r):          # the same rule as the Teams page and the attention list
            status = 'complete' + (' (full)' if len(ms) == r['max_size'] else '')
            complete += 1
        elif len(ms) < r['min_size']:
            status = 'below the minimum'
            below += 1
        else:
            status = 'over the limit'
        rows.append((n, [m.full_name for m in ms], status))
        trows.append([n, len(ms), r['max_size'], status, ', '.join(m.full_name for m in ms) or NO])
    without = [s for s in teams_mod.classmates_without_team(db) if s.id in ok]
    return {
        'kpis': [kpi('Complete teams', f'{complete} of {len(rows)}'), kpi('Below the minimum', fmt(below), f'minimum {r["min_size"]}, maximum {r["max_size"]}'),
                 kpi('Empty teams', fmt(empty)), kpi('Students without a team', f'{len(without)} of {len(S)}')],
        'chart': ch.matrix('Team formation: teams × places', rows, r['max_size']),
        'table': table('Team formation', ['Team', 'Members', 'Places', 'Status', 'Members'], trows),
        'drill': drill('Students without a team', ['Student'], [(s.id, [who(s)]) for s in without], 'Every student is in a team.'),
        'definition': "Places = the course's maximum team size. Complete = between the minimum and the maximum (the same rule as the "
                      'Teams page); below the minimum = 1 or more members but fewer than the minimum; empty = a team name with no members. Only active class '
                      'students count (staff preview records and removed students are left out).',
    }


def v_reflections(db, f, ch):
    S = class_students(db, f['team'])
    tpls = reflection_templates(db)
    t = next((x for x in tpls if x.id == f['template']), tpls[0] if tpls else None)
    if not t:
        return {'kpis': [], 'chart': None, 'table': table('Reflections', ['Week'], []), 'drill': None, 'definition': 'No reflection is set up.'}
    weeks = tpl_weeks(t)
    team_owned = t.owner == 'team'
    if team_owned:
        owners = {f't:{n}': (None, n) for n in sorted({s.team for s in S if s.team}, key=str.lower)}
        members = {}
        for s in S:
            if s.team:
                members.setdefault(s.team, []).append(s.full_name)
    else:
        owners = {f'u:{s.id}': (s, who(s)) for s in S}
    resp = {}
    for x in db.scalars(select(FormResponse).where(FormResponse.template_id == t.id, FormResponse.course_id == cid())):
        resp[(x.week, x.owner_key)] = x.status
    stat = {}
    for w in weeks:
        sub = sum(1 for k in owners if resp.get((w, k)) == 'submitted')
        dr = sum(1 for k in owners if resp.get((w, k)) == 'draft')
        stat[w] = (sub, dr, len(owners) - sub - dr)
    if f['week'] in weeks:
        w = f['week']
    else:
        with_data = [x for x in weeks if stat[x][0] or stat[x][1]]
        w = with_data[-1] if with_data else weeks[0]
    sub, dr, ns = stat[w]
    wl = policy.unit_label(w, titled=False) if w else 'once'
    unit = 'teams' if team_owned else 'students'
    lab = [f'W{x}' if x else 'Once' for x in weeks]
    rows = [[policy.unit_label(x, titled=False) if x else 'once', len(owners), stat[x][0], stat[x][1], stat[x][2],
             fmt(pct(stat[x][0], len(owners)), '%')] for x in weeks]
    pending = [(k, v) for k, v in owners.items() if resp.get((w, k)) != 'submitted']
    if team_owned:
        drows = [(None, [n, 'draft' if resp.get((w, k)) == 'draft' else 'not started', ', '.join(members.get(n, []))]) for k, (_, n) in pending]
        dhead = ['Team', 'Status', 'Members']
    else:
        drows = [(s.id, [n, 'draft' if resp.get((w, k)) == 'draft' else 'not started']) for k, (s, n) in pending]
        dhead = ['Student', 'Status']
    return {
        'title_note': f'{t.title} · {wl}',
        'kpis': [kpi(f'Submitted ({wl})', f'{sub} of {len(owners)}', unit), kpi('Completion', fmt(pct(sub, len(owners)), '%')),
                 kpi('Draft', fmt(dr)), kpi('Not started', fmt(ns))],
        'chart': ch.xy('stacked', f'{t.title}: responses per week', lab, [
            {'name': 'Submitted', 'values': [stat[x][0] for x in weeks], 'cls': 'an-s1'},
            {'name': 'Draft', 'values': [stat[x][1] for x in weeks], 'cls': 'an-s4'},
            {'name': 'Not started', 'values': [stat[x][2] for x in weeks], 'cls': 'an-s2'}]),
        'table': table(f'{t.title}: responses per week ({unit})', ['Week', 'Eligible', 'Submitted', 'Draft', 'Not started', 'Completion'], rows),
        'drill': drill(f'Not submitted yet ({wl})', dhead, drows, 'Everyone has submitted.'),
        'definition': f'Eligible = active class {unit} ({"one shared response per team" if team_owned else "one response per student"}). '
                      'Submitted = the response for that week is submitted; draft = saved but not submitted (drafts never count as '
                      'submitted); not started = no response. Completion = submitted / eligible. With no eligible '
                      f'{unit} completion shows – (no data).',
    }


def v_peer(db, f, ch):
    S_all = class_students(db)
    S = class_students(db, f['team'])
    size = Counter(s.team for s in S_all if s.team)
    ids = [s.id for s in S]
    forms = peer_forms(db)
    labels, exp_v, sub_v, rows, drows = [], [], [], [], []
    tot_e = tot_s = 0
    for pf in forms:
        got = Counter(r.from_user_id for r in db.scalars(select(PeerResponse).where(
            PeerResponse.form_id == pf.id, PeerResponse.course_id == cid(), PeerResponse.status == 'submitted',
            PeerResponse.from_user_id.in_(ids or [-1]))))
        e = s_ = 0
        for s in S:
            if pf.kind == 'peer':
                need = size[s.team] - 1 if s.team else 0
            elif pf.kind == 'team':
                need = 1 if s.team else 0
            else:
                need = 1
            have = min(got[s.id], need)
            e += need
            s_ += have
            if have < need:
                drows.append((s.id, [who(s), pf.title, f'{have} of {need}']))
        labels.append(pf.title)
        exp_v.append(e)
        sub_v.append(s_)
        rows.append([pf.title, pf.kind, e, s_, fmt(pct(s_, e), '%')])
        tot_e += e
        tot_s += s_
    return {
        'kpis': [kpi('Feedback forms', fmt(len(forms))), kpi('Expected responses', fmt(tot_e)), kpi('Submitted', fmt(tot_s)),
                 kpi('Completion', fmt(pct(tot_s, tot_e), '%'))],
        'chart': ch.xy('bar', 'Peer feedback: expected vs submitted responses', labels, [
            {'name': 'Expected', 'values': exp_v, 'cls': 'an-s2'}, {'name': 'Submitted', 'values': sub_v, 'cls': 'an-s1'}]),
        'table': table('Peer feedback per form', ['Form', 'Kind', 'Expected', 'Submitted', 'Completion'], rows),
        'drill': drill('Students with responses still to give', ['Student', 'Form', 'Submitted'], drows, 'Everyone has given all their responses.'),
        'definition': 'Expected per student: peer = one per teammate (team size − 1); team = one if the student is in a team; course and '
                      'self = one. Submitted = submitted responses from that student, capped at what is expected (drafts do not count). '
                      'Completion = submitted / expected; with nothing expected it shows – (no data).',
    }


def v_meetings(db, f, ch):
    from .web import fmt_dt
    S = class_students(db)
    names = sorted({s.team for s in S if s.team} | set(teams_mod.names(db)), key=str.lower)
    if f['team']:
        names = [n for n in names if n == f['team']]
    ms = [m for m in db.scalars(select(Meeting).where(Meeting.course_id == cid(), Meeting.status != 'cancelled')
                                .order_by(Meeting.starts_at)) if m.team in names]
    items = [x for x in db.scalars(select(TeamTask).where(TeamTask.course_id == cid(), TeamTask.meeting_id.is_not(None),
                                                         TeamTask.status != 'done')) if x.team in names]
    open_by = Counter(x.team for x in items)
    labels, held_v, min_v, open_v, rows, drows = [], [], [], [], [], []
    for n in names:
        mine = [m for m in ms if m.team == n]
        held = [m for m in mine if m.status == 'held']
        mins = [m for m in mine if m.minutes_status == 'submitted']
        labels.append(n)
        held_v.append(len(held))
        min_v.append(len(mins))
        open_v.append(open_by[n])
        rows.append([n, len(mine), len(held), len(mins), open_by[n]])
        for m in held:
            if m.minutes_status != 'submitted':
                drows.append((None, [n, m.title, fmt_dt(m.starts_at) or NO, m.minutes_status if m.minutes_status != 'none' else 'no minutes']))
    held_all = sum(held_v)
    held_min = sum(1 for m in ms if m.status == 'held' and m.minutes_status == 'submitted')
    return {
        'kpis': [kpi('Meetings held', fmt(held_all), f'{len(ms)} scheduled or held'),
                 kpi('Minutes submitted for held meetings', fmt(pct(held_min, held_all), '%'), f'{held_min} of {held_all}' if held_all else 'none held'),
                 kpi('Held without submitted minutes', fmt(held_all - held_min)), kpi('Open action items', fmt(sum(open_v)))],
        'chart': ch.xy('bar', 'Meetings, minutes and open action items per team', labels, [
            {'name': 'Meetings held', 'values': held_v, 'cls': 'an-s1'}, {'name': 'Minutes submitted', 'values': min_v, 'cls': 'an-s3'},
            {'name': 'Open action items', 'values': open_v, 'cls': 'an-s4'}]),
        'table': table('Meetings per team', ['Team', 'Meetings (not cancelled)', 'Held', 'Minutes submitted', 'Open action items'], rows),
        'drill': drill('Held meetings without submitted minutes', ['Team', 'Meeting', 'Date', 'Minutes'], drows, 'Every held meeting has minutes.'),
        'definition': 'Meetings exclude cancelled ones. Held = marked held by the team. Minutes submitted = minutes status "submitted" '
                      '(drafts do not count). Open action items = team tasks created from a meeting that are not done.',
    }


RISK_KINDS = (('Low graded quiz (below 50%)', 'low graded quiz'), ('Two or more assignments missing', 'assignments missing'),
              ('No login for 7 days / never', 'login'))


def v_attendance(db, f, ch):
    """2.12.5 (Q-7): attendance per student over the recorded class sessions (late counts as attended)."""
    from . import attendance as AT
    S = class_students(db, f['team'])
    summ = AT.summary(db, cid(), [s.id for s in S])
    mp = AT.min_percent(db)
    pcts = [summ[s.id]['percent'] for s in S if s.id in summ and summ[s.id]['percent'] is not None]
    below = [s for s in S if mp is not None and s.id in summ and summ[s.id]['percent'] is not None and summ[s.id]['percent'] < mp]
    per = sorted([x for x in AT.sessions(db, cid()) if x.taken], key=lambda x: x.starts_at)[-14:]
    n_sessions = len(per)
    from .models import AttendanceMark
    ids = {s.id for s in S}
    cls = {}
    for x in per:
        ms = [m for m in db.scalars(select(AttendanceMark).where(AttendanceMark.session_id == x.id)) if m.student_id in ids]
        cls[x.id] = round(100 * sum(m.status != 'absent' for m in ms) / len(ms)) if ms else None
    rows = [[s.full_name, summ.get(s.id, {}).get('present', 0), summ.get(s.id, {}).get('late', 0), summ.get(s.id, {}).get('absent', 0),
             fmt(summ.get(s.id, {}).get('percent'), '%')] for s in S]
    return {
        'kpis': [kpi('Recorded classes', fmt(n_sessions)), kpi('Median attendance', fmt(median(pcts), '%')),
                 kpi(f'Below {mp}%' if mp is not None else 'Minimum', fmt(len(below)) if mp is not None else 'no rule set',
                     'the course minimum is shown, never enforced')],
        'chart': ch.xy('bar', 'Attended per recorded class (% of students)', [f'{x.starts_at:%d %b}' for x in per],
                       [{'name': 'Present or late %', 'values': [cls[x.id] for x in per]}], top=100, unit='%'),
        'table': table('Attendance per student', ['Student', 'Present', 'Late', 'Absent', 'Attendance'], rows),
        'drill': drill(f'Below {mp}%' if mp is not None else 'Below the minimum', ['Student', 'Attendance'],
                       [(s.id, [s.full_name, fmt(summ[s.id]['percent'], '%')]) for s in below], 'No one is below the minimum.'),
        'definition': 'Present and late out of the classes recorded for each student. A class counts once attendance was saved for it.',
    }


def v_support(db, f, ch):
    S = class_students(db, f['team'])
    risk = logic.at_risk(db, S)
    counts = [sum(1 for r in risk if any(key in x or (key == 'login' and 'logged in' in x) for x in r['reasons'])) for _, key in RISK_KINDS]
    return {
        'kpis': [kpi('Students who may need help', f'{len(risk)} of {len(S)}')] + [kpi(lab, fmt(n)) for (lab, _), n in zip(RISK_KINDS, counts)],
        'chart': ch.xy('bar', 'Students flagged by each rule', [lab for lab, _ in RISK_KINDS], [{'name': 'Students', 'values': counts}]),
        'table': table('Students flagged by each rule (a student may match several)', ['Rule', 'Students'],
                       [[lab, n] for (lab, _), n in zip(RISK_KINDS, counts)]),
        'drill': drill('Students who may need help', ['Student', 'Why'], [(r['user'].id, [r['name'], '; '.join(r['reasons'])]) for r in risk],
                       'No one is flagged.'),
        'risk': risk,
        'definition': 'Simple, explainable rules: ' + '; '.join(logic.AT_RISK_RULES) + '. Quiz scores use fully marked, counted attempts '
                      '(voided ones excluded). These are prompts for a conversation, not judgements.',
    }


FUNCS = {'overview': v_overview, 'progress': v_progress, 'quizzes': v_quizzes, 'assignments': v_assignments, 'grades': v_grades,
         'teams': v_teams, 'reflections': v_reflections, 'peer_feedback': v_peer, 'meetings': v_meetings, 'support': v_support, 'attendance': v_attendance}


def scope_of(params, view):
    sc = params.get('scope')
    if sc in dict(SCOPES):
        return sc
    for k in ('assessment', 'team', 'course'):
        if view in SCOPE_VIEWS[k] and (k != 'team' or view in ('teams', 'meetings')):
            return k
    return 'course'


def build_student(db, params):
    """Scope = Individual student: pick any active student of the course, then one category."""
    from . import learner
    S = sorted(class_students(db), key=lambda x: x.full_name.lower())
    uid = _int(params.get('student'))
    s = next((x for x in S if x.id == uid), None)
    cats = learner.categories(False)
    cat = params.get('cat') if params.get('cat') in dict(cats) else cats[0][0]
    period = params.get('period') if params.get('period') in dict(learner.PERIODS) else 'term'
    roster = [{'id': x.id, 'name': x.full_name, 'sid': x.student_id or x.username, 'team': x.team} for x in S]
    out = {'scope': 'student', 'scopes': SCOPES, 'roster': roster, 'student': s, 'cats': cats, 'cat': cat, 'periods': learner.PERIODS,
           'period': period, 'n_noteam': sum(1 for r in roster if not r['team'])}
    if s:
        out['head'] = learner.header(db, s, False)
        out['prof'] = learner.profile(db, s, cat, period, False)
        out['query'] = urlencode({'scope': 'student', 'student': s.id, 'cat': cat, 'period': period})
    return out


def build(db: Session, params):
    """Everything the page needs: the views offered, the filters, and the chosen view's numbers."""
    if params.get('scope') == 'student':
        return build_student(db, params)
    view, f, views, opt = parse(db, params)
    sc = scope_of(params, view)
    allowed = [x for x in views if x[0] in SCOPE_VIEWS[sc]]
    if allowed and view not in [k for k, _ in allowed]:
        view = allowed[0][0]
    views = allowed or views
    v = FUNCS[view](db, f, Charts())
    v.setdefault('extra', [])
    v.setdefault('drill', None)
    v.update(key=view, label=LABELS[view], uses=USES[view])
    n = len(class_students(db, f['team'] if 'team' in USES[view] else None))
    scope = [f'{n} active students (staff preview records left out)']
    if f['team'] and 'team' in USES[view]:
        scope.append(team_label(f['team']))
    v['scope'] = ' · '.join(scope)
    return {'scope': sc, 'scopes': SCOPES, 'view': v, 'views': views, 'f': f, 'opt': opt, 'query': query(view, f, scope=sc),
            'reset': query(view, {k: None for k in FILTER_KEYS}, scope=sc)}


def to_csv(data):
    """The view as CSV: exactly the figures, table rows and list shown on the page."""
    v, f = data['view'], data['f']
    out = io.StringIO()
    from .exports import SafeWriter
    w = SafeWriter(out)        # cells starting with = + - @ are neutralised (names are typed by students)
    w.writerow(['View', v['label']])
    for k in v['uses']:
        if f[k] is not None:
            w.writerow(['Filter: ' + k, f[k]])
    w.writerow(['Scope', v['scope']])
    w.writerow([])
    w.writerow(['Figure', 'Value', 'Note'])
    for k in v['kpis']:
        w.writerow([k['label'], k['value'], k['note']])
    for t in [v['table']] + [e['table'] for e in v['extra']]:
        w.writerow([])
        w.writerow([t['caption']])
        w.writerow(t['head'])
        w.writerows(t['rows'])
    if v['drill']:
        w.writerow([])
        w.writerow([v['drill']['title']])
        w.writerow(v['drill']['head'])
        w.writerows(r['cells'] for r in v['drill']['rows'])
    return out.getvalue()


def student_csv(data):
    """The individual view as CSV: who, the category, its figures and table (staff only, like the page)."""
    out = io.StringIO()
    from .exports import SafeWriter
    w = SafeWriter(out)
    if not data.get('student'):
        w.writerow(['Choose a student first'])
        return out.getvalue()
    h, p = data['head'], data['prof']
    w.writerow(['Student', h['name'], h['sid']])
    w.writerow(['Team', h['team'] or 'none'])
    w.writerow(['Category', dict(data['cats'])[data['cat']]])
    w.writerow([])
    for k, v in p['kpis']:
        w.writerow([k, v])
    w.writerow([])
    w.writerow([p['table']['caption']])
    w.writerow(p['table']['head'])
    w.writerows(p['table']['rows'])
    return out.getvalue()
