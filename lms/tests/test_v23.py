"""LMS 2.3 (Master Prompt 03): the team matrix stays findable, student-to-student invitations with email, the notification
centre and timeline, individual and personal analytics, guided tours, search, and the role home pages."""
import re
from datetime import timedelta

import pytest

from conftest import make_user
from test_v22 import make_teams, set_rules
from app import ctx, mailer, teams
from app.models import Notification, TeamInvite, TourProgress, now


@pytest.fixture(autouse=True)
def _outbox():
    mailer.OUTBOX.clear()
    yield
    mailer.OUTBOX.clear()


def _invite(db, login, a='alex', b='jamie', msg='Join us?'):
    """a creates Team 02 and invites b through the two-step form. Returns (client a, invite)."""
    for u in (a, b):
        if not db.query(__import__('app.models', fromlist=['User']).User).filter_by(username=u).count():
            make_user(db, u)
    from app.models import User
    ua = db.query(User).filter_by(username=a).one()
    ua.email_verified = True
    db.commit()
    ca = login(a)
    assert ca.post('/student/team/create', {'name': 'Team 02'}).status_code == 303
    ub = db.query(User).filter_by(username=b).one()
    confirm = ca.get(f'/student/team/invite?to={ub.id}')
    assert confirm.status_code == 200 and 'Send a team invitation' in confirm.text and ub.full_name in confirm.text
    assert db.query(TeamInvite).count() == 0                              # the confirmation page sends nothing
    r = ca.post('/student/team/invite', {'to': ub.id, 'message': msg})
    assert r.status_code == 303
    db.expire_all()
    return ca, db.query(TeamInvite).one()


# ---------------- LMS-V3-005: the matrix is found from Home and stays visible ----------------

def test_home_card_leads_to_matrix_and_members_still_see_it(db, login):
    set_rules(db, mode='open', min_size=1, max_size=4)
    make_teams(db, 3)
    make_user(db, 'stu')
    s = login('stu')
    home = s.get('/student').text
    assert 'Project team required' in home and 'href="/student/team#matrix"' in home and 'href="/student/team#create"' in home
    assert '3 of 3 teams have free places (12 in total)' in home
    page = s.get('/student/team').text
    assert 'Find your project team' in page and 'id="seatform"' in page and 'id="create"' in page
    s.post('/student/team/join', {'team': 'Team 01'})
    page = s.get('/student/team').text
    assert 'All teams in this course' in page and 'seat you' in page and 'your team' in page   # the matrix stays, read-only
    assert 'id="seatform"' not in page and 'Project team required' not in s.get('/student').text


def test_no_teams_is_never_a_blank_page(db, login):
    set_rules(db, mode='open', allow_create=True)
    make_user(db, 'stu')
    page = login('stu').get('/student/team').text
    assert 'No teams yet' in page and 'Create a team' in page
    set_rules(db, mode='teacher')
    assert 'Your teacher puts students into teams' in login('stu').get('/student/team').text


# ---------------- LMS-V3-003/004: invitations, email, review, accept ----------------

def test_invitation_email_notification_and_review_never_accepts_on_open(db, login):
    set_rules(db, mode='open', max_size=4)
    ca, inv = _invite(db, login)
    assert inv.status == 'pending' and inv.message == 'Join us?' and inv.expires_at and inv.email_status == 'sent'
    assert len(mailer.OUTBOX) == 1
    m = mailer.OUTBOX[0]
    assert m['To'] == 'jamie@example.edu' and 'Alex via' in m['From'] and '<' in m['From']
    assert m['Reply-To'] is None and 'alex@example.edu' not in m.as_string() and 'invited you to join Team 02' in m['Subject']   # QA D1
    body = m.get_body(('plain',)).get_content()
    assert f'/invite/{inv.id}' in body and 'Join us?' in body and 'accept হয় না' in body
    page = ca.get('/student/team').text
    assert 'jamie@example.edu' not in page and 'email sent (handed to the mail server)' in page and 'delivered' not in page.lower()
    assert db.query(Notification).filter_by(kind='team_invite').count() == 1
    cb = login('jamie')
    assert 'Review the invitation' in cb.get('/student').text
    r = cb.get(f'/invite/{inv.id}')
    assert r.status_code == 200 and 'Accept and join Team 02' in r.text and 'Join us?' in r.text
    db.expire_all()
    assert db.get(TeamInvite, inv.id).status == 'pending'                  # opening the link changed nothing
    assert cb.post(f'/student/team/answer/{inv.id}', {'accept': '1'}).status_code == 303
    db.expire_all()
    assert db.get(TeamInvite, inv.id).status == 'accepted'
    with ctx.using(1):
        assert {u.username for u in teams.members(db, 'Team 02')} == {'alex', 'jamie'}
    assert db.query(Notification).filter_by(kind='team_answer').count() == 1     # the inviter is told
    assert 'accepted your invitation' in ca.get('/notifications').text


def test_invite_review_is_only_for_the_invited_student(db, login):
    set_rules(db, mode='open', max_size=4)
    _, inv = _invite(db, login)
    make_user(db, 'other')
    r = login('other').get(f'/invite/{inv.id}')
    assert r.status_code == 404 and 'Accept' not in r.text
    assert login('other').post(f'/student/team/answer/{inv.id}', {'accept': '1'}).status_code == 303
    db.expire_all()
    assert db.get(TeamInvite, inv.id).status == 'pending'


def test_classmate_list_names_only_with_statuses(db, login):
    set_rules(db, mode='open', max_size=4)
    ca, inv = _invite(db, login)
    make_user(db, 'kim', team='Team 01')
    make_user(db, 'staffprev', preview=True)
    page = ca.get('/student/team').text.split('id="invite"')[1].split('</section>')[0]
    assert 'Invitation pending' in page and 'Already in a team' in page and 'Staffprev' not in page
    assert '@example.edu' not in page and not re.search(r'ST\d{6}', page)            # no address, no student ID
    assert 'Kim' in ca.get('/student/team?q=ki').text and 'Jamie' not in ca.get('/student/team?q=ki').text.split('id="invite"')[1].split('</table>')[0]


def test_email_failure_keeps_invitation_and_retry_sends_once(db, login, monkeypatch):
    set_rules(db, mode='open', max_size=4)

    def boom(*a, **k):
        raise OSError('mail server down')
    monkeypatch.setattr(mailer, '_send', boom)
    ca, inv = _invite(db, login)
    assert inv.status == 'pending' and inv.email_status == 'failed' and 'mail server down' in inv.email_error
    page = ca.get('/student/team').text
    assert 'email failed' in page and 'Send the email again' in page
    assert db.query(Notification).filter_by(kind='team_invite').count() == 1       # the LMS notice is there regardless
    monkeypatch.undo()
    assert ca.post(f'/student/team/invite/{inv.id}/resend').status_code == 303
    db.expire_all()
    i = db.get(TeamInvite, inv.id)
    assert i.email_status == 'sent' and i.email_attempts == 2 and db.query(TeamInvite).count() == 1 and len(mailer.OUTBOX) == 1
    ca.post(f'/student/team/invite/{inv.id}/resend')                                  # already sent: refused, nothing new
    assert len(mailer.OUTBOX) == 1


def test_decline_keeps_student_free_and_tells_inviter(db, login):
    set_rules(db, mode='open', max_size=4)
    ca, inv = _invite(db, login)
    cb = login('jamie')
    cb.post(f'/student/team/answer/{inv.id}', {})
    db.expire_all()
    assert db.get(TeamInvite, inv.id).status == 'declined'
    with ctx.using(1):
        assert teams.team_of(db, db.get(TeamInvite, inv.id).to_user_id) is None
    assert 'declined your invitation' in ca.get('/notifications').text
    assert 'Find your project team' in cb.get('/student/team').text


def test_last_place_goes_to_the_first_and_invitation_explains(db, login):
    set_rules(db, mode='open', max_size=2)
    ca, inv = _invite(db, login)
    make_user(db, 'casey')
    login('casey').post('/student/team/join', {'team': 'Team 02'})                     # takes the last place first
    cb = login('jamie')
    r = cb.get(f'/invite/{inv.id}')
    assert 'is full' in r.text and 'Accept and join' not in r.text
    cb.post(f'/student/team/answer/{inv.id}', {'accept': '1'})
    with ctx.using(1):
        assert len(teams.members(db, 'Team 02')) == 2 and teams.team_of(db, inv.to_user_id) is None


def test_expired_invitation_lapses(db, login):
    set_rules(db, mode='open', max_size=4)
    _, inv = _invite(db, login)
    inv.expires_at = now() - timedelta(minutes=1)
    db.commit()
    r = login('jamie').get(f'/invite/{inv.id}')
    assert 'Expired' in r.text and 'Accept and join' not in r.text


# ---------------- notification centre and timeline ----------------

def test_marking_read_does_not_complete_the_action(db, login):
    set_rules(db, mode='open', max_size=4)
    _, inv = _invite(db, login)
    cb = login('jamie')
    n = db.query(Notification).filter_by(kind='team_invite').one()
    assert 'Action required' in cb.get('/notifications?show=action').text
    cb.post('/notifications/read-all')
    db.expire_all()
    assert db.get(Notification, n.id).read_at is not None
    assert 'Action required' in cb.get('/notifications?show=action').text           # still to do
    assert cb.get(f'/notifications/{n.id}/open', follow_redirects=False).headers['location'] == f'/invite/{inv.id}'
    make_user(db, 'nosy')
    assert login('nosy').get(f'/notifications/{n.id}/open', follow_redirects=False).headers['location'] == '/notifications'


def test_timeline_groups_by_day(db, login):
    from app.models import Task
    make_user(db, 'stu')
    db.add(Task(course_id=1, title='Proposal draft', due_at=now() + timedelta(days=1, hours=1), week=None))
    db.add(Task(course_id=1, title='Old problem statement', due_at=now() - timedelta(days=2), week=None))
    db.commit()
    page = login('stu').get('/timeline').text
    assert 'Overdue' in page and 'Old problem statement' in page and 'Proposal draft' in page
    assert login('stu').get('/timeline?kind=quiz').text.count('Proposal draft') == 0


# ---------------- LMS-V3-001/002: analytics ----------------

def test_faculty_individual_analytics_includes_students_without_a_team(db, login):
    make_user(db, 'teach', role='faculty')
    make_user(db, 'loner')
    make_user(db, 'member', team='Team A')
    t = login('teach')
    page = t.get('/teacher/analysis?scope=student').text
    assert 'Loner' in page and 'no team' in page and 'Member' in page
    from app.models import User
    lid = db.query(User).filter_by(username='loner').one().id
    for cat in ('progress', 'assessments', 'quizzes', 'submissions', 'reflections', 'team', 'feedback', 'upcoming'):
        r = t.get(f'/teacher/analysis?scope=student&student={lid}&cat={cat}')
        assert r.status_code == 200 and 'no team yet' in r.text and 'class="an-chart"' in r.text, cat
    assert 'Not in a project team yet' in t.get(f'/teacher/analysis?scope=student&student={lid}').text
    assert t.get(f'/teacher/analysis.csv?scope=student&student={lid}&cat=progress').status_code == 200
    assert login('loner').get(f'/teacher/analysis?scope=student&student={lid}').status_code == 403


def test_student_analytics_one_view_only_own_data(db, login):
    make_user(db, 'stu')
    make_user(db, 'zorro')
    s = login('stu')
    for v in ('progress', 'assessments', 'quizzes', 'submissions', 'reflections', 'team', 'feedback', 'upcoming'):
        r = s.get(f'/student/progress?view={v}')
        assert r.status_code == 200 and r.text.count('class="an-chart"') == 1 and 'Zorro' not in r.text.split('<main')[1], v
    assert 'an-find' not in s.get('/student/progress').text


# ---------------- guided tours, search, home pages ----------------

def test_tours_per_role_saved_and_replayable(db, login):
    make_user(db, 'stu')
    make_user(db, 'teach', role='faculty')
    make_user(db, 'boss', role='admin')
    for who, home, tour in (('stu', '/student', 'student'), ('teach', '/teacher', 'faculty'), ('boss', '/admin', 'admin')):
        c = login(who)
        page = c.get(home).text
        assert 'id="tour-data"' in page and f'"tour": "{tour}"' in page and '"offer": "welcome"' in page
        assert c.post(f'/tours/{tour}', {'action': 'step', 'step': 2}).status_code == 200
        assert c.post(f'/tours/{tour}', {'action': 'step', 'step': 3}).status_code == 200      # repeated saves: one row
        assert '"offer": "resume"' in c.get(home).text
        c.post(f'/tours/{tour}', {'action': 'complete', 'step': 3})
        assert 'id="tour-data"' not in c.get(home).text
        r = c.post(f'/tours/{tour}', {'action': 'reset'}, headers={'accept': 'text/html'})
        assert r.headers['location'] == f'{home}?tour=start' and '"offer": "start"' in c.get(home + '?tour=start').text
    assert db.query(TourProgress).count() == 0
    assert login('stu').post('/tours/admin', {'action': 'start'}).status_code == 400         # no admin tour for a student
    assert 'Replay' in login('teach').get('/help').text or 'Start the tour' in login('teach').get('/help').text


def test_search_respects_permissions(db, login):
    make_user(db, 'stu')
    make_user(db, 'classmate')
    make_user(db, 'teach', role='faculty')
    make_user(db, 'boss', role='admin')
    r = login('stu').get('/search.json?q=classmate').json()
    assert not [x for x in r['results'] if 'Classmate' in x['label']]
    assert [x for x in login('stu').get('/search.json?q=team').json()['results'] if x['url'] == '/student/team']
    assert [x for x in login('teach').get('/search.json?q=classmate').json()['results'] if x['group'] == 'Students']
    assert [x for x in login('boss').get('/search.json?q=classmate').json()['results'] if x['group'] == 'People']
    from conftest import Client
    assert Client().get('/search.json?q=x', follow_redirects=False).status_code in (303, 307)


def test_role_homes(db, login):
    make_user(db, 'boss', role='admin')
    make_user(db, 'teach', role='faculty')
    b = login('boss')
    assert b.get('/', follow_redirects=False).headers['location'] == '/admin'
    page = b.get('/admin').text
    assert 'Requires attention' in page and 'Institution overview' in page and 'Recent administrative activity' in page
    t = login('teach').get('/teacher').text
    assert 'Requires attention' in t and 'Quick actions' in t and '/teacher/analysis?scope=student' in t and 'Join a course' not in t


def test_reply_to_only_when_the_inviter_shares_it(db, login):
    set_rules(db, mode='open', max_size=4)
    from app.models import User
    for u in ('alex', 'jamie', 'kim'):
        make_user(db, u)
    db.query(User).filter_by(username='alex').one().email_verified = True
    db.commit()
    ca = login('alex')
    ca.post('/student/team/create', {'name': 'Team 02'})
    kim = db.query(User).filter_by(username='kim').one()
    assert 'Let Kim reply to my email address' in ca.get(f'/student/team/invite?to={kim.id}').text
    ca.post('/student/team/invite', {'to': kim.id, 'share': '1'})
    assert mailer.OUTBOX[-1]['Reply-To'] == 'alex@example.edu'


def test_admin_overview_counts_every_course(db, login):
    from app import courses
    from app.models import Course, Term
    make_user(db, 'boss', role='admin')
    make_user(db, 'stu')
    c2 = Course(code='OTHER-101', title='Other course', term_id=db.query(Term).first().id, status='active', join_code='OTHER101')
    db.add(c2)
    db.flush()
    u = make_user(db, 'elsewhere')
    courses.unenrol(db, u, 1, 'student')
    courses.enrol(db, u, c2.id, 'student')
    db.commit()
    page = login('boss').get('/admin').text
    assert re.search(r'<b>2</b><a href="/admin/people\?role=student">active students', page)
    assert 'Elsewhere' in login('boss').get('/admin/people?role=student').text
