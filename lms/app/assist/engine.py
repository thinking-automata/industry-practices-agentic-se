"""Layer 1: the built-in academic engine. No language model; every number here comes from the LMS's own records.

Task shape (one per thing the user may need to do):
  {id, course, cid, kind, title, status, due (datetime|None), est (minutes, int), est_range ((lo, hi) minutes),
   priority (CRITICAL|HIGH|MEDIUM|LOW|OPTIONAL), why (one sentence), url, weight (text or '')}
"""
from datetime import timedelta

from sqlalchemy import func, select

from .. import ctx, logic, policy
from ..models import Attempt, Course, CourseMember, Quiz, Submission, Task, now

LEVELS = ['CRITICAL', 'HIGH', 'MEDIUM', 'LOW', 'OPTIONAL']
LABEL = {'CRITICAL': 'Do now', 'HIGH': 'Complete first', 'MEDIUM': 'Next', 'LOW': 'Coming up', 'OPTIONAL': 'When you can'}
ENGINE_VERSION = 'engine-1'

# transparent defaults (minutes, low-high), used only when the teacher set nothing more specific
DEFAULT_EFFORT = {'assignment': (90, 180), 'quiz': (20, 25), 'reflection': (15, 20), 'feedback': (10, 15), 'meeting': (15, 30),
                  'team': (5, 10), 'teamtask': (30, 60), 'invite': (5, 5)}


def _fmt(d):
    from ..web import fmt_dt
    return fmt_dt(d) if d else ''


def _human(minutes):
    if minutes < 60:
        return f'{minutes} minutes'
    h, m = divmod(int(minutes), 60)
    return f'{h} hour{"s" if h > 1 else ""}' + (f' {m} minutes' if m else '')


def human_range(lo, hi):
    if lo == hi:
        return _human(lo)
    if hi < 60:
        return f'{lo}–{hi} minutes'
    if lo >= 60 and lo % 60 == 0 and hi % 60 == 0:
        return f'{lo // 60}–{hi // 60} hours'
    return f'{_human(lo)} – {_human(hi)}'


def _weights():
    try:
        return {w['key']: w for w in (policy.get('weights') or []) if isinstance(w, dict)}
    except Exception:
        return {}


def _effort(kind, task=None, quiz=None, status=''):
    if kind == 'quiz' and quiz is not None:
        m = (quiz.content or {}).get('time_limit_minutes')
        if m:
            return int(m), (int(m), int(m))
    if task is not None and getattr(task, 'est_minutes', None):
        m = int(task.est_minutes)
        return m, (m, m)
    lo, hi = DEFAULT_EFFORT.get(kind, (15, 30))
    if kind == 'reflection' and 'draft' in status:
        lo, hi = 10, 15                                   # a saved draft is part done
    return (lo + hi) // 2, (lo, hi)


def prioritise(item, t=None):
    """Deterministic priority and its reason. item needs: due, est, kind, status, weight_pct (number or None), active."""
    t = t or now()
    due, est = item.get('due'), item.get('est') or 0
    if item.get('active'):
        return 'CRITICAL', 'You have started this attempt and its time is running.'
    if due is None:
        return 'OPTIONAL', 'It has no deadline.'
    left = due - t
    hrs = left.total_seconds() / 3600
    w = item.get('weight_pct')
    wtxt = f' It counts toward {item["weight"]}.' if item.get('weight') else ''
    if hrs < 0:
        if item.get('late_ok'):
            return 'CRITICAL', f'It was due {_fmt(due)} and late work is still accepted.{wtxt}'
        return 'LOW', f'It was due {_fmt(due)}.'
    if hrs * 60 <= est * 1.5 or hrs <= 3:
        return 'CRITICAL', f'It is due {_fmt(due)}, and it needs about {_human(est)}.{wtxt}'
    if hrs <= 24:
        return 'HIGH', f'It is due {_fmt(due)} (today or tomorrow) and needs about {_human(est)}.{wtxt}'
    if hrs <= 72:
        lvl = 'HIGH' if (w or 0) >= 15 or est >= 120 else 'MEDIUM'
        return lvl, f'It is due {_fmt(due)}; it needs about {_human(est)}.{wtxt}'
    if hrs <= 24 * 7:
        return ('MEDIUM' if (w or 0) >= 15 or est >= 120 else 'LOW'), f'It is due {_fmt(due)}.{wtxt}'
    return 'LOW', f'It is due {_fmt(due)}.{wtxt}'


def student_tasks(db, user, t=None):
    """Every open task of a student across their courses, prioritised. Done work, closed quizzes and other courses' private
    items never appear (the timeline only reads what the student may see)."""
    from .. import timeline as TL
    t = t or now()
    weights = {}
    out = []
    for i in TL.items(db, user):
        if i['done']:
            continue
        if i['kind'] == 'meeting' and i['when'] < t:
            continue
        with ctx.using(i['cid']):
            if i['cid'] not in weights:
                weights[i['cid']] = _weights()
            task = quiz = None
            weight, wpct, late_ok, aip = '', None, False, 'course'
            if i['kind'] == 'assignment':
                tid = int(i['url'].rsplit('/', 1)[1])
                task = db.get(Task, tid)
                if task is not None:
                    wd = weights[i['cid']].get(task.category or '')
                    if wd and wd.get('weight'):
                        weight, wpct = f'{wd.get("label")} ({wd["weight"]}% of the course)', wd['weight']
                    late_ok = not logic.submission_blocked(task, None, t)
                    aip = getattr(task, 'ai_policy', 'course') or 'course'
            elif i['kind'] == 'quiz':
                quiz = db.get(Quiz, int(i['url'].rsplit('/', 1)[1]))
                if quiz is None or logic.quiz_state(quiz) != 'open':
                    continue                                       # an unavailable quiz is never recommended
                if logic.attempts_used(db, quiz, user) >= logic.attempts_allowed(db, quiz, user) and not _active_attempt(db, quiz, user):
                    continue
            est, rng = _effort(i['kind'], task, quiz, i.get('note', ''))
            it = {'id': f'{i["kind"]}:{i["url"]}', 'course': i['course'], 'cid': i['cid'], 'kind': i['kind'], 'title': i['title'],
                  'status': i.get('note', ''), 'due': i['when'], 'est': est, 'est_range': rng, 'url': i['url'], 'weight': weight,
                  'weight_pct': wpct, 'late_ok': late_ok, 'active': bool(quiz is not None and _active_attempt(db, quiz, user)), 'ai_policy': aip}
            it['priority'], it['why'] = prioritise(it, t)
            if it['due'] < t and not late_ok and i['kind'] != 'assignment':
                continue                                           # a closed reflection/feedback window: nothing to do now
            out.append(it)
    out.sort(key=lambda x: (LEVELS.index(x['priority']), x['due'] or t + timedelta(days=999)))
    return out


def _active_attempt(db, quiz, user):
    a = db.scalar(select(Attempt).where(Attempt.quiz_id == quiz.id, Attempt.user_id == user.id, Attempt.status == 'in_progress').limit(1))
    return bool(a and not logic.time_up(a))


def workload(tasks, t=None):
    """Estimated minutes by day for open tasks with a deadline in the next 7 days (an estimate, shown as a range)."""
    from ..web import tz
    t = t or now()
    today = t.astimezone(tz()).date()
    days = {}
    for x in tasks:
        if x['due'] is None or x['due'] < t or x['due'] > t + timedelta(days=7):
            continue
        d = x['due'].astimezone(tz()).date()
        lo, hi = days.get(d, (0, 0))
        days[d] = (lo + x['est_range'][0], hi + x['est_range'][1])
    week = (sum(v[0] for v in days.values()), sum(v[1] for v in days.values()))
    peak = max(days.items(), key=lambda kv: kv[1][1])[0] if days else None
    heavy = [d for d, v in days.items() if sum(1 for x in tasks if x['due'] and x['due'].astimezone(tz()).date() == d
                                                 and x['kind'] == 'assignment') >= 2]
    return {'today': days.get(today, (0, 0)), 'tomorrow': days.get(today + timedelta(days=1), (0, 0)), 'week': week,
            'peak': peak, 'heavy_days': sorted(heavy), 'approaching': sum(1 for x in tasks if x['due'] and t <= x['due'] <= t + timedelta(days=3))}


# ---------------- summaries (structured facts + a deterministic text) ----------------

def student_summary(db, user, t=None):
    t = t or now()
    tasks = student_tasks(db, user, t)
    wl = workload(tasks, t)
    from ..models import Feedback, Notification
    unread_fb = db.scalar(select(func.count()).select_from(Feedback).where(Feedback.student_id == user.id, Feedback.read_at.is_(None))) or 0
    unread_n = db.scalar(select(func.count()).select_from(Notification).where(Notification.user_id == user.id, Notification.read_at.is_(None))) or 0
    pending = [x for x in tasks if x['priority'] != 'OPTIONAL']
    facts = {'role': 'STUDENT', 'pendingTasks': len(pending), 'overdueTasks': sum(1 for x in tasks if x['due'] and x['due'] < t),
             'estimatedWorkloadMinutes': {'today': list(wl['today']), 'week': list(wl['week'])},
             'unreadFeedback': unread_fb, 'unreadNotifications': unread_n,
             'tasks': [{'id': f'T{n + 1}', 'ref': x['id'], 'title': x['title'], 'course': x['course'], 'kind': x['kind'], 'status': x['status'],
                        'priority': x['priority'], 'due': _fmt(x['due']), 'estimate': human_range(*x['est_range']), 'why': x['why'], 'url': x['url']}
                       for n, x in enumerate(tasks[:8])]}
    lines = []
    if not tasks:
        lines.append('Nothing needs your attention right now.')
    else:
        lines.append(f'You have {len(pending)} activit{"y" if len(pending) == 1 else "ies"} needing attention'
                     + (f', {facts["overdueTasks"]} of them overdue' if facts['overdueTasks'] else '') + '.')
    plan = [f'{n + 1}. {x["title"]} ({x["course"]})' for n, x in enumerate(tasks[:4])]
    return {'facts': facts, 'tasks': tasks, 'workload': wl, 'headline': lines[0], 'plan': plan,
            'notes': ([f'You have {unread_fb} unread teacher note{"s" if unread_fb != 1 else ""}.'] if unread_fb else [])}


def _course_ids(db, user, roles):
    return [m.course_id for m in db.scalars(select(CourseMember).where(CourseMember.user_id == user.id, CourseMember.role.in_(roles),
                                                                       CourseMember.active.is_(True)))]


def staff_summary(db, user, course_id, t=None):
    """Faculty or teaching assistant: counts for ONE course (the current one), never names in the facts sent to a provider."""
    from .. import teams
    from ..models import FormResponse
    t = t or now()
    c = db.get(Course, course_id)
    ta = db.scalar(select(CourseMember).where(CourseMember.course_id == course_id, CourseMember.user_id == user.id, CourseMember.role == 'ta'))
    with ctx.using(course_id):
        is_ta = ta is not None and not user.is_staff
    group = ta.section if is_ta and ta else None
    with ctx.using(course_id):
        subs = list(db.scalars(select(Submission).join(Task, Task.id == Submission.task_id)
                               .where(Task.course_id == course_id, Submission.graded_at.is_(None))))
        if group:
            subs = [s for s in subs if s.user.section == group]
        to_mark = [s for s in subs if s.prov_grade is None]
        provisional = [s for s in subs if s.prov_grade is not None]
        att = list(db.scalars(select(Attempt).join(Quiz, Quiz.id == Attempt.quiz_id)
                              .where(Quiz.course_id == course_id, Attempt.status == 'submitted', Attempt.needs_grading.is_(True))))
        frs = list(db.scalars(select(FormResponse).where(FormResponse.course_id == course_id, FormResponse.status == 'submitted',
                                                         FormResponse.feedback.is_(None))))
        if group:                                          # QA05 D7: a teaching assistant's own tutorial group only
            from ..models import User as _U
            sec = {u.id: u.section for u in db.scalars(select(_U).where(_U.id.in_({a.user_id for a in att} | {r.user_id for r in frs if r.user_id})))}
            att = [a for a in att if sec.get(a.user_id) == group]
            frs = [r for r in frs if r.user_id and sec.get(r.user_id) == group]
        scripts, refl = len(att), len(frs)
        no_team = len(teams.classmates_without_team(db)) if policy.feature('teams') else 0
        state = teams.formation_state(teams.rules(db)) if policy.feature('teams') else 'off'
        soon = list(db.scalars(select(Quiz).where(Quiz.course_id == course_id, Quiz.kind == 'graded', Quiz.opens_at.is_not(None),
                                                  Quiz.opens_at > t, Quiz.opens_at <= t + timedelta(days=7)).order_by(Quiz.opens_at)))
    minutes = len(to_mark) * 12 + scripts * 5 + refl * 4 + (len(provisional) * 3 if not is_ta else 0)
    items = []
    if to_mark:
        items.append(('HIGH', f'{len(to_mark)} assignment submission{"s" if len(to_mark) != 1 else ""} awaiting marking'
                      + (f' in {group}' if group else '') + '.', '/teacher/grading'))
    if provisional and not is_ta:
        items.append(('HIGH', f'{len(provisional)} provisional mark{"s" if len(provisional) != 1 else ""} from teaching assistants to approve and release.', '/teacher/grading'))
    if provisional and is_ta:
        items.append(('MEDIUM', f'{len(provisional)} of your provisional marks are waiting for faculty approval.', '/teacher/grading'))
    if scripts:
        items.append(('HIGH', f'{scripts} quiz script{"s" if scripts != 1 else ""} with written answers to mark.', '/teacher/grading'))
    if refl:
        items.append(('MEDIUM', f'{refl} submitted reflection{"s" if refl != 1 else ""} or document{"s" if refl != 1 else ""} without feedback.', '/teacher/forms'))
    if no_team and state in ('open', 'closed') and not is_ta:
        items.append(('MEDIUM' if state == 'open' else 'HIGH', f'{no_team} student{"s" if no_team != 1 else ""} not in a team'
                      + (' and the team deadline has passed.' if state == 'closed' else '.'), '/teacher/teams'))
    for q in soon:
        items.append(('LOW', f'{q.title} opens {_fmt(q.opens_at)}.', f'/teacher/quiz/{q.id}'))
    facts = {'role': 'TEACHING_ASSISTANT' if is_ta else 'FACULTY', 'course': c.code if c else '', 'group': group or '',
             'submissionsToMark': len(to_mark), 'provisionalToApprove': 0 if is_ta else len(provisional),
             'myProvisionalWaiting': len(provisional) if is_ta else 0, 'quizScriptsToMark': scripts, 'reflectionsWithoutFeedback': refl,
             'studentsWithoutTeam': 0 if is_ta else no_team, 'teamFormation': state, 'quizzesOpeningThisWeek': len(soon),
             'estimatedReviewMinutesForAllItems': minutes,
             'items': [{'id': f'I{n + 1}', 'priority': p, 'text': txt, 'url': u} for n, (p, txt, u) in enumerate(items)]}
    head = (f'You have {len(items)} teaching responsibilit{"y" if len(items) == 1 else "ies"} needing attention.' if items
            else 'Nothing needs your attention in this course right now.')
    return {'facts': facts, 'items': items, 'headline': head, 'minutes': minutes, 'is_ta': is_ta, 'group': group}


def admin_summary(db, t=None):
    from ..models import EmailLog, Term
    t = t or now()
    real = select(Course).where(Course.demo_env_id.is_(None), Course.status == 'active')
    courses = list(db.scalars(real))
    no_fac = [c for c in courses if not db.scalar(select(CourseMember.id).where(CourseMember.course_id == c.id, CourseMember.role == 'faculty',
                                                                                 CourseMember.active.is_(True)).limit(1))]
    terms = [x for x in db.scalars(select(Term).where(Term.demo_env_id.is_(None), Term.archived.is_(False))) if not x.start or not x.end]
    failed = db.scalar(select(func.count()).select_from(EmailLog).where(EmailLog.status == 'failed', EmailLog.at >= t - timedelta(days=7))) or 0
    items = []
    if no_fac:
        items.append(('HIGH', f'{len(no_fac)} active course offering{"s" if len(no_fac) != 1 else ""} with no faculty member: '
                      + ', '.join(c.code for c in no_fac[:5]) + '.', '/admin/courses'))
    if terms:
        items.append(('MEDIUM', f'{len(terms)} term{"s" if len(terms) != 1 else ""} without a start or end date: '
                      + ', '.join(x.name for x in terms[:5]) + '. Deadlines that depend on the week (team formation, reflections) cannot be shown until it is set.',
                      '/admin/terms'))
    if failed:
        items.append(('MEDIUM', f'{failed} email{"s" if failed != 1 else ""} failed to send in the last 7 days.', '/admin/email'))
    try:                                                     # 2.11.2: unresolved negative feedback on answers or pages
        from ..routes.feedbackops import open_negatives
        neg = open_negatives(db)
    except Exception:
        neg = 0
    if neg >= 3:
        items.append(('MEDIUM', f'{neg} unresolved "not helpful" feedback items (assistant answers or pages).', '/admin/feedback'))
    facts = {'role': 'ADMINISTRATOR', 'activeCourses': len(courses), 'coursesWithoutFaculty': len(no_fac), 'termsIncomplete': len(terms),
             'emailFailures7d': failed, 'items': [{'id': f'I{n + 1}', 'priority': p, 'text': x, 'url': u} for n, (p, x, u) in enumerate(items)]}
    head = (f'{len(items)} administrative item{"s" if len(items) != 1 else ""} need{"s" if len(items) == 1 else ""} attention.' if items
            else 'No administrative exceptions right now.')
    return {'facts': facts, 'items': items, 'headline': head}


def data_version(facts):
    """A digest of the facts: an AI text is reused only while the facts it phrased are unchanged."""
    import hashlib
    import json
    return hashlib.sha256(json.dumps(facts, sort_keys=True, default=str).encode()).hexdigest()[:24]
