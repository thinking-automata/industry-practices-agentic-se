"""2.18.0: item analysis (difficulty, upper-lower discrimination, option counts, flags) and selective regrade."""
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm.attributes import flag_modified

from conftest import make_user
from app import itemstats
from app.models import AuditLog, Attempt, Notification, User, now
from test_v2170 import _quiz


def _take(db, login, q, who, form):
    s = login(who)
    s.get(f'/student/quiz/{q.id}')
    s.post(f'/student/quiz/{q.id}/start')
    a = db.scalar(select(Attempt).where(Attempt.quiz_id == q.id, Attempt.user_id == db.scalar(select(User.id).where(User.username == who))))
    s.get(f'/student/attempt/{a.id}')
    s.post(f'/student/attempt/{a.id}/submit', form)
    return a


def _class(db, login, q):
    # q01 single (answer index 1), q02 multiple, q03 true/false (true), q04 ordering, q05 short answer
    full = {'q_q01': '1', 'q_q02': ['0', '1', '2'], 'q_q03': 'true', 'q_q05': 'work breakdown structure'}
    for i, form in enumerate([full, full, dict(full, q_q01='0'), {'q_q01': '0', 'q_q03': 'false'}, {'q_q01': '2', 'q_q03': 'false'}, {'q_q03': 'true'}]):
        make_user(db, f's{i}')
        _take(db, login, q, f's{i}', form)
    db.expire_all()                                                # the test session read the attempts before they were submitted


def test_item_analysis_needs_three_attempts(db, login):
    q = _quiz(db, limit=None, closes_in=timedelta(hours=2))
    make_user(db, 's0')
    _take(db, login, q, 's0', {'q_q01': '1'})
    assert not itemstats.analyse(db, q)['ready']


def test_difficulty_discrimination_options_and_flags(db, login):
    q = _quiz(db, limit=None, closes_in=timedelta(hours=2))
    _class(db, login, q)
    a = itemstats.analyse(db, q)
    assert a['ready'] and a['n'] == 6
    it = {x['q']['id']: x for x in a['items']}
    assert it['q01']['difficulty'] == 33 and it['q01']['discrimination'] == 1.0
    opts = it['q01']['options']
    assert [o['n'] for o in opts] == [2, 2, 1, 1] and opts[1]['correct'] and opts[3]['label'] == '(no answer)'
    assert it['q03']['difficulty'] == 67 and [o['n'] for o in it['q03']['options']] == [4, 2]
    assert 'too hard' in it['q04']['flags']                        # nobody ordered it
    make_user(db, 'teach', role='faculty')
    page = login('teach').get(f'/teacher/quiz/{q.id}/items').text
    assert 'upper-lower index' in page and 'too hard' in page and 'Mark this question again' in page


def test_selective_regrade_fixes_one_question_and_tells_students(db, login):
    q = _quiz(db, limit=None, closes_in=timedelta(hours=2))
    _class(db, login, q)
    before = {a.user_id: a.score for a in db.scalars(select(Attempt).where(Attempt.quiz_id == q.id))}
    q.content['questions'][0]['answer'] = 0                        # the key was wrong: option 0 is right
    flag_modified(q, 'content')
    db.commit()
    make_user(db, 'teach', role='faculty')
    t = login('teach')
    t.get(f'/teacher/quiz/{q.id}/items')
    r = t.post(f'/teacher/quiz/{q.id}/regrade/q01', follow_redirects=True)
    assert 'Question q01 marked again in 6 attempt(s)' in r.text
    db.expire_all()
    after = {a.user_id: a.score for a in db.scalars(select(Attempt).where(Attempt.quiz_id == q.id))}
    changed = [u for u in before if before[u] != after[u]]
    assert len(changed) == 4                                       # two lose the point, two gain it (one other wrong, one blank)
    log = db.scalar(select(AuditLog).where(AuditLog.action == 'quiz_regrade'))
    assert log is not None
    notes = db.query(Notification).filter(Notification.kind == 'quiz_regrade').count()
    assert notes == 4                                              # show_results is immediate: each changed student is told once
    a0 = db.scalar(select(Attempt).where(Attempt.quiz_id == q.id).order_by(Attempt.id))
    assert a0.snapshot['questions'][0]['answer'] == 0


def test_regrade_keeps_a_teacher_override(db, login):
    q = _quiz(db, limit=None, closes_in=timedelta(hours=2))
    _class(db, login, q)
    a = db.scalar(select(Attempt).where(Attempt.quiz_id == q.id).order_by(Attempt.id))
    ans = next(x for x in a.answers if x.question_id == 'q01')
    ans.manual_points = 0.5
    db.commit()
    res = itemstats.regrade(db, q, 'q01')
    assert res['kept_manual'] == 1 and ans.points == 0.5


# ---------------- course-wide accommodation ----------------

def _cm(db, username):
    from app.models import CourseMember
    uid = db.scalar(select(User.id).where(User.username == username))
    return db.scalar(select(CourseMember).where(CourseMember.course_id == 1, CourseMember.user_id == uid, CourseMember.role == 'student'))


def test_course_accommodation_multiplies_time_and_extends_the_window(db, login):
    from app import logic
    stu = make_user(db, 'rafi')
    make_user(db, 'teach', role='faculty')
    t = login('teach')
    t.get(f'/teacher/student/{stu.id}')
    t.post(f'/teacher/student/{stu.id}/accommodation', {'multiplier': '1.5', 'extra': '0', 'reason': 'x'})
    assert _cm(db, 'rafi').exam_multiplier is None                  # reason required
    r = t.post(f'/teacher/student/{stu.id}/accommodation', {'multiplier': '1.5', 'extra': '0', 'reason': 'Disability support plan'})
    assert r.status_code == 303
    db.expire_all()
    assert _cm(db, 'rafi').exam_multiplier == 1.5
    q = _quiz(db, limit=50, closes_in=timedelta(minutes=50), fixed=True)
    from test_v2170 import _start
    page = login('rafi').get(f'/student/quiz/{q.id}').text
    assert '74 minutes' in page or '75 minutes' in page               # ×1.5 of 50, and the window is extended to match
    s, a = _start(db, login, q, 'rafi')
    assert abs((logic.deadline_of(a) - (a.started_at + timedelta(minutes=75))).total_seconds()) < 2
    assert db.scalar(select(AuditLog).where(AuditLog.action == 'course_accommodation'))
    assert 'course: ×1.5' in t.get(f'/teacher/quiz/{q.id}').text


def test_course_accommodation_applies_to_an_attempt_in_progress(db, login):
    from app import logic
    stu = make_user(db, 'rafi')
    q = _quiz(db, limit=30, closes_in=timedelta(hours=2))
    from test_v2170 import _start
    s, a = _start(db, login, q, 'rafi')
    assert abs((logic.deadline_of(a) - (a.started_at + timedelta(minutes=30))).total_seconds()) < 2
    m = _cm(db, 'rafi')
    m.exam_multiplier, m.exam_reason = 2.0, 'Granted during the exam'
    db.commit()
    db.expire_all()
    a = db.get(Attempt, a.id)
    a.__dict__.pop('_acc', None)                                   # a new request reads the accommodation afresh
    assert abs((logic.deadline_of(a) - (a.started_at + timedelta(minutes=60))).total_seconds()) < 2


def test_per_quiz_grant_adds_on_top_and_later_window_wins(db, login):
    from app import logic
    from app.models import QuizAccommodation
    stu = make_user(db, 'rafi')
    m = _cm(db, 'rafi')
    m.exam_extra_minutes, m.exam_reason = 10, 'Support plan'
    q = _quiz(db, limit=30, closes_in=timedelta(minutes=30), fixed=True)
    db.add(QuizAccommodation(quiz_id=q.id, user_id=stu.id, extra_minutes=5, reason='Late bus'))
    db.commit()
    acc, cacc = logic.accommodation(db, q.id, stu.id), logic.course_accommodation(db, 1, stu.id)
    eff, end = logic.timing(q, 30, acc, cacc)
    assert eff == 45 and abs((end - (q.closes_at + timedelta(minutes=10))).total_seconds()) < 1
