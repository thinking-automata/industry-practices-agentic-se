"""2.7.0: set a real course up completely from its own sources (course 1: cse_agenticse.py).

apply() is idempotent and additive: it fills only what is empty or missing, finds its own records again by their source marker,
and never overwrites a teacher's later edits. It never touches submissions, attempts, responses, memberships, quizzes' lock state
or records it did not make. resolve_dates() turns the stored week rules (gate deadlines, peer-evaluation windows) into calendar
dates once the term has a start date; Admin › Terms calls it on save.
"""
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm.attributes import flag_modified

from .. import ctx
from ..models import Announcement, Course, FormTemplate, PeerForm, Task, User

MARK = 'setup-2.7'          # source marker on records this module creates


def _spec(course):
    from . import cse_agenticse
    if course.code == cse_agenticse.CODE:
        return cse_agenticse
    raise ValueError(f'no setup specification for course {course.code}')


def _settings(course):
    s = dict(course.settings or {})
    course.settings = s
    return s


def apply(db, course_id, actor=None, log=print):
    """Returns a list of what was done. Commits nothing: the caller commits (or rolls back for a dry run)."""
    course = db.get(Course, course_id)
    if course is None:
        raise ValueError('no such course')
    S = _spec(course)
    done = []
    lead = db.scalar(select(User).where(User.username == 'shamim'))
    author = lead or actor
    with ctx.using(course.id):
        s = _settings(course)
        # 1. course information: only empty fields are filled
        ins = dict(s.get('insights') or {})
        for k, v in S.INSIGHTS.items():
            if not (ins.get(k) or '').strip():
                ins[k] = v
                done.append(f'course information: {k}')
        s['insights'] = ins
        # 2. the 14 week plans (shown next to the repository's week pages)
        wc = dict(s.get('week_content') or {})
        for k, v in S.week_content().items():
            if k not in wc:
                wc[k] = v
                done.append(f'week plan {k}')
        s['week_content'] = wc
        # 2b. 2.10: the structure: week titles and the two streams (only when empty), 14 weeks
        st = dict(s.get('structure') or {})
        if not (st.get('titles') or {}):
            st['unit'] = st.get('unit') or 'Week'
            st['titles'] = {str(w): v[0] for w, v in S.WEEKS.items()}
            done.append('structure: week titles')
        if not st.get('streams'):
            st['streams'] = list(S.STREAMS)
            done.append('structure: streams')
        s['structure'] = st
        if not (s.get('calendar') or {}).get('weeks'):
            s['calendar'] = {**(s.get('calendar') or {}), 'weeks': len(S.WEEKS)}
            done.append('calendar: 14 weeks')
        # 3. assessments: gates and the other marked parts, one per weighting key
        have = {t.category: t for t in db.scalars(select(Task).where(Task.course_id == course.id))}
        rules = dict(s.get('due_rules') or {})
        for key, title, week, weight, evidence, cos in S.GATES:
            if key not in have:
                t = Task(course_id=course.id, category=key, title=title, description=S.gate_description(key, title, week, weight, evidence, cos),
                         week=week, rubric=S.rubric_table(), max_points=100, allow_files=True, late_policy='allow',
                         ai_policy=S.TASK_AI.get(key, 'course'), created_by=author.id if author else None)
                db.add(t)
                db.flush()
                have[key] = t
                done.append(f'assignment: {title}')
            rules.setdefault(f'task:{have[key].id}', {'week': week, 'weekday': 4, 'time': '23:59'})
        for key, title, week, weight, text, cos in S.OTHER:
            if key not in have:
                t = Task(course_id=course.id, category=key, title=title,
                         description=f'{text}\n\n**Weight:** {weight}% of the course mark. **Course outcomes:** {cos}\n\n'
                                     'Marked by the teacher; there is nothing to upload here.',
                         week=week, max_points=100, allow_files=False, late_policy='allow', ai_policy='course',
                         created_by=author.id if author else None)
                db.add(t)
                db.flush()
                have[key] = t
                done.append(f'marked part: {title}')
        # 4. recurring and one-off activities (the weekly reflection, charter and ranking already exist)
        forms = {f.source: f for f in db.scalars(select(FormTemplate).where(FormTemplate.course_id == course.id))}
        if S.AI_LOG_FORM['source'] not in forms:
            f = S.AI_LOG_FORM
            db.add(FormTemplate(course_id=course.id, kind='reflection', title=f['title'], intro=f['intro'], owner='team', questions=f['questions'],
                                weeks=list(range(1, 15)), visibility='team', graded=False, active=True, source=f['source'],
                                created_by=author.id if author else None))
            done.append('weekly activity: AI usage log (team, Weeks 1–14)')
        if S.VISIT_FORM['source'] not in forms:
            f = S.VISIT_FORM
            db.add(FormTemplate(course_id=course.id, kind='document', title=f['title'], intro=f['intro'], owner='individual', questions=f['questions'],
                                weeks=None, visibility='staff', graded=False, active=True, source=f['source'], created_by=author.id if author else None))
            done.append('activity: industry visit reflection (individual)')
        # 5. peer evaluations at Gates 2, 3 and 4: the decided questions, closed until the term dates give them a window
        base = db.scalar(select(PeerForm).where(PeerForm.course_id == course.id, PeerForm.title == 'Peer feedback'))
        titles = {p.title for p in db.scalars(select(PeerForm).where(PeerForm.course_id == course.id))}
        for key, week in S.PEER_GATES:
            title = f'Peer evaluation: Gate {key[-1]}'
            if title in titles:
                continue
            p = PeerForm(course_id=course.id, kind='peer', title=title,
                         intro='Rate each teammate (1–5) and give one comment. Anonymous to them; it informs the teacher\'s review of the peer factor.',
                         dimensions=base.dimensions if base else None, scale=base.scale if base else 5, prompts=base.prompts if base else None,
                         anonymous=True, recipient_view=base.recipient_view if base else 'summary', week=week, released=False, active=False,
                         created_by=author.id if author else None)
            db.add(p)
            db.flush()
            rules[f'peer:{p.id}'] = {'week': week, 'weekday': 4, 'time': '23:59', 'days': 7}
            done.append(f'peer evaluation: {title} (opens with the term dates)')
        s['due_rules'] = rules
        # 6. welcome announcement: hidden (a draft), never e-mailed
        if not db.scalar(select(Announcement).where(Announcement.course_id == course.id, Announcement.title == S.WELCOME['title'])):
            db.add(Announcement(course_id=course.id, title=S.WELCOME['title'], body=S.WELCOME['body'], target='all', send_email=False,
                                active=False, created_by=author.id if author else None))
            done.append('announcement: welcome (draft, not shown, no e-mail)')
        # 7. the teachers' "Start here" list
        if not s.get('start_here'):
            s['start_here'] = [{'id': i, 'text': t, 'link': l} for i, t, l in S.START_HERE]
            done.append('Start here list for the teachers')
        s['setup'] = {'version': MARK, 'gaps': S.GAPS}
        flag_modified(course, 'settings')
        done += [f'dates: {x}' for x in resolve_dates(db, course)]
    for d in done:
        log(d)
    return done


def resolve_dates(db, course):
    """Stored week rules -> calendar dates, once the term has a start date. Fills only empty dates; never moves a date a teacher set."""
    from ..teams import week_day_time
    out = []
    rules = (course.settings or {}).get('due_rules') or {}
    if not rules or not (course.term and course.term.start):
        return out
    with ctx.using(course.id):
        for ref, r in rules.items():
            kind, _, oid = ref.partition(':')
            when = week_day_time(r)
            if when is None or not oid.isdigit():
                continue
            if kind == 'task':
                t = db.get(Task, int(oid))
                if t and t.course_id == course.id and t.due_at is None:
                    t.due_at = when
                    out.append(f'{t.title} due {when:%Y-%m-%d %H:%M}')
            elif kind == 'peer':
                p = db.get(PeerForm, int(oid))
                if p and p.course_id == course.id and p.opens_at is None and p.closes_at is None:
                    p.opens_at, p.closes_at = when, when + timedelta(days=int(r.get('days') or 7))
                    p.active = True
                    out.append(f'{p.title} open {p.opens_at:%Y-%m-%d} to {p.closes_at:%Y-%m-%d}')
    return out
