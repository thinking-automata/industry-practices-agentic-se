"""2.11 (QW-2): reply to feedback. A thread hangs on one feedback item the student can see:
note (a teacher's Feedback), submission (graded or with feedback), attempt (quiz feedback whose results are released) or
response (a reflection or document whose feedback is released). Private to that student and the course's staff."""
from datetime import timedelta

from sqlalchemy import func, select

from .models import Attempt, CourseMember, Feedback, FeedbackReply, FormResponse, Notification, Submission, Task, User, now

ITEMS = ('note', 'submission', 'attempt', 'response')
DELETE_WINDOW = timedelta(minutes=15)


def resolve(db, item, item_id):
    """{course_id, student_id, author_id, title, text, link_student, link_staff} for a visible feedback item, else None."""
    from . import logic
    if item == 'note':
        f = db.get(Feedback, item_id)
        if f:
            return dict(course_id=f.course_id, student_id=f.student_id, author_id=f.author_id, title='Note from your teacher', text=f.text,
                        link_student='/student/feedback', link_staff=f'/teacher/student/{f.student_id}')
    elif item == 'submission':
        s = db.get(Submission, item_id)
        old = None
        if s and not (s.feedback or s.graded_at):              # 2.12.2 (Q-4): feedback on an earlier version keeps its thread
            old = next((v for v in reversed(logic.versions(db, s)) if v.feedback or v.graded_at), None)
        if s and (s.feedback or s.graded_at or old):
            return dict(course_id=s.task.course_id, student_id=s.user_id, author_id=s.graded_by or (old.graded_by if old else None),
                        title=s.task.title, text=s.feedback or (old.feedback if old else '') or '',
                        link_student=f'/student/task/{s.task_id}', link_staff=f'/teacher/submission/{s.id}')
    elif item == 'attempt':
        a = db.get(Attempt, item_id)
        if a and a.feedback and a.status == 'submitted' and logic.results_visible(a.quiz):
            return dict(course_id=a.quiz.course_id, student_id=a.user_id, author_id=a.graded_by, title=f'{a.quiz.title}, attempt {a.number}',
                        text=a.feedback, link_student=f'/student/attempt/{a.id}', link_staff=f'/teacher/attempt/{a.id}')
    elif item == 'response':
        r = db.get(FormResponse, item_id)
        if r and r.feedback and getattr(r, 'feedback_released', False) and r.user_id:
            return dict(course_id=r.course_id, student_id=r.user_id, author_id=getattr(r, 'feedback_by', None), title=r.template.title + (f' (week {r.week})' if r.week else ''),
                        text=r.feedback, link_student=f'/forms/{r.template_id}' + (f'?week={r.week}' if r.week else ''),
                        link_staff=f'/teacher/forms/response/{r.id}')
    return None


def is_staff_of(db, user, course_id):
    if user.has('admin'):
        return True
    return bool(db.scalar(select(CourseMember.id).where(CourseMember.user_id == user.id, CourseMember.course_id == course_id,
                                                        CourseMember.role.in_(('faculty', 'ta')), CourseMember.active.is_(True))))


def can_view(db, user, info):
    return info is not None and (user.id == info['student_id'] or is_staff_of(db, user, info['course_id']))


def thread(db, item, item_id):
    return list(db.scalars(select(FeedbackReply).where(FeedbackReply.item == item, FeedbackReply.item_id == item_id).order_by(FeedbackReply.id)))


def mark_seen(db, user, item, item_id, info):
    """The other side's messages become seen when this person opens the thread (not for an admin viewing as a student)."""
    staff_side = user.id != info['student_id']
    for r in thread(db, item, item_id):
        mine_side = (r.author_id == info['student_id']) != staff_side
        if not mine_side and r.seen_at is None:
            r.seen_at = now()


def _staff_to_notify(db, info):
    a = db.get(User, info['author_id']) if info.get('author_id') else None
    if a and a.active and is_staff_of(db, a, info['course_id']):
        return [a]
    return list(db.scalars(select(User).join(CourseMember, CourseMember.user_id == User.id).where(
        CourseMember.course_id == info['course_id'], CourseMember.role == 'faculty', CourseMember.active.is_(True), User.active.is_(True))))


def post(db, user, item, item_id, info, body):
    from . import jobs
    r = FeedbackReply(course_id=info['course_id'], item=item, item_id=item_id, student_id=info['student_id'], author_id=user.id, body=body[:5000])
    db.add(r)
    db.flush()
    from_student = user.id == info['student_id']
    targets = _staff_to_notify(db, info) if from_student else [db.get(User, info['student_id'])]
    link = (f'/replies/{item}/{item_id}')
    for t in targets:
        if t is None:
            continue
        db.add(Notification(course_id=info['course_id'], user_id=t.id, kind='reply', key=f'{item}:{item_id}:{r.id}',
                            text=(f'{user.full_name} replied about {info["title"]}' if from_student else f'Your teacher replied about {info["title"]}')[:300],
                            link=link, channel='email'))
        from . import prefs
        if t.email and t.email_verified and prefs.mode(t, 'feedback') == 'instant':
            jobs.enqueue('app.tasks.send_email', t.email, f'Reply: {info["title"]}'[:120], 'reply',
                         {'name': t.full_name, 'who': user.full_name, 'item': info['title'], 'text': body[:2000], 'path': link,
                          'course_id': info['course_id'], 'from_student': from_student})
    return r


def unanswered(db, course_id):
    """Threads in this course whose latest message is the student's: [(item, item_id, last reply)]."""
    last = select(FeedbackReply.item, FeedbackReply.item_id, func.max(FeedbackReply.id).label('mx')).where(
        FeedbackReply.course_id == course_id).group_by(FeedbackReply.item, FeedbackReply.item_id).subquery()
    rows = db.scalars(select(FeedbackReply).join(last, FeedbackReply.id == last.c.mx).order_by(FeedbackReply.id.desc()))
    return [r for r in rows if r.author_id == r.student_id]


def counts_for(db, user, course_id):
    """{(item, id): number of messages} for the student's threads in this course."""
    rows = db.execute(select(FeedbackReply.item, FeedbackReply.item_id, func.count()).where(
        FeedbackReply.course_id == course_id, FeedbackReply.student_id == user.id).group_by(FeedbackReply.item, FeedbackReply.item_id))
    return {(i, n): c for i, n, c in rows}
