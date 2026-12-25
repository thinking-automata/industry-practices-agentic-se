"""Which rows a demo environment owns, computed only from its id.

Roots carry the id explicitly: demo_envs itself, and the users, courses and terms with demo_env_id = the environment, plus the
environment's own tables (demo_mail, demo_snapshots). Every other row is owned when one of its ownership foreign keys points at
an owned row (course_id, user_id, quiz_id, attempt_id, thread_id ...). "Actor" columns (who graded, who created ...) never
confer ownership: they record who did something.

Destructive operations (reset, snapshot restore) delete exactly these id sets, table by table; never by name or e-mail, never
by truncating a table. leaks() proves the boundary: no real row references a demo row and no demo row references a real one.
"""
import base64
import gzip
import hashlib
import json
from datetime import date, datetime, timedelta

from sqlalchemy import Date, DateTime, func, or_, select, text

from ..db import Base

SKIP = {'audit_log', 'email_log', 'login_failures', 'user_sessions', 'settings', 'archives', 'demo_envs', 'demo_snapshots', 'alembic_version'}
ACTOR = {'graded_by', 'created_by', 'author_id', 'updated_by', 'voided_by', 'saved_by', 'submitted_by', 'feedback_by', 'assignee_id',
         'prov_by', 'actor_id', 'granted_by', 'facilitator_id', 'recorder_id', 'cloned_from'}


def tables():
    return [t for t in Base.metadata.sorted_tables if t.name not in SKIP and 'id' in t.c]


def _owned(db, roots):
    """roots: {'users': ids, 'courses': ids, 'terms': ids, 'demo_envs': ids, ...}. Returns {table: set(ids)} closed over ownership FKs."""
    out = {k: set(v) for k, v in roots.items()}
    for t in tables():
        conds = []
        if 'demo_env_id' in t.c and out.get('demo_envs'):
            conds.append(t.c.demo_env_id.in_(out['demo_envs']))
        if t.name in roots:
            conds.append(t.c.id.in_(roots[t.name] or [-1]))
        for fk in t.foreign_keys:
            col, ref = fk.parent, fk.column.table.name
            if col.name in ACTOR or ref == t.name or not out.get(ref):
                continue
            conds.append(col.in_(out[ref]))
        if conds:
            out[t.name] = out.get(t.name, set()) | set(db.scalars(select(t.c.id).where(or_(*conds))))
    return out


def owned(db, env_id):
    from ..models import Course, Term, User
    roots = {'demo_envs': {env_id},
             'users': set(db.scalars(select(User.id).where(User.demo_env_id == env_id))),
             'courses': set(db.scalars(select(Course.id).where(Course.demo_env_id == env_id))),
             'terms': set(db.scalars(select(Term.id).where(Term.demo_env_id == env_id)))}
    return _owned(db, roots)


def real_scope(db, course_id):
    """Course course_id and everything that belongs to it and to its people (for before/after fingerprints)."""
    from ..models import Course, CourseMember
    c = db.get(Course, course_id)
    users = set(db.scalars(select(CourseMember.user_id).where(CourseMember.course_id == course_id)))
    return _owned(db, {'courses': {course_id}, 'users': users, 'terms': {c.term_id} if c else set()})


def counts(sets):
    return {k: len(v) for k, v in sorted(sets.items()) if v}


def fingerprint(db, sets):
    """{table: [rows, md5 of the rows' full text in id order]}: any change to any column of any row changes it."""
    out = {}
    for t in tables():
        ids = sets.get(t.name)
        if not ids:
            continue
        h = db.scalar(text(f'SELECT md5(string_agg(x::text, \'|\' ORDER BY x.id)) FROM {t.name} x WHERE x.id = ANY(:ids)'), {'ids': list(ids)})
        out[t.name] = [len(ids), h]
    return out


def digest(fp):
    return hashlib.sha256(json.dumps(fp, sort_keys=True).encode()).hexdigest()


def leaks(db, env_id, sets=None):
    """Rows that cross the boundary: a real row pointing at a demo row, or a demo row pointing at a real user or course.
    Returns [(table, column, count)]; empty means isolated."""
    sets = sets or owned(db, env_id)
    out = []
    for t in tables():
        mine = sets.get(t.name, set())
        for fk in t.foreign_keys:
            col, ref = fk.parent, fk.column.table.name
            if ref in SKIP:
                continue
            theirs = sets.get(ref, set())
            q = select(func.count()).select_from(t).where(col.is_not(None))
            if mine:
                n1 = db.scalar(q.where(t.c.id.not_in(mine)).where(col.in_(theirs))) if theirs else 0       # real -> demo
                n2 = db.scalar(q.where(t.c.id.in_(mine)).where(col.not_in(theirs or {-1})))                # demo -> real
            else:
                n1, n2 = (db.scalar(q.where(col.in_(theirs))) if theirs else 0), 0
            if n1 or n2:
                out.append((t.name, col.name, n1 + n2))
    return out


def delete_owned(db, sets):
    """Delete exactly the given rows, children first. Returns the number of rows deleted."""
    n = 0
    for t in reversed(tables()):
        ids = sets.get(t.name)
        if ids:
            n += db.execute(t.delete().where(t.c.id.in_(ids))).rowcount
    return n


def shift_dates(db, sets, delta: timedelta):
    """Move every date and time of the owned rows by delta (the demo clock). Real rows are never touched."""
    n = 0
    for t in tables():
        ids = sets.get(t.name)
        if not ids:
            continue
        cols = [c for c in t.c if isinstance(c.type, (DateTime, Date))]
        if not cols:
            continue
        vals = {c.name: (c + (timedelta(days=delta.days) if isinstance(c.type, Date) else delta)) for c in cols}
        n += db.execute(t.update().where(t.c.id.in_(ids)).values(**vals)).rowcount
    return n


# ---------------- snapshots ----------------

def _enc(v):
    if isinstance(v, datetime):
        return {'$dt': v.isoformat()}
    if isinstance(v, date):
        return {'$d': v.isoformat()}
    if isinstance(v, (bytes, bytearray, memoryview)):
        return {'$b': base64.b64encode(bytes(v)).decode()}
    return v


def _dec(v):
    if isinstance(v, dict) and len(v) == 1:
        if '$dt' in v:
            return datetime.fromisoformat(v['$dt'])
        if '$d' in v:
            return date.fromisoformat(v['$d'])
        if '$b' in v:
            return base64.b64decode(v['$b'])
    return v


def dump(db, sets):
    data, n = {}, 0
    for t in tables():
        ids = sets.get(t.name)
        if not ids:
            continue
        rows = [{k: _enc(v) for k, v in r._mapping.items()} for r in db.execute(select(t).where(t.c.id.in_(ids)).order_by(t.c.id))]
        data[t.name] = rows
        n += len(rows)
    raw = gzip.compress(json.dumps(data, separators=(',', ':')).encode())
    return raw, n


def load(db, raw):
    data = json.loads(gzip.decompress(raw))
    n = 0
    for t in tables():
        rows = data.get(t.name)
        if rows:
            db.execute(t.insert(), [{k: _dec(v) for k, v in r.items()} for r in rows])
            n += len(rows)
            db.execute(text(f"SELECT setval(pg_get_serial_sequence('{t.name}', 'id'), GREATEST((SELECT max(id) FROM {t.name}), 1))"))
    return n
