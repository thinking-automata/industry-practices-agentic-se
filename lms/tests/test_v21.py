"""LMS 2.1 (audit): voiding attempts, join codes by role, course isolation fixes, LMS-native teams and discussions,
one navigation, one source of course dates. Synthetic accounts only."""
import re
from datetime import timedelta

import pytest

from app import courses, policy
from app.models import Attempt, AuditLog, Course, CourseMember, Post, Quiz, TeamInvite, Thread, User, now
from conftest import PASSWORD, make_user
from test_quizzes import full_answers, quiz, unlock
from test_v20 import add_course, enrol


def take(content, s, key='week-01/graded'):
    """The student starts and submits the graded quiz; returns the attempt id."""
    q = quiz(content, key)
    r = s.post(f'/student/quiz/{q.id}/start')
    aid = int(r.headers['location'].rsplit('/', 1)[1])
    s.get(f'/student/attempt/{aid}')
    s.post(f'/student/attempt/{aid}/submit', full_answers(q))
    return aid


def flashes(r):
    return ' '.join(re.findall(r'class="flash \w+">(.*?)</div>', r.text))


def att(db, aid):
    db.expire_all()
    return db.get(Attempt, aid)


# ---------------- ISSUE 5: void a quiz attempt ----------------

@pytest.fixture
def voidable(content, login):
    unlock(content, 'week-01/graded')
    make_user(content, 'stu')
    make_user(content, 'teach', role='faculty')
    s, t = login('stu'), login('teach')
    aid = take(content, s)
    return content, s, t, aid


def test_void_needs_reason_and_confirmation_then_keeps_the_record(voidable):
    db, s, t, aid = voidable
    t.get(f'/teacher/attempt/{aid}')
    r = t.post(f'/teacher/attempt/{aid}/void', {'reason': 'x', 'confirm': '1'}, follow_redirects=True)
    assert 'reason' in flashes(r) and att(db, aid).status == 'submitted'
    r = t.post(f'/teacher/attempt/{aid}/void', {'reason': 'Took it on a friend laptop'}, follow_redirects=True)
    assert 'I understand' in flashes(r) and att(db, aid).status == 'submitted'
    r = t.post(f'/teacher/attempt/{aid}/void', {'reason': 'Took it on a friend laptop', 'confirm': '1'}, follow_redirects=True)
    a = att(db, aid)
    assert a.status == 'voided' and a.void_prev_status == 'submitted' and a.voided_by and a.voided_at
    assert a.answers and a.void_reason == 'Took it on a friend laptop'                 # nothing deleted
    assert 'voided' in flashes(r) and 'may start a new attempt' in flashes(r)
    log = db.query(AuditLog).filter_by(action='attempt_void').one()
    assert log.detail['reason'] == 'Took it on a friend laptop' and log.detail['before'] == 'submitted'
    assert 'Voided' in t.get(f'/teacher/attempt/{aid}').text                           # refresh: the state persists


def test_void_twice_is_safe(voidable):
    db, s, t, aid = voidable
    t.get(f'/teacher/attempt/{aid}')
    t.post(f'/teacher/attempt/{aid}/void', {'reason': 'first reason', 'confirm': '1'})
    r = t.post(f'/teacher/attempt/{aid}/void', {'reason': 'second reason', 'confirm': '1'}, follow_redirects=True)
    assert 'already voided' in flashes(r)
    assert att(db, aid).void_reason == 'first reason'
    assert db.query(AuditLog).filter_by(action='attempt_void').count() == 1


def test_student_sees_voided_not_the_note_and_may_try_again(voidable):
    db, s, t, aid = voidable
    t.get(f'/teacher/attempt/{aid}')
    t.post(f'/teacher/attempt/{aid}/void', {'reason': 'suspected copying from a classmate', 'confirm': '1'})
    page = s.get(f'/student/attempt/{aid}').text
    assert 'Voided' in page and 'suspected copying' not in page and 'does not count toward your grade' in page
    q = quiz(db, 'week-01/graded')
    qp = s.get(f'/student/quiz/{q.id}').text
    assert 'Voided' in qp and 'Start the quiz' in qp                                    # max_attempts 1, the void gave it back
    assert s.post(f'/student/quiz/{q.id}/start').status_code == 303


def test_void_rules_are_configurable(voidable):
    db, s, t, aid = voidable
    t.get('/teacher/course')
    t.post('/teacher/course/attempts', {'void_excluded_from_grade': '1', 'void_counts_toward_limit': '1', 'void_reason_required': '1',
                                        'student_sees_void_note': '1'})
    policy.clear()
    t.get(f'/teacher/attempt/{aid}')
    t.post(f'/teacher/attempt/{aid}/void', {'reason': 'Network failure', 'confirm': '1'})
    q = quiz(db, 'week-01/graded')
    assert s.post(f'/student/quiz/{q.id}/start').status_code == 403                    # the void still used the one attempt
    assert 'Network failure' in s.get(f'/student/attempt/{aid}').text                   # note shown by choice
    assert db.query(AuditLog).filter_by(action='attempt_rules').count() == 1


def test_void_and_grades_best_attempt_recalculated(content, login):
    unlock(content, 'week-01/graded', max_attempts=2)
    stu = make_user(content, 'stu')
    make_user(content, 'teach', role='faculty')
    s, t = login('stu'), login('teach')
    q = quiz(content, 'week-01/graded')
    a1 = take(content, s)
    a2 = take(content, s)
    content.expire_all()
    first, second = content.get(Attempt, a1), content.get(Attempt, a2)
    first.score, second.score = 1, second.max_score                    # make attempt 2 the best (synthetic marks)
    for a in (first, second):
        a.needs_grading = False
    content.commit()
    content.expire_all()
    assert [(a.status, a.needs_grading, a.percent) for a in content.query(Attempt).order_by(Attempt.id)] == \
        [('submitted', False, content.get(Attempt, a1).percent), ('submitted', False, 100)]
    from app import ctx, grades
    with ctx.using(1):
        items = grades.compute(content, [stu])[1][stu.id]['cats']['quizzes']['items']
        assert [i for i in items if i[0] == q.title][0][1] == 100, items
    t.get(f'/teacher/attempt/{a2}')
    t.post(f'/teacher/attempt/{a2}/void', {'reason': 'Highest attempt voided', 'confirm': '1'})
    content.expire_all()
    with ctx.using(1):
        pct = [i for i in grades.compute(content, [content.get(User, stu.id)])[1][stu.id]['cats']['quizzes']['items'] if i[0] == q.title][0][1]
    assert pct == content.get(Attempt, a1).percent                       # the remaining attempt counts now
    csv = t.get('/teacher/grades.csv').text
    assert f',{content.get(Attempt, a1).percent}' in csv
    t.post(f'/teacher/attempt/{a2}/restore')
    assert att(content, a2).status == 'submitted'
    assert content.query(AuditLog).filter_by(action='attempt_restore').count() == 1


def test_void_in_progress_attempt_and_who_may_void(content, login):
    unlock(content, 'week-01/graded')
    make_user(content, 'stu')
    make_user(content, 'teach', role='faculty')
    make_user(content, 'helper', role='ta')
    s = login('stu')
    q = quiz(content, 'week-01/graded')
    aid = int(s.post(f'/student/quiz/{q.id}/start').headers['location'].rsplit('/', 1)[1])
    assert s.post(f'/teacher/attempt/{aid}/void', {'reason': 'student tries', 'confirm': '1'}).status_code == 403
    ta = login('helper')
    ta.get(f'/teacher/attempt/{aid}')
    assert 'Void this attempt' not in ta.get(f'/teacher/attempt/{aid}').text           # UI and backend agree
    assert ta.post(f'/teacher/attempt/{aid}/void', {'reason': 'TA tries it', 'confirm': '1'}).status_code == 403
    # a faculty member of ANOTHER course cannot void it
    c2 = add_course(content, 'OTHER-1')
    make_user(content, 'other', role='student')
    content.query(CourseMember).filter_by(user_id=content.query(User).filter_by(username='other').one().id).delete()
    enrol(content, 'other', c2.id, 'faculty')
    o = login('other')
    assert o.post(f'/teacher/attempt/{aid}/void', {'reason': 'not my course', 'confirm': '1'}).status_code == 403
    t = login('teach')
    t.get(f'/teacher/attempt/{aid}')
    t.post(f'/teacher/attempt/{aid}/void', {'reason': 'stuck attempt', 'confirm': '1'})
    a = att(content, aid)
    assert a.status == 'voided' and a.void_prev_status == 'in_progress'
    assert s.post(f'/student/attempt/{aid}/submit', full_answers(q)).status_code == 403   # cannot submit a voided attempt
    assert s.post(f'/student/quiz/{q.id}/start').status_code == 303                       # and may start again


def test_void_in_past_course_is_refused(content, login):
    unlock(content, 'week-01/graded')
    make_user(content, 'stu')
    make_user(content, 'teach', role='faculty')
    s, t = login('stu'), login('teach')
    aid = take(content, s)
    c = content.get(Course, 1)
    c.status = 'archived'
    content.commit()
    assert t.post(f'/teacher/attempt/{aid}/void', {'reason': 'too late now', 'confirm': '1'}).status_code == 403
    assert att(content, aid).status == 'submitted'


# ---------------- ISSUE 4: join codes are for students ----------------

def test_join_code_only_for_students(db, login):
    make_user(db, 'admin1', role='admin', roles=['admin'])
    make_user(db, 'teach', role='faculty')
    make_user(db, 'stu')
    newbie = User(username='newbie', email='newbie@example.edu', full_name='New', password_hash=__import__('app.security', fromlist=['x']).hash_password(PASSWORD),
                  must_change_password=False, roles=['student'])
    db.add(newbie)
    db.commit()
    c2 = add_course(db, 'JOIN-2')
    for who in ('admin1', 'teach'):
        c = login(who)
        assert 'Join a course' not in c.get('/courses').text
        assert c.post('/courses/join', {'code': c2.join_code}).status_code == 403
    assert 'Join a course' in login('stu').get('/courses').text
    n = login('newbie')
    assert 'Join a course' in n.get('/courses').text
    assert n.post('/courses/join', {'code': c2.join_code}).status_code == 303
    # a teacher who is also a student elsewhere sees the form but cannot join a course they teach
    enrol(db, 'teach', c2.id, 'student')
    t = login('teach')
    assert 'Join a course' in t.get('/courses').text
    assert t.post('/courses/join', {'code': db.get(Course, 1).join_code}).status_code == 403


# ---------------- course isolation (audit A1, A2, A4, A6) ----------------

def test_grading_queue_is_per_course(content, login):
    unlock(content, 'week-01/graded')
    make_user(content, 'stu')
    s = login('stu')
    take(content, s)
    content.query(Attempt).update({'needs_grading': True})
    content.commit()
    c2 = add_course(content, 'ISO-2')
    make_user(content, 'other', role='student')
    content.query(CourseMember).filter_by(user_id=content.query(User).filter_by(username='other').one().id).delete()
    enrol(content, 'other', c2.id, 'faculty')
    o = login('other')
    page = o.get('/teacher/grading').text
    assert '/teacher/attempt/' not in page                                             # course 1's script is not listed in ISO-2
    assert '<b>1</b> quiz script' not in o.get('/teacher').text


def test_teacher_cannot_take_over_an_admin_account(db, login):
    admin = make_user(db, 'boss', role='admin', roles=['admin'])
    make_user(db, 'teach', role='faculty')
    t = login('teach')
    t.get('/teacher/students')
    t.post('/teacher/students/add', {'student_id': 'S-1', 'full_name': 'Boss', 'email': admin.email, 'username': admin.email})
    assert t.post(f'/teacher/student/{admin.id}/reset-password').status_code == 403
    r = t.post(f'/teacher/student/{admin.id}/edit', {'full_name': 'Boss', 'email': 'teacher-owned@example.edu'}, follow_redirects=True)
    db.expire_all()
    assert db.get(User, admin.id).email == admin.email and 'only an admin' in flashes(r)


def test_faculty_in_a_and_ta_in_b_has_no_faculty_powers_in_b(content, login):
    c2 = add_course(content, 'MIX-2')
    make_user(content, 'mix', role='faculty')           # faculty in course 1
    enrol(content, 'mix', c2.id, 'ta')
    content.add(Quiz(course_id=c2.id, source='portal', key='week-01/graded', week=1, kind='graded', title='B quiz',
                     content={'questions': []}, content_hash='x', source_path='-'))
    content.commit()
    qb = content.query(Quiz).filter_by(course_id=c2.id).one()
    m = login('mix')
    m.get('/teacher')
    assert m.post(f'/teacher/quiz/{qb.id}/release', {'level': 'full'}).status_code == 403
    assert m.post(f'/teacher/quiz/{qb.id}/unlock').status_code == 403


def test_signup_approval_only_in_own_course(db, login):
    c2 = add_course(db, 'APP-2')
    p = make_user(db, 'pending1')
    db.query(CourseMember).filter_by(user_id=p.id).delete()
    courses.enrol(db, db.get(User, p.id), c2.id, 'student')
    u = db.get(User, p.id)
    u.approval, u.email_verified = 'pending', True
    db.commit()
    make_user(db, 'teach', role='faculty')               # faculty of course 1 only
    t = login('teach')
    t.get('/teacher/students')
    assert t.post(f'/teacher/student/{p.id}/reject').status_code == 404
    assert db.get(User, p.id) is not None


def test_reseal_hides_scheduled_release_and_answer_key_waits_for_last_attempt(content, login):
    q = unlock(content, 'week-01/graded', max_attempts=2, show_results='immediate')
    make_user(content, 'stu')
    s = login('stu')
    aid = take(content, s)
    page = s.get(f'/student/attempt/{aid}').text
    assert 'are not released' in page or 'Key' not in page                              # no answer key while attempt 2 is left
    make_user(content, 'teach', role='faculty')
    t = login('teach')
    q = quiz(content, 'week-01/graded')
    q.release_at = now() - timedelta(hours=1)
    content.commit()
    t.get(f'/teacher/quiz/{q.id}')
    t.post(f'/teacher/quiz/{q.id}/reseal', {'reason': 'question leaked'})
    q = quiz(content, 'week-01/graded')
    assert q.release_at is None and q.show_results == 'after_release'


# ---------------- ISSUE 6: teams in the LMS ----------------

@pytest.fixture
def klass(db, login):
    for n in ('ana', 'ben', 'cai', 'dia'):
        make_user(db, n)
    make_user(db, 'teach', role='faculty')
    return db


def test_students_form_a_team_in_the_lms(klass, login):
    db = klass
    a, b, c = login('ana'), login('ben'), login('cai')
    a.get('/student/team')
    r = a.post('/student/team/create', {'name': 'Team Rocket'}, follow_redirects=True)
    assert 'created' in flashes(r)
    ben = db.query(User).filter_by(username='ben').one()
    a.post('/student/team/invite', {'to': ben.id})
    inv = db.query(TeamInvite).one()
    assert 'Team Rocket' in b.get('/student').text                                     # the invitation is on Home
    assert c.post(f'/student/team/answer/{inv.id}', {'accept': '1'}, follow_redirects=True).status_code == 200
    db.expire_all()
    assert db.get(TeamInvite, inv.id).status == 'pending'                              # someone else's invitation: refused
    b.post(f'/student/team/answer/{inv.id}', {'accept': '1'})
    db.expire_all()
    from app import ctx, teams
    with ctx.using(1):
        assert [u.username for u in teams.members(db, 'Team Rocket')] == ['ana', 'ben']
    # cai asks to join; ben accepts
    c.post('/student/team/request', {'team': 'Team Rocket'})
    req = db.query(TeamInvite).filter_by(kind='request').one()
    b.post(f'/student/team/answer/{req.id}', {'accept': '1'})
    with ctx.using(1):
        db.expire_all()
        assert len(teams.members(db, 'Team Rocket')) == 3
    assert db.query(AuditLog).filter(AuditLog.action.like('team_%')).count() >= 4
    # the teacher sees it, and no GitHub step was needed
    t = login('teach')
    page = t.get('/teacher/teams').text
    assert 'Team Rocket' in page and 'Dia' in page                                      # dia has no team yet
    assert 'github' not in login('dia').get('/student/team').text.lower()


def test_team_limits_lock_and_teacher_override(klass, login):
    db = klass
    t = login('teach')
    t.get('/teacher/teams')
    t.post('/teacher/teams/rules', {'self_formation': '1', 'min_size': '1', 'max_size': '2', 'deadline': '', 'mode': 'invite',
                                    'allow_create': '1', 'allow_invite': '1'})
    policy.clear()
    a, b, c = login('ana'), login('ben'), login('cai')
    a.post('/student/team/create', {'name': 'Pair'})
    ids = {u.username: u.id for u in db.query(User)}
    a.post('/student/team/invite', {'to': ids['ben']})
    r = a.post('/student/team/invite', {'to': ids['cai']}, follow_redirects=True)
    assert 'more than 2' in flashes(r)
    # lock: students can no longer change anything, the teacher still can
    t.post('/teacher/teams/rules', {'self_formation': '1', 'min_size': '1', 'max_size': '2', 'locked': '1', 'mode': 'invite',
                                    'allow_create': '1', 'allow_invite': '1'})
    policy.clear()
    r = a.post('/student/team/leave', {'confirm': '1'}, follow_redirects=True)
    assert 'locked' in flashes(r)
    b.get('/student/team')
    db.expire_all()
    assert db.query(TeamInvite).filter_by(status='pending').count() == 0              # open invitations expire
    t.post('/teacher/teams/assign', {'student': ids['cai'], 'team': 'Pair'})
    from app import ctx, teams
    db.expire_all()
    with ctx.using(1):
        assert teams.team_of(db, ids['cai']) == 'Pair'


def test_cannot_invite_someone_from_another_course(klass, login):
    db = klass
    c2 = add_course(db, 'TEAM-2')
    outsider = make_user(db, 'outsider')
    db.query(CourseMember).filter_by(user_id=outsider.id).delete()
    courses.enrol(db, db.get(User, outsider.id), c2.id, 'student')
    db.commit()
    a = login('ana')
    a.post('/student/team/create', {'name': 'Solo'})
    r = a.post('/student/team/invite', {'to': outsider.id}, follow_redirects=True)
    assert 'only classmates' in flashes(r)


# ---------------- ISSUE 6: discussions in the LMS ----------------

def test_question_answered_by_teacher_and_team_only_privacy(klass, login):
    db = klass
    a, b, c, t = login('ana'), login('ben'), login('cai'), login('teach')
    a.post('/student/team/create', {'name': 'Blue'})
    ids = {u.username: u.id for u in db.query(User)}
    a.post('/student/team/invite', {'to': ids['ben']})
    b.post(f'/student/team/answer/{db.query(TeamInvite).one().id}', {'accept': '1'})
    r = a.post('/discussions/new', {'title': 'How do I start Week 1?', 'body': 'Where is the setup?', 'kind': 'question'})
    tid = int(r.headers['location'].rsplit('/', 1)[1])
    a.post('/discussions/new', {'title': 'Our plan', 'body': 'Team only', 'kind': 'discussion', 'team_only': '1'})
    private = db.query(Thread).filter_by(title='Our plan').one()
    assert 'Our plan' in b.get('/discussions').text and 'Our plan' not in c.get('/discussions').text
    assert c.get(f'/discussions/{private.id}').status_code == 404
    assert 'Our plan' in t.get('/discussions').text                                    # teachers see team threads
    assert 'question' in t.get('/teacher').text and '1</b> student question' in t.get('/teacher').text
    t.post(f'/discussions/{tid}/reply', {'body': 'Open Materials, Week 1.'})
    db.expire_all()
    assert db.get(Thread, tid).answered
    # students cannot moderate; teachers can hide a reply, which students then do not see
    post = db.query(Post).filter_by(body='Open Materials, Week 1.').one()
    assert c.post(f'/discussions/{tid}/moderate', {'action': 'pin'}).status_code == 403
    c.post(f'/discussions/{tid}/reply', {'body': 'thanks!'})
    spam = db.query(Post).filter_by(body='thanks!').one()
    t.post(f'/discussions/{tid}/moderate', {'action': 'hide', 'post': spam.id})
    assert 'thanks!' not in a.get(f'/discussions/{tid}').text and 'thanks!' in t.get(f'/discussions/{tid}').text
    # only the author edits a post
    a.post(f'/discussions/{tid}/post/{post.id}/edit', {'body': 'hijack'})
    db.expire_all()
    assert db.get(Post, post.id).body == 'Open Materials, Week 1.'


def test_discussions_are_per_course(klass, login):
    db = klass
    a = login('ana')
    a.post('/discussions/new', {'title': 'Course one only', 'body': 'hello', 'kind': 'discussion'})
    tid = db.query(Thread).one().id
    c2 = add_course(db, 'DISC-2')
    other = make_user(db, 'zed')
    db.query(CourseMember).filter_by(user_id=other.id).delete()
    courses.enrol(db, db.get(User, other.id), c2.id, 'student')
    db.commit()
    z = login('zed')
    assert 'Course one only' not in z.get('/discussions').text
    assert z.get(f'/discussions/{tid}').status_code == 404


# ---------------- ISSUES 1, 2, 3, 7: one navigation, no GitHub for students, one source of dates ----------------

def test_student_navigation_is_lms_only(content, login):
    make_user(content, 'stu')
    make_user(content, 'teach', role='faculty')
    page = login('stu').get('/student').text
    nav = page.split('<nav', 1)[1].split('</nav>', 1)[0]
    for label in ('Home', 'Materials', 'Assignments', 'My progress', 'Discussions', 'Team', 'Course info'):
        assert f'>{label}</a>' in nav
    assert 'github' not in nav.lower() and 'Course website' not in nav
    assert '<h2>To do</h2>' in page                                           # 2.11.7: one To-do list
    tnav = login('teach').get('/teacher').text.split('<nav', 1)[1].split('</nav>', 1)[0]
    tpage = login('teach').get('/teacher').text                              # 2.11.3: the course website is in the course switcher
    assert 'Public course website' in tpage.split('</header>', 1)[0] and 'aria-current="page"' in tnav
    assert 'Needs you now' in login('teach').get('/teacher').text            # 2.11.7 (QW-6) wording


def test_course_dates_come_from_the_term(db, login):
    from datetime import date
    from app import ctx, settings
    c = db.get(Course, 1)
    c.term.start, c.term.end = date(2027, 1, 10), date(2027, 5, 30)
    c.settings = dict(c.settings, semester={'start': '2020-01-01', 'end': '2020-02-01'})   # an old override is ignored
    db.commit()
    with ctx.using(1):
        assert settings.get(db, 'semester') == {'start': '2027-01-10', 'end': '2027-05-30'}
    make_user(db, 'stu')
    s = login('stu')
    assert '2027-01-10' in s.get('/courses').text and '2027-01-10' in s.get('/student/course').text


def test_admin_this_course_page_leads_to_the_one_editor(db, login):
    make_user(db, 'boss', role='admin', roles=['admin', 'faculty'])
    c = login('boss')
    r = c.get('/admin/course', follow_redirects=False)
    assert r.status_code == 303 and r.headers['location'] == '/admin/courses/1'


# ---------------- independent QA findings (2.1 QA pass) ----------------

def test_undo_void_refused_once_the_student_used_the_attempt_again(voidable):
    """QA D1: undoing a void after a new attempt would give the student more attempts than allowed."""
    db, s, t, aid = voidable
    t.get(f'/teacher/attempt/{aid}')
    t.post(f'/teacher/attempt/{aid}/void', {'reason': 'Wrong laptop', 'confirm': '1'})
    take(db, s)                                                                           # the student uses the attempt again
    r = t.post(f'/teacher/attempt/{aid}/restore', follow_redirects=True)
    assert 'more attempts than allowed' in flashes(r) and att(db, aid).status == 'voided'


def test_one_median_for_teachers_and_students(content):
    from app import logic
    from app.models import Attempt as A
    import statistics
    q = quiz(content, 'week-01/graded')
    stats = logic.quiz_stats(content, q)
    assert stats['median'] is None
    users = [make_user(content, f's{i}') for i in range(4)]
    for u, pct in zip(users, (20, 40, 60, 90)):
        content.add(A(quiz_id=q.id, user_id=u.id, number=1, status='submitted', snapshot=q.content, score=pct, max_score=100))
    content.commit()
    assert logic.quiz_stats(content, q)['median'] == statistics.median([20, 40, 60, 90]) == 50


def test_read_only_course_shows_no_action_forms(content, login):
    make_user(content, 'stu')
    make_user(content, 'teach', role='faculty')
    c = content.get(Course, 1)
    c.status = 'archived'
    content.commit()
    policy.clear()
    assert 'Start a topic' not in login('stu').get('/discussions').text
    assert 'Create team' not in login('stu').get('/student/team').text
    assert 'New assignment' not in login('teach').get('/teacher').text


def test_journey_page_is_shown_without_the_public_site_navigation(content, login):
    make_user(content, 'stu')
    r = login('stu').get('/materials/docs/journey/week-01.html')
    assert r.status_code == 200 and 'Learning materials' in r.text and '<nav>' not in r.text
    assert 'github.com/thinking-automata' not in r.text


def test_nobody_marks_their_own_attempt(content, login):
    """LMS-015: a grader who also took the quiz (e.g. a staff preview record) cannot mark it."""
    unlock(content, 'week-01/graded')
    make_user(content, 'both', role='faculty', roles=['faculty', 'student'])
    b = login('both')
    aid = take(content, b)
    b.get(f'/teacher/attempt/{aid}')
    assert b.post(f'/teacher/attempt/{aid}/grade', {'feedback': 'great work by me'}).status_code == 403


def test_attempt_started_before_a_lock_can_still_be_handed_in(content, login):
    """LMS-017: the teacher locks the quiz at the end of class while a student is still writing."""
    q = unlock(content, 'week-01/graded')
    make_user(content, 'stu')
    make_user(content, 'teach', role='faculty')
    s, t = login('stu'), login('teach')
    aid = int(s.post(f'/student/quiz/{q.id}/start').headers['location'].rsplit('/', 1)[1])
    t.get(f'/teacher/quiz/{q.id}')
    t.post(f'/teacher/quiz/{q.id}/lock')
    assert s.post(f'/student/attempt/{aid}/submit', full_answers(quiz(content, 'week-01/graded'))).status_code == 303
    assert att(content, aid).status == 'submitted'
    assert s.post(f'/student/quiz/{q.id}/start').status_code == 403                    # but no new attempt once locked
