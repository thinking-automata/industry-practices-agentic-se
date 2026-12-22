"""LMS 2.4 (Master Prompt 04): the DEMO-SE301 demonstration environment. Isolation, reset, snapshots, the clock, persona
switching security, demo mail capture and the teaching assistant's provisional marks."""
import time
from datetime import timedelta

import pytest

from conftest import Client, make_user
from app import courses as C_, ctx, mailer
from app.demo import ownership as O, service as D
from app.models import Course, DemoMail, DemoSnapshot, Notification, Submission, Task, TeamInvite, User


@pytest.fixture
def demo(db):
    with ctx.using(1):
        D.build(db, 'w06')
        db.commit()
    return D.env(db)


def presenter(login, db):
    make_user(db, 'boss', role='admin')
    return login('boss')


def switch(c, db, email):
    """Switch persona, then load the landing page (the new session has a new form token, as in a browser)."""
    u = db.query(User).filter_by(email=email).one()
    r = c.post('/demo/switch', {'uid': u.id, 'next': '/'})
    if r.status_code == 303:
        c.get(r.headers['location'])
    return r


def back(c):
    r = c.post('/demo/return')
    if r.status_code == 303:
        c.get(r.headers['location'])
    return r


def test_counts_match_the_brief_and_every_stage_builds(db, demo):
    v = D.validate(db, demo)
    want = {r[0]: r[1] for r in v['rows'] if r[1] is not None}
    got = {r[0]: r[2] for r in v['rows']}
    assert all(got[k] == want[k] for k in want), {k: (want[k], got[k]) for k in want if got[k] != want[k]}
    assert all(v['checks'].values()), v['checks']
    for st in ('w01', 'w03', 'w10', 'w12', 'done'):
        counts, _ = D.build(db, st)
        assert counts['users'] == 66 and not O.leaks(db, demo.id), st


def test_course1_untouched_by_build_reset_stage_clock_and_snapshot(db, content):
    make_user(content, 'realstudent')
    real = lambda: O.digest(O.fingerprint(db, O.real_scope(db, 1)))   # noqa: E731
    before = real()
    with ctx.using(1):
        D.build(db, 'w06')
        e = D.env(db)
        snap = D.save_snapshot(db, e, 'x', None)
        D.advance(db, e, 7)
        D.build(db, 'w10')
        D.restore_snapshot(db, e, snap)
        db.commit()
    assert real() == before and not O.leaks(db, e.id)


def test_reset_restores_counts_and_deletes_only_owned_rows(db, demo):
    c0 = O.counts(O.owned(db, demo.id))
    alex = db.query(User).filter_by(email='alex.morgan@demo.example').one()
    task = db.query(Task).filter_by(course_id=D.course(db, demo).id, category='a3').one()
    db.add(Submission(task_id=task.id, user_id=alex.id, text='extra work'))
    db.commit()
    assert O.counts(O.owned(db, demo.id))['submissions'] == c0['submissions'] + 1
    D.build(db, 'w06')
    db.commit()
    assert O.counts(O.owned(db, demo.id)) == c0
    assert db.query(User).filter(User.demo_env_id == demo.id).count() == 66


def test_snapshot_restore_and_clock(db, demo):
    c = D.course(db, demo)
    t = db.query(Task).filter_by(course_id=c.id, category='a3').one()
    due = t.due_at
    snap = D.save_snapshot(db, demo, 'Before', None)
    D.advance(db, demo, 1)
    db.commit()
    db.refresh(t)
    assert t.due_at == due - timedelta(days=1)
    D.restore_snapshot(db, demo, snap)
    db.commit()
    db.expire_all()
    t2 = db.query(Task).filter_by(course_id=c.id, category='a3').one()
    assert t2.due_at == due and db.query(DemoSnapshot).count() == 1


def test_switching_is_admin_only_demo_only_and_returns(db, demo, login):
    a = presenter(login, db)
    assert 'Demo Experience Centre' in a.get('/admin/demo').text
    real = make_user(db, 'victim')
    assert a.post('/demo/switch', {'uid': real.id}).status_code == 403                      # a real account can never be selected
    r = switch(a, db, 'alex.morgan@demo.example')
    assert r.status_code == 303 and r.headers['location'] == '/student'
    home = a.get('/student').text
    assert 'DEMO MODE' in home and 'Alex Morgan' in home
    assert a.get('/admin').status_code == 403 and a.get('/admin/people').status_code == 403   # no admin rights leak into a persona
    assert a.post('/demo/switch', {'uid': real.id}).status_code == 403
    r = back(a)
    assert r.status_code == 303 and r.headers['location'] == '/admin/demo'
    assert a.get('/admin').status_code == 200
    from app.models import AuditLog
    assert db.query(AuditLog).filter(AuditLog.action.in_(('demo_switch', 'demo_return'))).count() == 2
    s = login('victim')
    assert s.post('/demo/switch', {'uid': db.query(User).filter_by(email='alex.morgan@demo.example').one().id}).status_code == 403
    assert s.get('/admin/demo').status_code == 403


def test_persona_has_no_password_login_and_presenter_change_ends_return(db, demo, login):
    c = Client()
    c.get('/login')
    assert c.post('/login', {'username': 'alex.morgan@demo.example', 'password': '!demo-persona: no password; reached only through the Demo Centre'}).status_code == 401
    a = presenter(login, db)
    switch(a, db, 'emma.chen@demo.example')
    boss = db.query(User).filter_by(username='boss').one()
    boss.session_version += 1                                   # the admin logged out everywhere / changed password
    db.commit()
    assert a.post('/demo/return').status_code == 403            # (the token is current: the page above was loaded)


def test_demo_mail_is_captured_never_sent(db, demo, login):
    mailer.OUTBOX.clear()
    a = presenter(login, db)
    switch(a, db, 'noah.williams@demo.example')
    sofia = db.query(User).filter_by(email='sofia.ahmed@demo.example').one()
    assert 'Send a team invitation' in a.get(f'/student/team/invite?to={sofia.id}').text
    r = a.post('/student/team/invite', {'to': sofia.id, 'message': 'Join us'}, follow_redirects=True)
    assert 'in the LMS; the email is captured in the demo inbox (not sent)' in r.text and 'in the LMS and by email. They join' not in r.text
    inv = db.query(TeamInvite).filter_by(to_user_id=sofia.id, status='pending').one()
    db.refresh(inv)
    assert inv.email_status == 'captured' and not mailer.OUTBOX
    assert db.query(DemoMail).filter_by(to_user_id=sofia.id).count() == 1
    with pytest.raises(RuntimeError):
        mailer._send('x@demo.example', 's', 'reminder', title='t', text='t', path='/', course='c')


def test_ta_marks_are_provisional_until_faculty_release(db, demo, login):
    a = presenter(login, db)
    c = D.course(db, demo)
    switch(a, db, 'ta01@demo.example')
    g = a.get('/teacher/grading').text
    assert 'Tutorial A (mine)' in g and 'marks are provisional' in g
    sub = next(s for s in db.query(Submission).join(Task).filter(Task.course_id == c.id, Submission.graded_at.is_(None), Submission.prov_grade.is_(None)))
    a.post(f'/teacher/submission/{sub.id}/grade', {'grade': '7', 'feedback': 'TA note'})
    db.refresh(sub)
    assert sub.prov_grade == 7 and sub.grade is None and sub.graded_at is None
    back(a)
    switch(a, db, 'coordinator@demo.example')
    assert 'Provisional marks to approve' in a.get('/teacher/grading').text
    r = a.post(f'/teacher/submission/{sub.id}/grade', {'grade': '7', 'feedback': 'TA note'}, follow_redirects=True)
    assert 'Approved and released' in r.text
    db.refresh(sub)
    assert sub.grade == 7 and sub.graded_at is not None
    assert db.query(Notification).filter_by(user_id=sub.user_id, kind='notice').filter(Notification.key.like('grade:%')).count() == 1


def test_no_crossing_the_boundary(db, demo, login):
    real = make_user(db, 'realone')
    with pytest.raises(ValueError):
        C_.enrol(db, real, D.course(db, demo).id, 'student')
    a = presenter(login, db)
    assert 'demo.example' not in a.get('/admin/people').text
    assert not [x for x in a.get('/search.json?q=alex').json()['results'] if x['group'] == 'People']
    alex = db.query(User).filter_by(email='alex.morgan@demo.example').one()
    with pytest.raises(ValueError):
        C_.enrol(db, alex, 1, 'student')
    assert 'Demo' not in a.get('/admin').text.split('Institution overview')[1].split('</section>')[0]


def test_demo_admin_and_week_content(db, demo, login):
    a = presenter(login, db)
    r = switch(a, db, 'admin@demo.example')
    assert r.headers['location'] == '/demo/admin'
    page = a.get('/demo/admin').text
    assert 'Synthetic data' in page and '60' in page
    assert a.get('/admin').status_code == 403
    back(a)
    switch(a, db, 'alex.morgan@demo.example')
    m = a.get('/materials').text
    assert '/materials/week/6' in m
    w = a.get('/materials/week/6').text
    assert 'Software design' in w and 'Learning objectives' in w
    assert 'Software design' in a.get('/student/week/6').text


# ---------------- the course decisions of December 2026 (docs/lms-audit/decisions-2026-12.md) ----------------

from datetime import date, datetime  # noqa: E402

from test_quizzes import full_answers, unlock  # noqa: E402
from app.models import Attempt, Term, now  # noqa: E402
from app import logic, teams, forms as F, automation, policy, settings as S  # noqa: E402


def _timed(content, login, minutes_ago):
    make_user(content, 'stu')
    s = login('stu')
    q = unlock(content, 'week-01/graded')
    aid = int(s.post(f'/student/quiz/{q.id}/start').headers['location'].rsplit('/', 1)[1])
    s.get(f'/student/attempt/{aid}')
    return s, q, aid


def test_lms019_autosave_then_auto_submit_with_saved_answers(content, login):
    s, q, aid = _timed(content, login, 0)
    page = s.get(f'/student/attempt/{aid}').text
    assert 'data-save="/student/attempt/' in page and 'quiz.js' in page and 'Time left' in page
    ans = full_answers(q)
    r = s.post(f'/student/attempt/{aid}/save', ans)
    assert r.json()['saved'] is True
    a = content.get(Attempt, aid)
    a.started_at = now() - timedelta(minutes=q.content['time_limit_minutes'], seconds=31)   # the limit and the grace are over
    content.commit()
    assert s.post(f'/student/attempt/{aid}/save', {}).json()['saved'] is False                 # no saving after the time
    s.get(f'/student/attempt/{aid}')                                                           # opening it finalises it
    content.expire_all()
    a = content.get(Attempt, aid)
    assert a.status == 'submitted' and a.auto_submitted and a.score > 0 and a.submitted_at is not None


def test_lms019_submission_inside_the_30_second_grace_counts(content, login):
    s, q, aid = _timed(content, login, 0)
    a = content.get(Attempt, aid)
    a.started_at = now() - timedelta(minutes=q.content['time_limit_minutes'], seconds=10)
    content.commit()
    s.post(f'/student/attempt/{aid}/submit?auto=1', full_answers(q))
    content.expire_all()
    a = content.get(Attempt, aid)
    assert a.status == 'submitted' and a.score > 0 and a.auto_submitted and not a.over_time


def test_lms019_sweep_finalises_abandoned_attempts(content, login):
    s, q, aid = _timed(content, login, 0)
    a = content.get(Attempt, aid)
    a.started_at = now() - timedelta(minutes=q.content['time_limit_minutes'] + 5)
    content.commit()
    assert logic.finalize_all_expired(content) == 1
    content.commit()
    assert content.get(Attempt, aid).status == 'submitted'


def test_lms042_grading_window(db, content, login):
    from app.models import Course, Submission, Task
    make_user(content, 'prof', role='faculty')
    stu = make_user(content, 'stu')
    c = content.get(Course, 1)
    t = Task(course_id=1, title='Late work', category='gate1', max_points=10)
    content.add(t)
    content.flush()
    sub = Submission(task_id=t.id, user_id=stu.id, text='x')
    content.add(sub)
    term = c.term
    term.end = date.today() - timedelta(days=3)
    term.grading_until = date.today() + timedelta(days=11)
    content.commit()
    p = login('prof')
    assert 'marking until' in p.get('/teacher/grading').text
    r = p.post(f'/teacher/submission/{sub.id}/grade', {'grade': '8', 'feedback': 'ok'})
    assert r.status_code == 303
    assert p.post('/teacher/tasks', {'title': 'New'}).status_code == 403                # only marking is open
    st = login('stu')
    assert st.post(f'/student/task/{t.id}', {'text': 'more'}).status_code == 403        # students are read-only
    term.grading_until = date.today() - timedelta(days=1)
    content.commit()
    r = p.post(f'/teacher/submission/{sub.id}/grade', {'grade': '9'})
    assert r.status_code == 403 and 'Marking was open until' in r.text


def test_lms042_default_is_term_end_plus_14_days(db):
    t = Term(name='T', start=date(2027, 1, 1), end=date(2027, 4, 30))
    assert t.grading_end() == date(2027, 5, 14)
    assert t.grading_open(date(2027, 5, 14)) and not t.grading_open(date(2027, 5, 15)) and not t.grading_open(date(2027, 4, 30))


def test_teams_of_three_only_when_numbers_do_not_divide():
    assert teams.propose_split(20, 4, 5) == {5: 4}
    assert teams.propose_split(13, 4, 5) == {5: 1, 4: 2}
    assert teams.propose_split(11, 4, 5) is None
    assert teams.propose_split(11, 4, 5, smaller=5) == {4: 2, 3: 1}
    ok, text, _ = teams.feasibility(11, 4, 5, True)
    assert ok and '1 team of 3' in text and 'do not divide' in text
    assert not teams.feasibility(11, 4, 5)[0]
    assert '3' not in teams.feasibility(13, 4, 5, True)[1].split('(')[1]                  # no team of 3 when it divides


def test_friday_2359_rules_for_teams_and_reflections(db):
    from app import ctx
    from app.models import Course, FormTemplate
    c = db.get(Course, 1)
    c.term.start = date(2027, 1, 3)                     # a Sunday
    S.course_put(c, 'team_rules', {**S.course_value(c, 'team_rules'), 'deadline': None,
                                   'deadline_rule': {'week': 1, 'weekday': 4, 'time': '23:59'}})
    S.course_put(c, 'reflection_due', {'weekday': 4, 'time': '23:59'})
    db.commit()
    policy.clear()
    with ctx.using(1):
        d = teams.deadline(teams.rules(db))
        assert (d.date(), d.hour, d.minute, str(d.tzinfo)) == (date(2027, 1, 8), 23, 59, 'Asia/Dhaka')
        t = FormTemplate(course_id=1, kind='reflection', title='R', owner='individual', questions=[], weeks=[1, 2, 3])
        due = F.due_of(t, 3)
        assert (due.date(), due.hour, due.minute) == (date(2027, 1, 22), 23, 59)


def test_reminder_email_only_to_verified_addresses(db, monkeypatch):
    from app import ctx
    from app.models import Notification
    monkeypatch.setattr(automation, 'email_on', lambda: True)
    sent = []
    monkeypatch.setattr('app.jobs.enqueue', lambda *a, **k: sent.append(a[1]))
    v = make_user(db, 'verified')
    u = make_user(db, 'unverified')
    v.email_verified, u.email_verified = True, False
    v.email_prefs = u.email_prefs = {'modes': {'team': 'instant'}}          # 2.11.4: team notices are a daily digest by default
    db.commit()
    with ctx.using(1):
        automation.notify(db, v, 'team', 'k1', 'Join a team')
        automation.notify(db, u, 'team', 'k1', 'Join a team')
    db.commit()
    chans = {n.user_id: n.channel for n in db.query(Notification).filter_by(key='k1')}
    assert chans == {v.id: 'email', u.id: 'inapp'} and sent == [v.email]


# ---------------- QA04 fixes ----------------

def test_qa04_persona_cannot_get_a_password_or_drive_the_centre(db, demo, login):
    a = presenter(login, db)
    switch(a, db, 'coordinator@demo.example')
    ethan = db.query(User).filter_by(email='ethan.lee@demo.example').one()
    assert a.post(f'/teacher/student/{ethan.id}/reset-password').status_code == 403          # D1
    for url, data in (('/admin/demo/build', {'stage': 'w06', 'confirm': '1'}), ('/admin/demo/clock', {'action': 'day'}),
                      ('/admin/demo/snapshot', {'name': 'x'})):
        assert a.post(url, data).status_code == 403, url                                     # D4, D5
    assert a.get('/admin/demo/validate').status_code == 403
    assert back(a).status_code == 303 and a.get('/admin/demo/validate').status_code == 200


def test_qa04_ta_reflection_feedback_is_a_draft_until_faculty_release(db, demo, login):
    from app.models import FormResponse, Notification
    a = presenter(login, db)
    c = D.course(db, demo)
    r = db.query(FormResponse).filter(FormResponse.course_id == c.id, FormResponse.status == 'submitted',
                                      FormResponse.user_id.is_not(None), FormResponse.feedback.is_(None)).first()
    switch(a, db, 'ta01@demo.example')
    a.get(f'/teacher/forms/response/{r.id}')
    assert a.post(f'/teacher/forms/response/{r.id}/feedback', {'feedback': 'Good', 'release': '1'}).status_code == 303   # D2
    db.refresh(r)
    assert r.feedback == 'Good' and not r.feedback_released
    back(a)
    switch(a, db, 'coordinator@demo.example')
    a.get(f'/teacher/forms/response/{r.id}')
    a.post(f'/teacher/forms/response/{r.id}/feedback', {'feedback': 'Good', 'release': '1'})
    db.refresh(r)
    assert r.feedback_released and db.query(Notification).filter_by(user_id=r.user_id, key=f'form-feedback:{r.id}').count() == 1


def test_qa04_persona_inbox_shows_only_own_mail(db, demo, login):
    a = presenter(login, db)
    switch(a, db, 'emma.chen@demo.example')
    page = a.get('/demo/inbox').text
    assert 'Olivia' not in page.split('<main')[1].split('</main>')[0] or 'invitation' not in page.lower()
