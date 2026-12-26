"""2.19.0: conditional release (AND of done / minimum score / date / team) and late-penalty rules with waivers."""
from datetime import timedelta

from sqlalchemy import select

from conftest import make_user
from app import logic, release
from app.models import AuditLog, ReleaseRule, Submission, Task, User, now
from test_v2170 import _quiz


def _teacher(db, login):
    make_user(db, 'teach', role='faculty')
    t = login('teach')
    t.get('/teacher/release')
    return t


def test_quiz_opens_after_an_assignment_is_submitted(db, login):
    make_user(db, 'stu', team='red')
    a = Task(course_id=1, title='Read the case study', week=1)
    db.add(a)
    db.commit()
    q = _quiz(db, limit=30, closes_in=timedelta(hours=2))
    t = _teacher(db, login)
    r = t.post('/teacher/release', {'item': f'quiz:{q.id}', 'type_0': 'done', 'target_0': f'task:{a.id}'})
    assert r.status_code == 303 and db.query(ReleaseRule).count() == 1
    s = login('stu')
    page = s.get(f'/student/quiz/{q.id}').text
    assert 'Opens after you submit' in page and 'Read the case study' in page
    assert s.post(f'/student/quiz/{q.id}/start').status_code == 403
    week = s.get('/student/week/1').text
    assert 'Opens after you submit' in week                          # shown, not hidden
    s.get(f'/student/task/{a.id}')
    s.post(f'/student/task/{a.id}', {'text': 'done'})
    assert 'Start the quiz' in s.get(f'/student/quiz/{q.id}').text
    page = t.get('/teacher/release').text
    assert '1 of 1' in page and 'completed' in page


def test_minimum_score_date_and_team_combine_with_and(db, login):
    stu = make_user(db, 'stu', team='red')
    q = _quiz(db, limit=30, closes_in=timedelta(hours=2), title='Gate quiz')
    b = Task(course_id=1, title='Extension task', week=1)
    db.add(b)
    db.commit()
    rule = ReleaseRule(course_id=1, item_kind='task', item_id=b.id, conditions=[
        {'type': 'score', 'kind': 'quiz', 'id': q.id, 'min': 50}, {'type': 'date', 'at': (now() - timedelta(hours=1)).isoformat()},
        {'type': 'team', 'team': 'red'}])
    db.add(rule)
    db.commit()
    u = db.get(User, stu.id)
    why = release.unmet(db, u, rule)
    assert len(why) == 1 and 'at least 50%' in why[0]
    rule.conditions[2] = {'type': 'team', 'team': 'blue'}
    assert any('blue only' in w for w in release.unmet(db, u, rule))
    rule.conditions[1] = {'type': 'date', 'at': (now() + timedelta(days=2)).isoformat()}
    assert any(w.startswith('Opens on') for w in release.unmet(db, u, rule))


def test_week_and_form_can_be_gated_and_staff_are_never_blocked(db, login):
    make_user(db, 'stu')
    db.add(ReleaseRule(course_id=1, item_kind='week', item_id=2, conditions=[{'type': 'date', 'at': (now() + timedelta(days=1)).isoformat()}]))
    db.commit()
    assert 'Not open for you yet' in login('stu').get('/student/week/2').text
    t = _teacher(db, login)
    assert release.check(db, db.scalar(select(User).where(User.username == 'teach')), 'week', 2) == []


def test_rule_validation(db, login):
    t = _teacher(db, login)
    t.post('/teacher/release', {'item': 'week:1', 'type_0': 'score', 'target_0': 'task:999', 'min_0': '50'})
    t.post('/teacher/release', {'item': 'week:1'})
    assert db.query(ReleaseRule).count() == 0


# ---------------- late penalties ----------------

def _late_sub(db, user, task, hours_late):
    s = Submission(task_id=task.id, user_id=user.id, text='x', submitted_at=task.due_at + timedelta(hours=hours_late), is_late=hours_late > 0, grade=10)
    db.add(s)
    db.commit()
    return s


def test_per_day_penalty_capped_then_not_accepted(db, login):
    stu = make_user(db, 'stu')
    t = Task(course_id=1, title='Charter', max_points=10, due_at=now() - timedelta(days=2, hours=1), late_policy='daily', late_penalty=10, late_max_days=3)
    db.add(t)
    db.commit()
    s = _late_sub(db, stu, t, 30)                                    # 30 hours late = 2 started days
    assert logic.days_late(t, s) == 2 and logic.late_pct(s) == 20 and logic.effective_grade(s) == 8
    s.submitted_at = t.due_at + timedelta(days=5)
    assert logic.late_pct(s) == 30                                   # capped at 3 days
    assert logic.submission_blocked(t, None, t.due_at + timedelta(days=3, hours=1))
    assert logic.submission_blocked(t, None, t.due_at + timedelta(days=2)) is None
    assert 'minus 10% for each day late, up to 3 days' in logic.late_rule_text(t)


def test_student_sees_the_rule_before_and_the_penalty_after(db, login):
    stu = make_user(db, 'stu')
    t = Task(course_id=1, title='Charter', max_points=10, due_at=now() + timedelta(days=1), late_policy='daily', late_penalty=10, late_max_days=3)
    db.add(t)
    db.commit()
    page = login('stu').get(f'/student/task/{t.id}').text
    assert 'minus 10% for each day late' in page
    t.due_at = now() - timedelta(hours=26)
    db.commit()
    s = _late_sub(db, stu, t, 25)
    s.graded_at = now()
    db.commit()
    page = login('stu').get(f'/student/task/{t.id}').text
    assert '20% late penalty' in page and '2 day(s) late' in page


def test_flat_penalty_still_works_and_waiver_is_audited(db, login):
    stu = make_user(db, 'stu')
    t = Task(course_id=1, title='Report', max_points=10, due_at=now() - timedelta(days=1), late_policy='penalty', late_penalty=20)
    db.add(t)
    db.commit()
    s = _late_sub(db, stu, t, 5)
    assert logic.effective_grade(s) == 8
    te = make_user(db, 'teach', role='faculty')
    c = login('teach')
    c.get(f'/teacher/submission/{s.id}')
    c.post(f'/teacher/submission/{s.id}/late-waiver', {'reason': 'x'})
    db.refresh(s)
    assert s.late_waiver is None                                     # reason required
    c.post(f'/teacher/submission/{s.id}/late-waiver', {'reason': 'Hospital admission'})
    db.refresh(s)
    assert s.late_waiver == 'Hospital admission' and logic.effective_grade(s) == 10
    assert db.scalar(select(AuditLog).where(AuditLog.action == 'late_waiver'))


def test_revision_due_date_counts_for_lateness(db, login):
    stu = make_user(db, 'stu')
    t = Task(course_id=1, title='Essay', max_points=10, due_at=now() - timedelta(days=10), late_policy='daily', late_penalty=10, late_max_days=3)
    db.add(t)
    db.commit()
    s = Submission(task_id=t.id, user_id=stu.id, text='v2', submitted_at=now(), is_late=True, grade=10, revision_due_at=now() - timedelta(hours=2))
    db.add(s)
    db.commit()
    assert logic.days_late(t, s) == 1 and logic.late_pct(s) == 10   # measured from the revision due date, not the first one


def test_demo_rules(db, login):
    from app import ctx
    from app.demo import service as D
    with ctx.using(1):
        D.build(db, 'w06')
        db.commit()
    make_user(db, 'boss', role='admin')
    p = login('boss')
    p.get('/admin/demo')
    r = p.post('/admin/demo/rules', follow_redirects=True)
    assert 'opens after' in r.text and db.query(ReleaseRule).count() == 2
    p.post('/admin/demo/rules')
    assert db.query(ReleaseRule).count() == 2
