"""2.17.0: timed quizzes and central exams.

- The bug: an attempt started near the closing time outlived the quiz (deadline_of ignored closes_at) and was never finalised.
  Now every started attempt ends by the close (plus the 5-minute grace for an ordinary quiz) and is submitted from its saved answers.
- Fixed window (central exam): deadline = min(start + limit, close) exactly; a late starter is told how much time they get.
- Accommodations: extra minutes and/or a personal window end, with a reason; audited; shown with the attempts.
- Integrity advisor: plain counting of who already finished; three choices; the choice is kept.
- Make-ups: only for chosen students, counted in place of the original (never both); a set drawn from the course's questions.
- A random pool: each attempt draws N questions.
"""
from datetime import timedelta

import pytest
from sqlalchemy import select

from conftest import make_user
from app import authoring, grades, logic
from app.demo import newcourse as NC
from app.models import AuditLog, Attempt, Quiz, QuizAccommodation, User, now


def _quiz(db, limit=50, closes_in=None, fixed=False, title='Exam', week=1):
    content, errs = authoring.quiz_from_bank(NC.question_bank_xlsx())
    assert not errs
    content.update(title=title, week=week, kind='graded', time_limit_minutes=limit)
    q = Quiz(course_id=1, source='portal', key=f'week-{week:02d}/graded-{title.lower().replace(" ", "")}', week=week, kind='graded', title=title,
             content=content, content_hash='x', source_path='(portal)', locked=False, max_attempts=1, show_results='immediate',
             closes_at=(now() + closes_in) if closes_in is not None else None, fixed_window=fixed)
    db.add(q)
    db.commit()
    return q


def _start(db, login, q, who='stu'):
    s = login(who)
    s.get(f'/student/quiz/{q.id}')
    r = s.post(f'/student/quiz/{q.id}/start')
    assert r.status_code == 303, r.text[:300]
    return s, db.scalar(select(Attempt).where(Attempt.quiz_id == q.id, Attempt.user_id == db.scalar(select(User.id).where(User.username == who))))


# ---------------- the bug first ----------------

def test_late_starter_attempt_ends_at_close_and_is_finalised(db, login):
    make_user(db, 'stu')
    q = _quiz(db, limit=50, closes_in=timedelta(minutes=5))
    s, a = _start(db, login, q)
    assert abs((logic.deadline_of(a, grace=False) - q.closes_at).total_seconds()) < 1      # not 50 minutes
    assert abs((logic.deadline_of(a) - (q.closes_at + timedelta(minutes=5))).total_seconds()) < 1   # ordinary quiz: + the grace
    a.draft = {'q_q01': ['1']}
    a.started_at = now() - timedelta(minutes=20)                      # time passes beyond close + grace
    q.closes_at = now() - timedelta(minutes=6)
    db.commit()
    assert logic.finalize_all_expired(db) == 1
    db.commit()
    db.refresh(a)
    assert a.status == 'submitted' and a.auto_submitted and a.submitted_at <= q.closes_at + timedelta(seconds=1)


def test_untimed_quiz_with_a_close_is_not_lost(db, login):
    make_user(db, 'stu')
    q = _quiz(db, limit=None, closes_in=timedelta(minutes=30))
    s, a = _start(db, login, q)
    q.closes_at = now() - timedelta(minutes=10)
    db.commit()
    assert logic.time_up(a) and logic.finalize_all_expired(db) == 1


# ---------------- fixed window ----------------

def test_central_exam_late_starter_gets_the_time_left(db, login):
    make_user(db, 'stu')
    q = _quiz(db, limit=50, closes_in=timedelta(minutes=5, seconds=30), fixed=True)
    page = login('stu').get(f'/student/quiz/{q.id}').text
    assert 'You will have' in page and '5 minutes' in page and 'the quiz closes at' in page
    s, a = _start(db, login, q)
    assert logic.deadline_of(a) == q.closes_at                       # exactly the close, no grace
    assert 'data-deadline="' in s.get(f'/student/attempt/{a.id}').text


def test_central_exam_that_has_closed_cannot_be_started(db, login):
    make_user(db, 'stu')
    q = _quiz(db, limit=50, closes_in=timedelta(seconds=20), fixed=True)
    s = login('stu')
    s.get(f'/student/quiz/{q.id}')
    assert s.post(f'/student/quiz/{q.id}/start').status_code == 403


# ---------------- accommodations and the advisor ----------------

def _teacher(db, login):
    make_user(db, 'teach', role='faculty')
    t = login('teach')
    t.get('/teacher')
    return t


def test_extra_minutes_and_personal_window(db, login):
    stu = make_user(db, 'stu')
    q = _quiz(db, limit=30, closes_in=timedelta(minutes=60))
    t = _teacher(db, login)
    t.get(f'/teacher/quiz/{q.id}')
    r = t.post(f'/teacher/quiz/{q.id}/accommodation', {'student': 'stu', 'extra_minutes': '10', 'reason': 'x'})
    assert db.query(QuizAccommodation).count() == 0                  # the reason is required
    r = t.post(f'/teacher/quiz/{q.id}/accommodation', {'student': 'stu', 'extra_minutes': '10', 'reason': 'Medical certificate'})
    assert r.status_code == 303 and db.query(QuizAccommodation).one().extra_minutes == 10
    s, a = _start(db, login, q)
    assert abs((logic.deadline_of(a) - (a.started_at + timedelta(minutes=40))).total_seconds()) < 1
    assert 'Medical certificate' in t.get(f'/teacher/quiz/{q.id}').text
    assert db.scalar(select(AuditLog).where(AuditLog.action == 'quiz_accommodation'))


def test_personal_window_opens_a_closed_quiz_for_that_student(db, login):
    make_user(db, 'stu')
    make_user(db, 'other')
    q = _quiz(db, limit=30, closes_in=timedelta(minutes=-10))
    db.add(QuizAccommodation(quiz_id=q.id, user_id=db.scalar(select(User.id).where(User.username == 'stu')), until=now() + timedelta(hours=1), reason='Clash'))
    db.commit()
    s, a = _start(db, login, q)
    assert logic.can_submit(a, q)[0]
    o = login('other')
    o.get(f'/student/quiz/{q.id}')
    assert o.post(f'/student/quiz/{q.id}/start').status_code == 403


@pytest.mark.parametrize('choice, where', [('same', '#accommodations'), ('bank', '/makeup?students='), ('ai', '/teacher/ai/questions?week=1')])
def test_integrity_advisor_after_classmates_finished(db, login, choice, where):
    make_user(db, 'stu')
    make_user(db, 'done1')
    q = _quiz(db, limit=30, closes_in=timedelta(minutes=60))
    d = login('done1')
    d.get(f'/student/quiz/{q.id}')
    d.post(f'/student/quiz/{q.id}/start')
    a = db.scalar(select(Attempt).where(Attempt.quiz_id == q.id))
    d.get(f'/student/attempt/{a.id}')
    d.post(f'/student/attempt/{a.id}/submit', {'q_q01': '1'})
    t = _teacher(db, login)
    t.get(f'/teacher/quiz/{q.id}')
    page = t.post(f'/teacher/quiz/{q.id}/accommodation', {'student': 'stu', 'extra_minutes': '15', 'reason': 'Late bus'}).text
    assert '1 student has already finished this quiz' in page and 'no AI is involved' in page
    assert db.query(QuizAccommodation).count() == 0                  # nothing saved before the choice
    r = t.post(f'/teacher/quiz/{q.id}/accommodation', {'student': 'stu', 'extra_minutes': '15', 'reason': 'Late bus', 'choice': choice})
    assert where in r.headers['location'] and db.query(QuizAccommodation).one().advice == choice


# ---------------- make-ups ----------------

def test_makeup_only_for_chosen_students_and_counted_in_place_of_the_original(db, login):
    a_ = make_user(db, 'missed')
    b_ = make_user(db, 'took')
    q = _quiz(db, limit=30, closes_in=timedelta(minutes=60), title='Week 1 exam')
    t = _teacher(db, login)
    t.get(f'/teacher/quiz/{q.id}/makeup')
    r = t.post(f'/teacher/quiz/{q.id}/makeup', {'students': [str(a_.id)], 'mode': 'copy', 'title': 'Week 1 exam (make-up)'})
    assert r.status_code == 303 and r.headers['location'].startswith('/teacher/author/')
    m = db.scalar(select(Quiz).where(Quiz.replaces_id == q.id))
    assert m.audience == [a_.id] and m.locked
    m.locked = False
    db.commit()
    ma, mb = login('missed'), login('took')
    assert ma.get(f'/student/quiz/{m.id}').status_code == 200 and ma.get(f'/student/quiz/{q.id}').status_code == 404
    assert mb.get(f'/student/quiz/{m.id}').status_code == 404 and mb.get(f'/student/quiz/{q.id}').status_code == 200
    for c, quiz, u in ((ma, m, a_), (mb, q, b_)):
        c.post(f'/student/quiz/{quiz.id}/start')
        at = db.scalar(select(Attempt).where(Attempt.quiz_id == quiz.id, Attempt.user_id == u.id))
        c.get(f'/student/attempt/{at.id}')
        c.post(f'/student/attempt/{at.id}/submit', {'q_q01': '1'})
    from app import settings
    w = settings.get(db, 'weights')
    for x in w:
        if x['key'] == 'quizzes':
            x['weight'] = 10
    _, res = grades.compute(db, [db.get(User, a_.id), db.get(User, b_.id)])
    titles = lambda uid: [i[0] for i in res[uid]['cats']['quizzes']['items']]
    assert titles(a_.id) == ['Week 1 exam (make-up)'] and titles(b_.id) == ['Week 1 exam']


def test_makeup_draws_a_different_set_by_course_outcome(db, login):
    make_user(db, 'missed')
    q = _quiz(db, title='Original', week=1)
    other = _quiz(db, title='Bank source', week=2)
    for i, x in enumerate(other.content['questions']):
        x['question'] = f'Different question {i}'
    from sqlalchemy.orm.attributes import flag_modified
    flag_modified(other, 'content')
    db.commit()
    t = _teacher(db, login)
    uid = db.scalar(select(User.id).where(User.username == 'missed'))
    r = t.post(f'/teacher/quiz/{q.id}/makeup', {'students': [str(uid)], 'mode': 'bank', 'n': '3', 'co': 'CO1'})
    assert r.status_code == 303
    m = db.scalar(select(Quiz).where(Quiz.replaces_id == q.id))
    texts = [x['question'] for x in m.content['questions']]
    assert len(texts) == 3 and all(t_.startswith('Different question') for t_ in texts)
    assert all('CO1' in x['co'] for x in m.content['questions'])


# ---------------- random pool ----------------

def test_each_attempt_draws_its_own_questions(db, login):
    make_user(db, 'stu')
    q = _quiz(db, limit=30, closes_in=timedelta(minutes=60))
    t = _teacher(db, login)
    t.post(f'/teacher/quiz/{q.id}/exam', {'pool_size': '2'})
    db.refresh(q)
    assert q.pool_size == 2
    s, a = _start(db, login, q)
    assert len(a.snapshot['questions']) == 2 and a.snapshot['pool'] == '2 of 5'
    assert len(q.content['questions']) == 5


def test_fixed_window_needs_a_closing_time(db, login):
    q = _quiz(db, limit=30)
    t = _teacher(db, login)
    t.post(f'/teacher/quiz/{q.id}/exam', {'fixed_window': '1'})
    db.refresh(q)
    assert not q.fixed_window


def test_demo_central_exam(db, login):
    from app import ctx
    from app.demo import service as D
    with ctx.using(1):
        D.build(db, 'w06')
        db.commit()
    make_user(db, 'boss', role='admin')
    p = login('boss')
    p.get('/admin/demo')
    assert 'Open the central exam now' in p.get('/admin/demo').text
    r = p.post('/admin/demo/exam', follow_redirects=True)
    assert 'central exam' in r.text and '6 students have already finished' in r.text
    q = db.scalar(select(Quiz).where(Quiz.key == D.EXAM_KEY))
    assert q.fixed_window and q.pool_size == 5 and len(q.content['questions']) == 10
    assert db.query(Attempt).filter(Attempt.quiz_id == q.id, Attempt.status == 'submitted').count() == 6
    from app import itemstats
    with ctx.using(q.course_id):
        a = itemstats.analyse(db, q)
    assert a['ready'] and any(i['flags'] for i in a['items'])
    p.post('/admin/demo/exam')                                           # rebuilt, not doubled
    assert db.query(Quiz).filter(Quiz.key == D.EXAM_KEY).count() == 1
