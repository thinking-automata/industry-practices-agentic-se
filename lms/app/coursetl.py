"""2.15.0: the interactive course timeline (students on To do, teachers on Teacher › Timeline).

One horizontal bar split into the course's weeks (the phases), striped bands for holidays and the exam period, milestone dots
for every dated item, week ticks, span brackets, a draggable needle that starts at today, and a card for the week under the
needle. The data comes from the same sources and course-time rules as the To do list (timeline.TL items), so the two never
disagree. Everything is built server-side, translated with _(), and handed to static/coursetl.js as one JSON block.

No per-week query loop: one query set per page (items, materials, and for teachers grouped counts).
"""
from datetime import date, datetime, time, timedelta

from sqlalchemy import func, select

from . import checkins as CK, i18n, logic, policy
from .i18n import gettext as _t
from .models import Attempt, CheckIn, CourseMember, Quiz, Submission, Task, User, now
from .web import tz

N_COLOURS = 9          # --ph1 … --ph9 in style.css, light and dark


def _short(d):
    """'06 Jan' (Bangla month names in Bangla, Latin digits)."""
    return i18n.localise_date(d.strftime('%d %b ')).strip()


def _short_time(dt):
    return i18n.localise_date(dt.astimezone(tz()).strftime('%d %b %H:%M')) if dt else ''


def _frame(today=None):
    """(start date, number of weeks, teaching end date, end date, today as a day offset) or None without a term start date."""
    sem = policy.get('semester') or {}
    if not sem.get('start'):
        return None
    start = date.fromisoformat(sem['start'])
    n = policy.n_units()
    teach_end = start + timedelta(days=7 * n)
    end = teach_end
    if sem.get('end'):
        end = max(end, date.fromisoformat(sem['end']) + timedelta(days=1))
    t = (today or now()).astimezone(tz())
    pos = (t.date() - start).days + (t.hour * 60 + t.minute) / 1440
    return start, n, teach_end, end, pos


def _at(dt, start):
    loc = dt.astimezone(tz())
    return (loc.date() - start).days + (loc.hour * 60 + loc.minute) / 1440


def _skeleton(start, n, teach_end, end, pos):
    total = (end - start).days
    unit = _t((policy.get('structure') or {}).get('unit') or 'Week')
    phases = []
    for w in range(1, n + 1):
        a = start + timedelta(days=7 * (w - 1))
        phases.append({'from': 7 * (w - 1), 'to': 7 * w, 'week': w, 'colour': f'--ph{(w - 1) % N_COLOURS + 1}',
                       'title': policy.unit_label(w), 'chip': f'{unit} {w}',
                       'when': f'{_short(a)} – {i18n.localise_date((a + timedelta(days=6)).strftime("%d %b %Y"))}',
                       'flag': f'{unit} {w}', 'points': [], 'tags': []})
    bands, spans = [], [{'from': 0, 'to': 7 * n, 'label': _t('Teaching weeks'), 'kind': 'teach'}]
    if end > teach_end:
        a, b = 7 * n, total
        phases.append({'from': a, 'to': b, 'week': 0, 'colour': '--ph-exam', 'title': _t('Exams / final project'), 'chip': _t('Exams / final project'),
                       'when': f'{_short(teach_end)} – {i18n.localise_date((end - timedelta(days=1)).strftime("%d %b %Y"))}',
                       'flag': _t('Exams / final project'), 'points': [], 'tags': []})
        bands.append({'from': a, 'to': b, 'label': _t('Exams')})
        spans.append({'from': a, 'to': b, 'label': _t('Exams / final project'), 'kind': 'exam'})
    hol = sorted(((date.fromisoformat(h['date']), h.get('name') or _t('Holiday')) for h in ((policy.get('calendar') or {}).get('holidays') or [])
                  if isinstance(h, dict) and h.get('date')), key=lambda x: x[0])
    for d, name in hol:
        a = (d - start).days
        if 0 <= a < total:
            if bands and bands[-1].get('holiday') and bands[-1]['to'] == a and bands[-1]['label'] == name:
                bands[-1]['to'] = a + 1
            else:
                bands.append({'from': a, 'to': a + 1, 'label': name, 'holiday': True})
    step = max(1, -(-n // 16))
    ticks = [{'at': 7 * (w - 1), 'top': _short(start + timedelta(days=7 * (w - 1))), 'bottom': f'{unit} {w}'} for w in range(1, n + 1, step)]
    months = [i18n.localise_date(date(2000, m, 1).strftime('%d %b ')).split()[1] for m in range(1, 13)]   # 'Jan' or 'জানু'
    return {'start': start.isoformat(), 'total': total, 'months': months, 'today': max(0, min(total - 0.01, pos)), 'phases': phases, 'bands': bands,
            'spans': spans, 'ticks': ticks, 'milestones': []}


def _texts(role):
    return {
        'slider': _t('Timeline position'), 'today': _t('Today'),
        'legend_weeks': _t('Teaching weeks'), 'legend_exam': _t('Exams / final project'), 'legend_holiday': _t('Holidays and exams'),
        'legend_ms': _t('Deadline or event'),
        'hint_drag': _t('Drag the marker'), 'hint_keys': _t('half a week'), 'hint_ends': _t('start and end'),
        'hint_dots': _t('Select a dot to jump to that date'),
        'empty': _t('Nothing dated in this week.') if role == 'student' else _t('No deadline or quiz window in this week.'),
    }


STATE_TEXT = {'done': 'done', 'due': 'due', 'overdue': 'overdue', 'missed': 'missed', 'revise': 'revise'}


def _place(data, start, when):
    """The phase index for a datetime (None outside the bar)."""
    a = _at(when, start)
    for i, p in enumerate(data['phases']):
        if p['from'] <= a < p['to']:
            return i, a
    return None, a


def student(db, user, course, today=None):
    """The timeline for one student in one course (call inside ctx.using(course.id)). None without term dates."""
    from . import resources as RS, timeline as TL
    f = _frame(today)
    if not f:
        return None
    start, n, teach_end, end, pos = f
    data = _skeleton(*f)
    t = today or now()
    rows = TL._course_items(db, user, course)                                       # THE To do items: same data, same rules
    returned = {s.task_id for s in db.scalars(select(Submission).join(Task, Task.id == Submission.task_id).where(
        Submission.user_id == user.id, Task.course_id == course.id, Submission.revision_state == 'returned'))}
    for i in rows:
        st = TL.state(i, t)
        state = 'due' if st == 'upcoming' else st
        if i['kind'] == 'assignment' and i['url'].rsplit('/', 1)[-1].isdigit() and int(i['url'].rsplit('/', 1)[-1]) in returned:
            state = 'revise'
        k, a = _place(data, start, i['when'])
        if 0 <= a <= data['total']:
            data['milestones'].append({'at': round(a, 3), 'name': i['title'], 'date': _short_time(i['when']), 'url': i['url'], 'state': state})
        if k is not None:
            data['phases'][k]['points'].append({'text': i['title'], 'url': i['url'], 'state': state, 'label': _t(STATE_TEXT[state]),
                                                'when': _short_time(i['when'])})
    if policy.feature('materials'):
        done = RS.done_keys(db, user, course.id)
        for r in RS.for_course(db, course.id):
            if 1 <= r.week <= n and policy.week_open(r.week):
                p = data['phases'][r.week - 1]
                p['tags'].append(r.title)
                if r.required:
                    st = 'done' if RS.mark_key(r) in done else 'due'
                    p['points'].append({'text': r.title, 'url': f'/student/week/{r.week}', 'state': st, 'label': _t(st), 'when': _t('required')})
    for q in db.scalars(select(Quiz).where(Quiz.course_id == course.id, Quiz.present.is_(True))):
        if 1 <= q.week <= n and policy.week_open(q.week) and logic.quiz_for(q, user.id, db):     # 2.17.0: make-ups only for theirs
            data['phases'][q.week - 1]['tags'].append(q.title)
    for p in data['phases']:
        if p['week'] and policy.week_open(p['week']):
            p['link'] = {'url': f'/student/week/{p["week"]}', 'text': _t('Open this week')}
        p['tags'] = list(dict.fromkeys(p['tags']))
    data['milestones'].sort(key=lambda m: m['at'])
    data['text'] = _texts('student')
    data['role'] = 'student'
    return data


def teacher(db, course, today=None):
    """The timeline for a course's teachers: class totals only (check-ins keep the 3-answer rule). Inside ctx.using(course.id)."""
    from . import discussions, forms as F, peer, resources as RS, teams
    f = _frame(today)
    if not f:
        return None
    start, n, teach_end, end, pos = f
    data = _skeleton(*f)
    t = today or now()
    team_of = dict(db.execute(select(CourseMember.user_id, CourseMember.team).join(User, User.id == CourseMember.user_id).where(
        CourseMember.course_id == course.id, CourseMember.role == 'student', CourseMember.active.is_(True), User.active.is_(True),
        User.is_preview.is_(False))).all())                                             # one query; preview records left out
    n_class = len(team_of)
    tasks = list(db.scalars(select(Task).where(Task.course_id == course.id, Task.active.is_(True), Task.due_at.is_not(None)).order_by(Task.due_at)))
    sub = {}
    for tid, total, late, mark, prov in db.execute(
            select(Submission.task_id, func.count(), func.count().filter(Submission.is_late.is_(True)),
                   func.count().filter(Submission.graded_at.is_(None), Submission.submitted_at.is_not(None), Submission.prov_grade.is_(None)),
                   func.count().filter(Submission.graded_at.is_(None), Submission.prov_grade.is_not(None)))
            .join(Task, Task.id == Submission.task_id).where(Task.course_id == course.id, Submission.submitted_at.is_not(None))
            .group_by(Submission.task_id)):
        sub[tid] = (total, late, mark, prov)

    def expected(task):
        if task.target == 'team':
            return sum(1 for v in team_of.values() if v == task.target_team)
        if task.target == 'student':
            return 1
        return n_class
    for x in tasks:
        k, a = _place(data, start, x.due_at)
        total, late, mark, prov = sub.get(x.id, (0, 0, 0, 0))
        exp = expected(x)
        data['milestones'].append({'at': round(a, 3), 'name': x.title, 'date': _short_time(x.due_at), 'url': f'/teacher/task/{x.id}',
                                   'state': 'due' if x.due_at >= t else 'done'})
        if k is not None:
            bits = [_t('{a} of {b} submitted').format(a=total, b=exp)]
            if late:
                bits.append(_t('{n} late').format(n=late))
            if mark:
                bits.append(_t('{n} to mark').format(n=mark))
            if prov:
                bits.append(_t('{n} provisional marks to release').format(n=prov))
            data['phases'][k]['points'].append({'text': x.title, 'url': f'/teacher/task/{x.id}', 'state': 'stat', 'label': ' · '.join(bits),
                                                'when': _short_time(x.due_at)})
    quizzes = list(db.scalars(select(Quiz).where(Quiz.course_id == course.id, Quiz.present.is_(True))))
    tried = dict(db.execute(select(Attempt.quiz_id, func.count(func.distinct(Attempt.user_id))).join(Quiz, Quiz.id == Attempt.quiz_id)
                            .where(Quiz.course_id == course.id, Attempt.status == 'submitted').group_by(Attempt.quiz_id)).all())
    for q in quizzes:
        if 1 <= q.week <= n:
            data['phases'][q.week - 1]['tags'].append(q.title)
        if q.kind == 'graded' and q.closes_at:
            k, a = _place(data, start, q.closes_at)
            data['milestones'].append({'at': round(a, 3), 'name': q.title, 'date': _short_time(q.closes_at), 'url': '/teacher/quizzes',
                                       'state': 'due' if q.closes_at >= t else 'done'})
            if k is not None:
                data['phases'][k]['points'].append({'text': q.title, 'url': '/teacher/quizzes', 'state': 'stat',
                                                    'label': _t('{a} of {b} attempted').format(a=tried.get(q.id, 0), b=n_class),
                                                    'when': _short_time(q.closes_at)})
    # 2.15.1: every milestone of the week is also a point in the card, with its class total (no student is named)
    from collections import Counter
    from .models import FormResponse, Meeting, PeerForm, PeerResponse
    size = Counter(v for v in team_of.values() if v)

    def milestone(when, name, url, label):
        k, a = _place(data, start, when)
        data['milestones'].append({'at': round(a, 3), 'name': name, 'date': _short_time(when), 'url': url, 'state': 'due' if when >= t else 'done'})
        if k is not None:
            data['phases'][k]['points'].append({'text': name, 'url': url, 'state': 'stat', 'label': label, 'when': _short_time(when)})
    if policy.feature('teams'):
        d = teams.deadline(teams.rules(db))
        if d:
            no_team = sum(1 for v in team_of.values() if not v)
            milestone(d, _t('Team formation closes'), '/teacher/teams',
                      _t('{a} teams formed · {b} students without a team').format(a=len(size), b=no_team))
    if policy.feature('peer_feedback'):
        done_pf = dict(db.execute(select(PeerResponse.form_id, func.count()).join(PeerForm, PeerForm.id == PeerResponse.form_id).where(
            PeerForm.course_id == course.id, PeerResponse.status == 'submitted').group_by(PeerResponse.form_id)).all())
        for pf in db.scalars(select(PeerForm).where(PeerForm.course_id == course.id, PeerForm.closes_at.is_not(None))):
            exp = {'peer': sum(n * (n - 1) for n in size.values()), 'team': sum(size.values())}.get(pf.kind, n_class)
            milestone(pf.closes_at, pf.title, '/teacher/forms', _t('{a} of {b} completed').format(a=done_pf.get(pf.id, 0), b=exp))
    if policy.feature('reflections') or policy.feature('templates'):
        done_fr = {(a, b): c for a, b, c in db.execute(select(FormResponse.template_id, FormResponse.week, func.count()).where(
            FormResponse.course_id == course.id, FormResponse.status == 'submitted').group_by(FormResponse.template_id, FormResponse.week))}
        for tpl in F.templates_for(db):
            exp = len(size) if tpl.owner == 'team' else n_class
            for w in (tpl.weeks or [0]):
                d = F.due_of(tpl, w) if w else tpl.due_at
                if d:
                    milestone(d, tpl.title + (f' · {_t("week {n}").format(n=w)}' if w else ''), '/teacher/forms',
                              _t('{a} of {b} submitted').format(a=done_fr.get((tpl.id, w), 0), b=exp))
    if policy.feature('meetings'):
        lo = datetime.combine(start, time(0), tzinfo=tz()); hi = datetime.combine(end, time(0), tzinfo=tz())
        slots = {}
        for m in db.scalars(select(Meeting).where(Meeting.course_id == course.id, Meeting.status.in_(('scheduled', 'held')),
                                                  Meeting.starts_at >= lo, Meeting.starts_at < hi).order_by(Meeting.starts_at, Meeting.team)):
            slots.setdefault(m.starts_at, []).append(m)
        for when, ms in slots.items():                     # meetings at the same time are one line and one dot ("15 team meetings")
            names = sorted(i18n.team_label(m.team or '–', _t('Team')) for m in ms)
            if len(ms) == 1:
                milestone(when, ms[0].title, '/teacher/teams', names[0])
            else:
                milestone(when, _t('{n} team meetings').format(n=len(ms)), '/teacher/teams', ', '.join(names[:6]) + (' …' if len(names) > 6 else ''))
    ck = dict(db.execute(select(CheckIn.week, func.count()).where(CheckIn.course_id == course.id).group_by(CheckIn.week)).all())
    questions = discussions.unanswered_count(db) if policy.feature('discussions') else 0
    if policy.feature('materials'):
        for r in RS.for_course(db, course.id):
            if 1 <= r.week <= n:
                data['phases'][r.week - 1]['tags'].append(r.title)
    for p in data['phases']:
        w = p['week']
        if w:
            c = ck.get(w, 0)
            if c:
                p['points'].append({'text': _t('Weekly check-in'), 'url': '/teacher/forms', 'state': 'stat',
                                    'label': _t('{n} answers').format(n=c) if c >= CK.THRESHOLD else _t('fewer than {n} answers: shown from {n}').format(n=CK.THRESHOLD),
                                    'when': ''})
        p['tags'] = list(dict.fromkeys(p['tags']))
        p['link'] = {'url': '/teacher/grading', 'text': _t('Open Grading')}
    data['questions'] = {'n': questions, 'text': _t('{n} open questions').format(n=questions), 'url': '/discussions'} if questions else None
    data['milestones'] = [m for m in data['milestones'] if 0 <= m['at'] <= data['total']]
    data['milestones'].sort(key=lambda m: m['at'])
    data['text'] = _texts('teacher')
    data['role'] = 'teacher'
    return data
