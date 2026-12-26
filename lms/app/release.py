"""2.19.0: conditional release, simple rules only.

An item (a quiz, an assignment, a week's page, a form) can carry one rule: it opens for a student when every condition holds
(AND only; no branching paths). Conditions:
  done   another item is completed: an assignment submitted, a quiz handed in, a material ticked, a form submitted
  score  at least N% on a quiz (best counted attempt) or an assignment (its mark, released or not)
  date   a date and time has passed
  team   the student is in a given team
Students see the item with "Opens after you …" instead of not seeing it; a team condition that is not met hides nothing either but
says it is for another team. Teachers see, per rule, who has it unlocked. Staff are never blocked.
"""
from datetime import datetime

from sqlalchemy import select

from . import logic
from .models import (Attempt, CourseResource, FormResponse, FormTemplate, ProgressMark, Quiz, ReleaseRule, Submission, Task, User, now)

KINDS = {'quiz': 'Quiz', 'task': 'Assignment', 'week': 'Week', 'form': 'Form'}
DONE_KINDS = {'task': 'Assignment', 'quiz': 'Quiz', 'resource': 'Material', 'form': 'Form'}


def rules(db, course_id):
    return {(r.item_kind, r.item_id): r for r in db.scalars(select(ReleaseRule).where(ReleaseRule.course_id == course_id, ReleaseRule.active.is_(True)))}


def title_of(db, kind, oid):
    from . import policy
    if kind == 'week':
        return policy.unit_label(int(oid))
    model = {'task': Task, 'quiz': Quiz, 'resource': CourseResource, 'form': FormTemplate}.get(kind)
    o = db.get(model, int(oid)) if model else None
    return (o.title if o is not None else f'{kind} {oid}')


def _done(db, user, kind, oid):
    if kind == 'task':
        return db.scalar(select(Submission.id).where(Submission.task_id == oid, Submission.user_id == user.id)) is not None
    if kind == 'quiz':
        return db.scalar(select(Attempt.id).where(Attempt.quiz_id == oid, Attempt.user_id == user.id, logic.graded_attempt_filter())) is not None
    if kind == 'resource':
        r = db.get(CourseResource, oid)
        from . import resources as RS
        return r is not None and db.scalar(select(ProgressMark.id).where(ProgressMark.user_id == user.id, ProgressMark.key == RS.mark_key(r))) is not None
    if kind == 'form':
        return db.scalar(select(FormResponse.id).where(FormResponse.template_id == oid, FormResponse.status == 'submitted',
                                                       (FormResponse.user_id == user.id) | (FormResponse.submitted_by == user.id))) is not None
    return False


def _score(db, user, kind, oid):
    """The student's percentage on a quiz (best counted attempt) or an assignment (its mark), or None."""
    if kind == 'quiz':
        ps = [a.percent for a in db.scalars(select(Attempt).where(Attempt.quiz_id == oid, Attempt.user_id == user.id, logic.graded_attempt_filter()))
              if not a.needs_grading]
        return max(ps) if ps else None
    if kind == 'task':
        t = db.get(Task, oid)
        sub = db.scalar(select(Submission).where(Submission.task_id == oid, Submission.user_id == user.id))
        g = logic.effective_grade(sub) if sub else None
        return round(100 * g / t.max_points) if g is not None and t and t.max_points else None
    return None


def unmet(db, user, rule, t=None):
    """The conditions not met yet, as plain sentences for the student (empty: open)."""
    t = t or now()
    out = []
    for c in rule.conditions or []:
        ty = c.get('type')
        if ty == 'done' and not _done(db, user, c['kind'], int(c['id'])):
            verb = {'task': 'submit', 'quiz': 'finish', 'resource': 'tick', 'form': 'submit'}[c['kind']]
            out.append(f'Opens after you {verb} "{title_of(db, c["kind"], c["id"])}".')
        elif ty == 'score':
            p = _score(db, user, c['kind'], int(c['id']))
            if p is None or p < float(c['min']):
                out.append(f'Opens after you score at least {float(c["min"]):g}% on "{title_of(db, c["kind"], c["id"])}"'
                           + (f' (now {p}%).' if p is not None else '.'))
        elif ty == 'date':
            at = datetime.fromisoformat(c['at'])
            if t < at:
                from .web import fmt_dt
                out.append(f'Opens on {fmt_dt(at)}.')
        elif ty == 'team' and (user.team or '') != c.get('team'):
            out.append(f'This is for {c.get("team")} only.')
    return out


def check(db, user, kind, oid, course_id=None):
    """[] when the item is open for this student (or there is no rule, or the user is staff), else the reasons."""
    if user is None or user.is_staff:
        return []
    from .ctx import course_id as cid
    r = db.scalar(select(ReleaseRule).where(ReleaseRule.course_id == (course_id or cid()), ReleaseRule.item_kind == kind,
                                            ReleaseRule.item_id == int(oid), ReleaseRule.active.is_(True)))
    return unmet(db, user, r) if r is not None else []


def describe(db, rule):
    """The rule in words, for the teacher."""
    parts = []
    for c in rule.conditions or []:
        ty = c.get('type')
        if ty == 'done':
            parts.append(f'{DONE_KINDS[c["kind"]].lower()} "{title_of(db, c["kind"], c["id"])}" completed')
        elif ty == 'score':
            parts.append(f'at least {float(c["min"]):g}% on "{title_of(db, c["kind"], c["id"])}"')
        elif ty == 'date':
            from .web import fmt_dt
            parts.append(f'after {fmt_dt(datetime.fromisoformat(c["at"]))}')
        elif ty == 'team':
            parts.append(f'in {c.get("team")}')
    return ' and '.join(parts) or 'no conditions'


def unlocked(db, rule, students):
    """(students who have it open, students who do not) for the teacher's view."""
    yes, no = [], []
    for s in students:
        (no if unmet(db, s, rule) else yes).append(s)
    return yes, no
