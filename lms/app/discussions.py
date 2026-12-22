"""LMS-native course discussions and questions (2.1): replaces asking on GitHub or in outside chats for ordinary course talk.

Visibility: a thread is for the whole course, or for one team (that team and the teaching staff only). Hidden threads and
posts are kept for the record but shown only to staff. Private feedback on work stays on the work (Feedback, submissions);
it never appears here.
"""
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from sqlalchemy.exc import IntegrityError

from .ctx import course_id as cid
from .models import Post, Thread, ThreadMark, User, now

KINDS = {'question': 'Question', 'discussion': 'Discussion'}


class PostError(Exception):
    pass


def is_staff(user: User):
    return user.is_grader          # faculty, TA or admin in this course


ANON = 'Anonymous classmate'


def anonymous_allowed(db: Session):
    from . import settings
    return bool((settings.get(db, 'discussions') or {}).get('anonymous', True))


def shown_name(post: Post, viewer_staff: bool):
    """2.11.6 (QW-5): what a reader sees as the author. Students (and an admin viewing as a student) see 'Anonymous classmate'
    for an anonymous post, the author's own posts included; teaching staff see the real name with the marker."""
    real = post.author.full_name if post.author else 'Former member'
    if post.anonymous and not viewer_staff:
        return ANON
    return real


def visible_filter(user: User, team):
    if is_staff(user):
        return Thread.course_id == cid()
    conds = [Thread.team.is_(None)]
    if team:
        conds.append(Thread.team == team)
    return (Thread.course_id == cid()) & Thread.hidden.is_(False) & or_(*conds)


def threads(db: Session, user: User, team, kind=None, week=None, unanswered=False):
    q = select(Thread).where(visible_filter(user, team))
    if kind in KINDS:
        q = q.where(Thread.kind == kind)
    if week:
        q = q.where(Thread.week == week)
    if unanswered:
        q = q.where(Thread.kind == 'question', Thread.answered.is_(False))
    rows = list(db.scalars(q.order_by(Thread.pinned.desc(), Thread.last_post_at.desc()).limit(200)))
    # 2.11.6 (QW-5): pinned first, then unanswered questions, then by "Same question" count, then the latest activity
    same = mark_counts(db, [t.id for t in rows])
    rows.sort(key=lambda t: (not t.pinned, not (t.kind == 'question' and not t.answered), -same.get(t.id, 0)))
    return rows


def mark_counts(db: Session, ids, kind='same'):
    if not ids:
        return {}
    return dict(db.execute(select(ThreadMark.thread_id, func.count()).where(ThreadMark.thread_id.in_(ids), ThreadMark.kind == kind)
                           .group_by(ThreadMark.thread_id)).all())


def my_marks(db: Session, user: User, ids):
    if not ids:
        return set()
    return set(db.execute(select(ThreadMark.thread_id, ThreadMark.kind).where(ThreadMark.thread_id.in_(ids),
                                                                              ThreadMark.user_id == user.id)).all())


def toggle_mark(db: Session, user: User, thread: Thread, kind):
    """'same' (+1, students only, not on your own question) or 'follow'. Returns True when now set."""
    if kind not in ('same', 'follow'):
        raise PostError('Unknown action.')
    if kind == 'same' and (is_staff(user) or thread.kind != 'question' or thread.author_id == user.id):
        raise PostError('Only classmates can add "Same question" to a question.')
    m = db.scalar(select(ThreadMark).where(ThreadMark.thread_id == thread.id, ThreadMark.user_id == user.id, ThreadMark.kind == kind))
    if m:
        db.delete(m)
        return False
    follow(db, user, thread, kind)
    return True


def follow(db: Session, user: User, thread: Thread, kind='follow'):
    try:
        with db.begin_nested():
            db.add(ThreadMark(thread_id=thread.id, user_id=user.id, kind=kind))
            db.flush()
    except IntegrityError:
        pass


def endorse(db: Session, user: User, post: Post, on=True):
    if not is_staff(user):
        raise PostError('Only teaching staff can endorse an answer.')
    if post.thread.posts and post.thread.posts[0].id == post.id:
        raise PostError('Endorse a reply, not the question itself.')
    post.endorsed_by, post.endorsed_at = (user.id, now()) if on else (None, None)
    if on and post.thread.kind == 'question':
        post.thread.answered = True


def notify_followers(db: Session, thread: Thread, post: Post, actor: User):
    """QW-5 Follow, delivered by QW-4 (category Discussions: instant, daily digest or off; the bell always). Never to the writer.
    The text never names an anonymous writer."""
    from . import automation
    ids = [u for u in db.scalars(select(ThreadMark.user_id).where(ThreadMark.thread_id == thread.id, ThreadMark.kind == 'follow'))
           if u != actor.id]
    n = 0
    for u in db.scalars(select(User).where(User.id.in_(ids or [-1]), User.active.is_(True))):
        who = shown_name(post, is_staff(u))
        n += automation.notify(db, u, 'discussion', f'post:{post.id}', f'New reply in "{thread.title[:120]}" from {who}.',
                               f'/discussions/{thread.id}#p{post.id}', title=f'New reply: {thread.title[:60]}',
                               email_text=f'"{thread.title[:120]}"-এ নতুন reply দিয়েছেন **{who}**।')
    return n


def reply_counts(db: Session, ids):
    if not ids:
        return {}
    return dict(db.execute(select(Post.thread_id, func.count() - 1).where(Post.thread_id.in_(ids), Post.hidden.is_(False))
                           .group_by(Post.thread_id)).all())


def get(db: Session, user: User, team, thread_id):
    t = db.scalar(select(Thread).where(Thread.id == thread_id, visible_filter(user, team)))
    return t


def _text(s, lo, hi, what):
    s = (s or '').strip()
    if len(s) < lo:
        raise PostError(f'{what} is too short.')
    return s[:hi]


def create(db: Session, user: User, team, title, body, kind='question', week=None, team_only=False, anonymous=False):
    title = _text(title, 3, 200, 'The title')
    body = _text(body, 1, 20000, 'The message')
    if kind not in KINDS:
        kind = 'question'
    if team_only and not team:
        raise PostError('You are not in a team, so you cannot start a team-only thread.')
    t = Thread(course_id=cid(), author_id=user.id, kind=kind, title=title, week=week or None, team=team if team_only else None,
               answered=False, last_post_at=now())
    t.posts.append(Post(author_id=user.id, body=body, anonymous=_anon(db, user, anonymous)))
    db.add(t)
    db.flush()
    follow(db, user, t)                     # you follow what you start
    return t


def _anon(db, user, wanted):
    return bool(wanted) and not is_staff(user) and anonymous_allowed(db)


def reply(db: Session, user: User, thread: Thread, body, anonymous=False):
    if thread.locked and not is_staff(user):
        raise PostError('This thread is closed for replies.')
    body = _text(body, 1, 20000, 'The reply')
    p = Post(thread_id=thread.id, author_id=user.id, body=body, anonymous=_anon(db, user, anonymous))
    db.add(p)
    thread.last_post_at = now()
    if thread.kind == 'question' and is_staff(user):
        thread.answered = True
    db.flush()
    notify_followers(db, thread, p, user)
    follow(db, user, thread)                # you follow what you reply to
    return p


def edit(db: Session, user: User, post: Post, body):
    if post.author_id != user.id:
        raise PostError('You can edit only your own posts.')
    if post.thread.locked and not is_staff(user):
        raise PostError('This thread is closed.')
    post.body = _text(body, 1, 20000, 'The message')
    post.edited_at = now()
    return post


def moderate(db: Session, user: User, thread: Thread, action, post: Post | None = None):
    """Teaching staff only: pin, unpin, lock, unlock, hide, unhide (thread or post), answered, unanswered."""
    if not is_staff(user):
        raise PostError('Only teaching staff can do this.')
    if post is not None:
        if action not in ('hide', 'unhide'):
            raise PostError('Unknown action.')
        post.hidden = action == 'hide'
        return
    flags = {'pin': ('pinned', True), 'unpin': ('pinned', False), 'lock': ('locked', True), 'unlock': ('locked', False),
             'hide': ('hidden', True), 'unhide': ('hidden', False), 'answered': ('answered', True), 'unanswered': ('answered', False)}
    if action not in flags:
        raise PostError('Unknown action.')
    setattr(thread, *flags[action])


def unanswered_count(db: Session):
    return db.scalar(select(func.count()).select_from(Thread).where(Thread.course_id == cid(), Thread.kind == 'question',
                                                                     Thread.answered.is_(False), Thread.hidden.is_(False))) or 0
