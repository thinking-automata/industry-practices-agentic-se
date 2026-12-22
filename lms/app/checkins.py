"""2.12.8 (Q-10): the optional weekly check-in: "How is the course going for you this week?" (5 faces and a comment).

It is asked inside the student's own weekly reflection and is always skippable. Teachers see the class total for a week
only when at least 3 students answered (following Reflect's threshold), unless the course turns on named check-ins; then
they see who answered what, and a student who answered "very bad" two weeks running appears under Needs you now."""
from sqlalchemy import select

from . import settings
from .models import CheckIn, User, now

FACES = [(5, '😄', 'Very good'), (4, '🙂', 'Good'), (3, '😐', 'Okay'), (2, '🙁', 'Bad'), (1, '😣', 'Very bad')]
LABEL = {m: label for m, _, label in FACES}
FACE = {m: f for m, f, _ in FACES}
THRESHOLD = 3


def cfg(db):
    c = settings.get(db, 'checkin') or {}
    return {'enabled': c.get('enabled', True) is not False, 'named': bool(c.get('named'))}


def applies(t, week):
    """Only the student's own weekly reflection carries the check-in."""
    return t.kind == 'reflection' and t.owner == 'individual' and bool(week)


def mine(db, user, course_id, week):
    return db.scalar(select(CheckIn).where(CheckIn.course_id == course_id, CheckIn.user_id == user.id, CheckIn.week == week))


def save(db, user, course_id, week, mood, comment):
    """mood '' or 'none' = no answer (an earlier answer is removed). Returns the check-in or None."""
    c = mine(db, user, course_id, week)
    if mood in ('', None, 'none'):
        if c is not None and mood == 'none':
            db.delete(c)
        return None
    try:
        m = int(mood)
    except ValueError:
        return c
    if m not in LABEL:
        return c
    if c is None:
        c = CheckIn(course_id=course_id, user_id=user.id, week=week, mood=m)
        db.add(c)
    c.mood, c.comment, c.updated_at = m, (comment or '').strip()[:500] or None, now()
    return c


def week_summary(db, course_id, week, named):
    rows = list(db.scalars(select(CheckIn).where(CheckIn.course_id == course_id, CheckIn.week == week).order_by(CheckIn.id)))
    n = len(rows)
    shown = named or n >= THRESHOLD
    out = {'n': n, 'shown': shown, 'named': named, 'threshold': THRESHOLD}
    if shown:
        out['counts'] = [(m, f, label, sum(1 for r in rows if r.mood == m)) for m, f, label in FACES]
        out['mean'] = round(sum(r.mood for r in rows) / n, 1) if n else None
        out['comments'] = [r.comment for r in rows if r.comment] if not named else []
        out['people'] = [(r.user, r.mood, r.comment) for r in rows] if named else []
        if not named:
            import random
            random.Random(f'{course_id}:{week}').shuffle(out['comments'])
    return out


def struggling(db, course_id):
    """Named check-ins only: students whose two latest consecutive weeks are both 'very bad' (1)."""
    if not cfg(db)['named']:
        return []
    by = {}
    for c in db.scalars(select(CheckIn).where(CheckIn.course_id == course_id).order_by(CheckIn.week)):
        by.setdefault(c.user_id, {})[c.week] = c.mood
    out = []
    for uid, weeks in by.items():
        last = max(weeks)
        if weeks[last] == 1 and weeks.get(last - 1) == 1:
            out.append((db.get(User, uid), last))
    return out
