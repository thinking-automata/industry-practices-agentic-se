"""Peer, team, course and self feedback (2.2). Ratings never become marks by themselves.

Anonymity model (shown to students before they write): 'anonymous' means anonymous TO THE RECIPIENT. Teaching staff always
see who wrote what, so they can act on misuse. A recipient sees only a summary (average per question and unattributed
comments), only after the teacher releases it, and only when at least MIN_GROUP people answered about them, so a single
response cannot be traced back to its author.
"""
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import teams
from .i18n import team_label
from .ctx import course_id as cid
from .models import PeerForm, PeerResponse, User, now

KINDS = {'peer': 'Each teammate', 'team': 'Your team as a whole', 'course': 'The course', 'self': 'Yourself'}
MIN_GROUP = 2


class PeerError(Exception):
    pass


def lines_to_items(text, limit=12):
    out, taken = [], set()
    for line in (text or '').splitlines():
        label = line.strip()[:200]
        if not label:
            continue
        base = ''.join(c if c.isalnum() else '-' for c in label.lower()).strip('-')[:24] or 'q'
        k, i = base, 2
        while k in taken:
            k, i = f'{base}-{i}', i + 1
        taken.add(k)
        out.append({'id': k, 'label': label})
    return out[:limit]


def is_open(f: PeerForm, t=None):
    t = t or now()
    return f.active and not f.released and (not f.opens_at or t >= f.opens_at) and (not f.closes_at or t <= f.closes_at)


def forms(db, active_only=True):
    q = select(PeerForm).where(PeerForm.course_id == cid())
    if active_only:
        q = q.where(PeerForm.active.is_(True))
    return list(db.scalars(q.order_by(PeerForm.id.desc())))


def targets(db, f: PeerForm, user):
    """[(to_key, label, to_user)] this student is asked to give feedback on."""
    team = teams.team_of(db, user.id)
    if f.kind == 'peer':
        return [(f'u:{m.id}', m.full_name, m) for m in (teams.members(db, team) if team else []) if m.id != user.id]
    if f.kind == 'team':
        return [(f'team:{team}', team_label(team, 'Team'), None)] if team else []
    if f.kind == 'self':
        return [('self', 'Yourself', user)]
    return [('course', 'The course', None)]


def response(db, f, user, to_key):
    return db.scalar(select(PeerResponse).where(PeerResponse.form_id == f.id, PeerResponse.from_user_id == user.id, PeerResponse.to_key == to_key))


def todo(db, user):
    """Open forms with their targets and my status: [(form, [(key, label, status)])]."""
    out = []
    for f in forms(db):
        if not is_open(f):
            continue
        rows = []
        for key, label, _ in targets(db, f, user):
            r = response(db, f, user, key)
            rows.append((key, label, r.status if r else 'none'))
        if rows:
            out.append((f, rows))
    return out


def pending_count(db, user):
    return sum(1 for f, rows in todo(db, user) for _, _, st in rows if st != 'submitted')


def save(db, f, user, to_key, ratings, comments, submit):
    if not is_open(f):
        raise PeerError('This feedback form is closed.')
    allowed = {k: (lab, u) for k, lab, u in targets(db, f, user)}
    if to_key not in allowed:
        raise PeerError('You are not asked to give this feedback.')
    clean = {}
    for d in f.dimensions:
        v = ratings.get(d['id'])
        if v not in (None, ''):
            try:
                v = int(v)
                assert 1 <= v <= f.scale
            except (ValueError, AssertionError):
                raise PeerError('Ratings must be on the scale shown.')
            clean[d['id']] = v
    text = {p['id']: (comments.get(p['id']) or '').strip()[:5000] for p in f.prompts}
    if submit:
        missing = [d['label'] for d in f.dimensions if d['id'] not in clean]
        if missing:
            raise PeerError('Rate every item before submitting: ' + ', '.join(missing[:4]))
    r = response(db, f, user, to_key)
    if r is None:
        to_user = allowed[to_key][1]
        r = PeerResponse(form_id=f.id, course_id=f.course_id, from_user_id=user.id, to_key=to_key,
                         to_user_id=to_user.id if to_user is not None else None, team=teams.team_of(db, user.id), ratings={}, comments={})
        db.add(r)
    r.ratings, r.comments, r.saved_at = clean, text, now()
    if submit:
        r.status, r.submitted_at = 'submitted', now()
    return r


def received(db, user):
    """Released peer/self summaries about this student: [(form, n, {dim: avg}, [comments])]. Withheld below MIN_GROUP."""
    out = []
    for f in forms(db):
        if not f.released or f.recipient_view == 'none' or f.kind not in ('peer',):
            continue
        rs = list(db.scalars(select(PeerResponse).where(PeerResponse.form_id == f.id, PeerResponse.to_user_id == user.id,
                                                        PeerResponse.status == 'submitted', PeerResponse.from_user_id != user.id)))
        if len(rs) < MIN_GROUP:
            out.append((f, len(rs), None, []))
            continue
        avg = {d['id']: round(sum(r.ratings.get(d['id'], 0) for r in rs) / len(rs), 1) for d in f.dimensions}
        comments = sorted([c for r in rs for c in (r.comments or {}).values() if c], key=str.lower)   # sorted: no order clue
        out.append((f, len(rs), avg, comments))
    return out


def completion(db, f):
    """Expected vs submitted responses for a form, and who has not finished (for teachers)."""
    studs = list(db.scalars(select(User).where(User.class_member(), User.active.is_(True)).order_by(User.full_name)))
    expected, missing = 0, []
    sub = {(r.from_user_id, r.to_key) for r in db.scalars(select(PeerResponse).where(PeerResponse.form_id == f.id, PeerResponse.status == 'submitted'))}
    for s in studs:
        ts = targets(db, f, s)
        expected += len(ts)
        left = [lab for k, lab, _ in ts if (s.id, k) not in sub]
        if left:
            missing.append((s, left))
    done = len(sub)
    return {'expected': expected, 'submitted': done, 'rate': round(100 * done / expected, 1) if expected else None, 'missing': missing}


def missing_count(db):
    return sum(len(left) for f in forms(db) if is_open(f) for _, left in completion(db, f)['missing'])
