"""Operations on the demonstration environment: create, verify, reset to a stage, the demo clock, snapshots, persona look-up.

Every destructive step selects rows only through ownership.owned(env.id). Real courses and people are never read for deletion;
before and after fingerprints of course 1 prove it (validate())."""
from datetime import datetime, timedelta

from sqlalchemy import func, select

from ..models import Course, CourseMember, DemoEnv, DemoSnapshot, Quiz, Task, User, now
from . import content as C, ownership as O
from .seed import STAGE_WEEK, STAGES, Builder


def env(db, create=False):
    e = db.scalar(select(DemoEnv).where(DemoEnv.code == C.CODE))
    if e is None and create:
        e = DemoEnv(code=C.CODE, name='Software Engineering demonstration', version=C.DATASET_VERSION, stage='w06', status='empty')
        db.add(e)
        db.flush()
    return e


def course(db, e):
    return db.scalar(select(Course).where(Course.demo_env_id == e.id)) if e else None


# 2.12.13: the personas' own AI connections (a key copied in for recording) survive a stage load or a snapshot restore. The
# rows are matched by e-mail, because the persona users are created again with new ids; each key is opened for the old id and
# sealed again for the new one (vault binds the owner's id into the ciphertext). The key is never logged or returned.
_AI_COLS = ('provider', 'model', 'key_hint', 'language', 'features', 'enabled', 'strict', 'consent_at', 'status', 'last_error', 'price',
            'price_checked_at', 'created_at', 'updated_at')


def keep_ai(db, e):
    from ..assist import vault
    from ..models import AIConnection
    kept = []
    for conn, mail in db.execute(select(AIConnection, User.email).join(User, User.id == AIConnection.user_id).where(User.demo_env_id == e.id)):
        secret = None
        if conn.key_enc:
            try:
                secret = vault.open_(conn.key_enc, conn.user_id)
            except vault.VaultUnavailable:
                continue                                         # unreadable (another key-encryption key): nothing to carry
        kept.append((mail, {k: getattr(conn, k) for k in _AI_COLS}, conn.endpoint_id, secret))
    return kept


def restore_ai(db, e, kept):
    from ..assist import vault
    from ..models import AIConnection, AIEndpoint
    users = {u.email: u for u in db.scalars(select(User).where(User.demo_env_id == e.id))}
    n = 0
    for mail, cols, endpoint_id, secret in kept:
        u = users.get(mail)
        if u is None:
            continue
        conn = db.scalar(select(AIConnection).where(AIConnection.user_id == u.id))
        if conn is None:
            conn = AIConnection(user_id=u.id)
            db.add(conn)
        for k, v in cols.items():
            setattr(conn, k, v)
        conn.endpoint_id = endpoint_id if endpoint_id and db.get(AIEndpoint, endpoint_id) else None
        conn.key_enc = vault.seal(secret, u.id) if secret else None
        n += 1
    db.flush()
    return n


def build(db, stage='w06'):
    """Reset (if anything exists) and build the stage. Returns (counts, deleted)."""
    if stage not in STAGE_WEEK:
        raise ValueError('unknown stage')
    e = env(db, create=True)
    kept = keep_ai(db, e)
    deleted = O.delete_owned(db, O.owned(db, e.id))
    db.flush()
    Builder(db, e, stage).run()
    db.flush()
    restore_ai(db, e, kept)
    e.stage, e.version, e.status = stage, C.DATASET_VERSION, 'active'
    e.anchor_at = e.generated_at = e.updated_at = now()
    db.flush()
    return O.counts(O.owned(db, e.id)), deleted


def ensure(db):
    """Create the demo once (idempotent: an existing environment and its changes are kept)."""
    e = env(db)
    if e and course(db, e):
        return False
    build(db, 'w06')
    return True


def shift(db, e, delta: timedelta):
    """The demo clock: move every demo date by delta (team-rule dates in the course settings too). Real data is untouched."""
    sets = O.owned(db, e.id)
    n = O.shift_dates(db, sets, delta)
    c = course(db, e)
    if c:
        s = dict(c.settings or {})
        r = dict(s.get('team_rules') or {})
        for k in ('deadline', 'opens_at'):
            if r.get(k):
                r[k] = (datetime.fromisoformat(r[k]) + delta).isoformat()
        s['team_rules'] = r
        c.settings = s
    e.anchor_at = (e.anchor_at or now()) + delta
    e.updated_at = now()
    return n


def refresh(db, e):
    """Bring the scenario back to 'today' (dates were seeded relative to the day it was built)."""
    return shift(db, e, now() - (e.anchor_at or now()))


def advance(db, e, days):
    """Make the demo feel `days` later: every date moves `days` earlier."""
    return shift(db, e, -timedelta(days=days))


def academic_date(db, e):
    c = course(db, e)
    if not c or not c.term or not c.term.start:
        return None
    from ..web import tz
    today = now().astimezone(tz()).date()
    days = (today - c.term.start).days
    return {'week': days // 7 + 1, 'day': today.strftime('%A'), 'date': today}


def save_snapshot(db, e, name, user):
    raw, n = O.dump(db, O.owned(db, e.id))
    s = DemoSnapshot(demo_env_id=e.id, name=(name or 'Snapshot').strip()[:120], stage=e.stage, rows=n, size=len(raw), data=raw,
                     created_by=user.id if user else None)
    db.add(s)
    db.flush()
    return s


def restore_snapshot(db, e, snap):
    kept = keep_ai(db, e)
    O.delete_owned(db, O.owned(db, e.id))
    db.flush()
    n = O.load(db, snap.data)
    db.flush()
    restore_ai(db, e, kept)
    e.stage, e.updated_at = snap.stage or e.stage, now()
    return n


def stats(db, e):
    c = course(db, e)
    if not c:
        return None
    roles = dict(db.execute(select(CourseMember.role, func.count()).where(CourseMember.course_id == c.id).group_by(CourseMember.role)).all())
    placed = db.scalar(select(func.count()).select_from(CourseMember).where(CourseMember.course_id == c.id, CourseMember.role == 'student',
                                                                             CourseMember.team.is_not(None))) or 0
    from .. import ctx, teams
    with ctx.using(c.id):
        n_teams = len(teams.names(db))
    return {'students': roles.get('student', 0), 'faculty': roles.get('faculty', 0), 'tas': roles.get('ta', 0),
            'admins': db.scalar(select(func.count()).select_from(User).where(User.demo_env_id == e.id, User.roles.any('demo_admin'))) or 0,
            'teams': n_teams, 'placed': placed, 'unplaced': roles.get('student', 0) - placed,
            'assignments': db.scalar(select(func.count()).select_from(Task).where(Task.course_id == c.id)) or 0,
            'quizzes': db.scalar(select(func.count()).select_from(Quiz).where(Quiz.course_id == c.id, Quiz.kind == 'graded')) or 0,
            'practice': db.scalar(select(func.count()).select_from(Quiz).where(Quiz.course_id == c.id, Quiz.kind == 'practice')) or 0,
            'weeks': len((c.settings or {}).get('week_content') or {}), 'course': c}


def personas(db, e):
    """[(group, [(user, note)])] for the switcher: featured students first, then staff, then every other demo student."""
    by_mail = {u.email: u for u in db.scalars(select(User).where(User.demo_env_id == e.id))}
    from .seed import slug
    feat = [(by_mail.get(f'{slug(n)}@{C.DOMAIN}'), note) for _, n, note in C.FEATURED]
    staff = {'faculty': [], 'ta': [], 'demo_admin': []}
    for key, name, role, local, group in C.STAFF:
        u = by_mail.get(f'{local}@{C.DOMAIN}')
        if u:
            staff[role].append((u, {'faculty': 'Course coordinator' if key == 'coord' else 'Faculty', 'ta': f'Teaching assistant, {group}',
                                     'demo_admin': 'Administrator (demo-scoped)'}[role]))
    featured_ids = {u.id for u, _ in feat if u}
    others = sorted((u for u in by_mail.values() if 'student' in (u.roles or []) and u.id not in featured_ids), key=lambda u: u.full_name)
    return [('Featured students', [(u, n) for u, n in feat if u]), ('Faculty', staff['faculty']), ('Teaching assistants', staff['ta']),
            ('Administrator', staff['demo_admin']), ('All other students', [(u, '') for u in others])]


def persona_by_key(db, e, key):
    from .seed import slug
    for k, n, _ in C.FEATURED:
        if k == key:
            return db.scalar(select(User).where(User.demo_env_id == e.id, User.email == f'{slug(n)}@{C.DOMAIN}'))
    for k, _, _, local, _ in C.STAFF:
        if k == key:
            return db.scalar(select(User).where(User.demo_env_id == e.id, User.email == f'{local}@{C.DOMAIN}'))
    return None


def validate(db, e):
    """The record counts against the brief's targets, plus integrity checks (all from the database)."""
    from ..models import (Attempt, DemoMail, FormResponse, FormTemplate, Meeting, Notification, PeerForm, PeerResponse, Submission,
                          TeamInvite, Thread)
    c = course(db, e)
    if not c:
        return None
    st = stats(db, e)
    cid = c.id

    def cnt(model, *where):
        return db.scalar(select(func.count()).select_from(model).where(*where)) or 0
    qids = list(db.scalars(select(Quiz.id).where(Quiz.course_id == cid)))
    questions = sum(len((q.content or {}).get('questions') or []) for q in db.scalars(select(Quiz).where(Quiz.course_id == cid, Quiz.kind == 'graded')))
    ref = db.scalar(select(FormTemplate).where(FormTemplate.course_id == cid, FormTemplate.kind == 'reflection'))
    sizes = dict(db.execute(select(CourseMember.team, func.count()).where(CourseMember.course_id == cid, CourseMember.role == 'student',
                                                                         CourseMember.team.is_not(None)).group_by(CourseMember.team)).all())
    max_size = ((c.settings or {}).get('team_rules') or {}).get('max_size', 4)
    rows = [('Demo course offerings', 1, 1 if c else 0), ('Demo administrators', 1, st['admins']), ('Faculty members', 2, st['faculty']),
            ('Teaching assistants', 3, st['tas']), ('Students', 60, st['students']), ('Student enrolments', 60, st['students']),
            ('Tutorial groups', 3, len(set(db.scalars(select(CourseMember.section).where(CourseMember.course_id == cid, CourseMember.role == 'student'))))),
            ('Teaching weeks', 12, st['weeks']), ('Project teams', 15, st['teams']), ('Assigned students', 54, st['placed']),
            ('Unassigned students', 6, st['unplaced']), ('Assignments', 5, st['assignments']), ('Quizzes', 6, st['quizzes']),
            ('Quiz questions', 60, questions), ('Practice sets', None, st['practice']), ('Scheduled weekly reflections', 12, len(ref.weeks or []) if ref else 0),
            ('Reflection responses', None, cnt(FormResponse, FormResponse.course_id == cid)),
            ('Quiz attempts', None, cnt(Attempt, Attempt.quiz_id.in_(qids or [-1]))),
            ('Assignment submissions', None, cnt(Submission, Submission.task_id.in_(select(Task.id).where(Task.course_id == cid)))),
            ('Team meetings', None, cnt(Meeting, Meeting.course_id == cid)), ('Peer feedback responses', None, cnt(PeerResponse, PeerResponse.course_id == cid)),
            ('Peer feedback forms', None, cnt(PeerForm, PeerForm.course_id == cid)), ('Discussion threads', None, cnt(Thread, Thread.course_id == cid)),
            ('Team invitations', None, cnt(TeamInvite, TeamInvite.course_id == cid)), ('Notifications', None, cnt(Notification, Notification.course_id == cid)),
            ('Demo inbox messages', None, cnt(DemoMail, DemoMail.demo_env_id == e.id))]
    checks = {'team capacity respected': all(n <= max_size for n in sizes.values()),
              'no duplicate enrolments': not db.execute(select(CourseMember.user_id, CourseMember.role, func.count()).where(CourseMember.course_id == cid)
                                                       .group_by(CourseMember.user_id, CourseMember.role).having(func.count() > 1)).first(),
              'boundary: no demo/real cross references': not O.leaks(db, e.id),
              'demo users only in demo courses': not db.scalar(select(func.count()).select_from(CourseMember).join(User, User.id == CourseMember.user_id)
                                                               .join(Course, Course.id == CourseMember.course_id)
                                                               .where(func.coalesce(User.demo_env_id, 0) != func.coalesce(Course.demo_env_id, 0)))}
    return {'rows': rows, 'checks': checks, 'team_sizes': dict(sorted(sizes.items()))}


__all__ = ['STAGES', 'env', 'course', 'build', 'ensure', 'refresh', 'advance', 'academic_date', 'save_snapshot', 'restore_snapshot', 'stats',
           'personas', 'persona_by_key', 'validate']


# ---------------------------------------------------------------- 2.17.0: a central exam to show timed quizzes
EXAM_KEY = 'demo/central-exam'


def add_exam_demo(db, e, minutes=50):
    """A graded central exam in DEMO-SE301 that opens now for `minutes` (fixed window), draws 5 of 10 questions per attempt, and
    has 3 students who already finished (so the integrity advisor has something to count). Built again on each call."""
    from datetime import timedelta
    from .. import ctx, logic
    from ..models import Attempt, QuizAccommodation
    from .seed import slug
    c = course(db, e)
    if c is None:
        return None
    for old in db.scalars(select(Quiz).where(Quiz.course_id == c.id, (Quiz.key == EXAM_KEY) | (Quiz.replaces_id.in_(
            select(Quiz.id).where(Quiz.course_id == c.id, Quiz.key == EXAM_KEY))))):
        db.delete(old)
    db.flush()
    pool = [x for q in db.scalars(select(Quiz).where(Quiz.course_id == c.id, Quiz.kind == 'graded').order_by(Quiz.week))
            for x in (q.content or {}).get('questions') or [] if isinstance(x, dict) and x.get('type') in ('single', 'true_false', 'multiple')][:10]
    content = {'format': 2, 'title': 'Week 6 central exam', 'week': 6, 'kind': 'graded', 'time_limit_minutes': minutes,
               'questions': [dict(x, id=f'q{i:02d}') for i, x in enumerate(pool, 1)]}
    t = now()
    q = Quiz(course_id=c.id, source='portal', key=EXAM_KEY, week=6, kind='graded', title=content['title'], content=content, content_hash='demo',
             source_path='(demo)', locked=False, opens_at=t - timedelta(minutes=1), closes_at=t + timedelta(minutes=minutes), fixed_window=True,
             pool_size=5, max_attempts=1, show_results='after_release')
    db.add(q)
    db.flush()
    featured = {f'{slug(n)}@{C.DOMAIN}' for _, n, _ in C.FEATURED}
    done = [u for u in db.scalars(select(User).join(CourseMember, CourseMember.user_id == User.id).where(
        CourseMember.course_id == c.id, CourseMember.role == 'student').order_by(User.full_name)) if u.email not in featured][:6]
    with ctx.using(c.id):
        for i, u in enumerate(done):                         # 2.18.0: varied answers, so the item analysis has something to show
            snap = dict(content)                             # every finished student had all 10, for a richer analysis
            a = Attempt(quiz_id=q.id, user_id=u.id, number=1, snapshot=snap, seed=7 + i, started_at=t - timedelta(minutes=1))
            db.add(a)
            db.flush()
            form = {}
            for j, x in enumerate(snap['questions']):
                # q01 everyone (too easy), q04 only the weaker ones (negative discrimination), the rest by ability
                right = True if j == 0 else (i < 2 if j == 3 else i >= (j % 5))
                if x['type'] == 'true_false':
                    form[f'q_{x["id"]}'] = [str(x['answer'] if right else not x['answer']).lower()]
                elif x['type'] == 'single':
                    form[f'q_{x["id"]}'] = [str(x['answer'] if right else (x['answer'] + 1) % len(x['options']))]
                elif x['type'] == 'multiple':
                    wrong = [k for k in range(len(x['options'])) if k not in x['answer']][:1] or [0]
                    form[f'q_{x["id"]}'] = [str(k) for k in (x['answer'] if right else wrong)]
            logic._record(db, a, form, t)
        mia = db.scalar(select(User).where(User.demo_env_id == e.id, User.email == f'mia.carter@{C.DOMAIN}'))
        m = db.scalar(select(CourseMember).where(CourseMember.course_id == c.id, CourseMember.user_id == mia.id)) if mia else None
        if m is not None:                                    # 2.18.0: a course-wide accommodation to show
            m.exam_multiplier, m.exam_reason = 1.5, 'Disability support plan (demo)'
    db.flush()
    return q, len(done)


def add_rules_demo(db, e):
    """2.19.0: release rules and a late rule in DEMO-SE301 (built again on each call): the second assignment opens after the
    first is submitted, Week 8 opens in two days, and the first assignment loses 10% a day late, up to 3 days."""
    from datetime import timedelta
    from ..models import ReleaseRule
    c = course(db, e)
    if c is None:
        return None
    tasks = list(db.scalars(select(Task).where(Task.course_id == c.id, Task.active.is_(True)).order_by(Task.week, Task.id)))[:2]
    if len(tasks) < 2:
        return None
    for r in db.scalars(select(ReleaseRule).where(ReleaseRule.course_id == c.id)):
        db.delete(r)
    db.flush()
    first, second = tasks
    db.add(ReleaseRule(course_id=c.id, item_kind='task', item_id=second.id, conditions=[{'type': 'done', 'kind': 'task', 'id': first.id}]))
    db.add(ReleaseRule(course_id=c.id, item_kind='week', item_id=8, conditions=[{'type': 'date', 'at': (now() + timedelta(days=2)).isoformat()}]))
    first.late_policy, first.late_penalty, first.late_max_days = 'daily', 10, 3
    db.flush()
    return first, second
