"""2.11.7 (QW-6): simpler homes and menus. Student home: at most 4 sections and 20 links and buttons; teacher home: at most 30;
nothing removed is lost (within 2 clicks); the header team never contradicts "not in a team"; tours follow the new pages."""
import re

from app import tours
from app.models import Feedback, User
from conftest import make_user
from test_admin import owner
from test_tasks_and_downloads import _setup_attempt


def main(html):
    return html.split('<main', 1)[1].split('</main>', 1)[0]


def controls(html):
    m = main(html)
    return len(re.findall(r'<a\s', m)) + len(re.findall(r'<button[\s>]', m))


def test_student_home_has_four_sections_and_at_most_20_controls(content, login):
    stu, q, aid, t, te = _setup_attempt(content, login)
    for i in range(5):
        content.add(Feedback(course_id=1, student_id=stu.id, text=f'Note {i}'))
    content.commit()
    page = login(stu.username).get('/student').text
    assert len(re.findall(r'<section[\s>]', main(page))) <= 4                                  # AC1
    assert controls(page) <= 20, controls(page)
    for gone in ('Coming up', 'Since your last visit', 'To do next', 'My semester, week by week'):
        assert gone not in main(page)
    assert '<h2>To do</h2>' in page and page.count('>Reply</a>') <= 3


def test_teacher_home_has_three_blocks_and_at_most_30_controls(content, login):
    stu, q, aid, t, te = _setup_attempt(content, login)
    page = te.get('/teacher').text
    assert controls(page) <= 30, controls(page)                                                # AC2
    for h in ('Needs you now', 'This week', '<h2>Create</h2>'):
        assert h in page
    assert page.count('class="btn small secondary" href="/teacher/') + page.count('class="btn small" href="/teacher/') >= 4   # 2.13.2 (F19): Create buttons are secondary


def test_nothing_removed_is_lost(content, login):
    stu, q, aid, t, te = _setup_attempt(content, login)                                        # AC3: within 2 clicks
    assert 'href="/teacher/overview"' in te.get('/teacher').text
    ov = te.get('/teacher/overview').text
    assert 'Graded quizzes' in ov and f'/teacher/student/{stu.id}' in ov
    g = te.get('/teacher/grading').text
    assert all(u in g for u in ('/teacher/grades.xlsx', '/teacher/grades.csv', '/teacher/overall'))
    assert '/teacher/ai/questions' in te.get('/teacher/quizzes').text
    s = login(stu.username)
    home = s.get('/student').text
    for u in ('/timeline', '/student/progress', '/assistant/plan', '/assistant/summary', '/notifications', '/account'):
        assert f'href="{u}"' in home, u
    assert 'My semester, week by week' in s.get('/student/progress').text
    assert s.get('/student/announcements').status_code == 200
    acct = s.get('/account').text
    assert all(u in acct for u in ('/account/password', '/account/email', '/assistant/settings', '/account/signout-everywhere'))
    owner(content)
    a = login('owner')
    nav = a.get('/admin').text.split('class="maintabs"', 1)[1].split('</nav>', 1)[0]
    tabs = re.findall(r'<a href="([^"]+)"[^>]*>([^<]+)</a>', nav.split('tabs-more', 1)[0])
    assert [l for _, l in tabs] == ['Home', 'People', 'Courses &amp; terms', 'Notify', 'Audit', 'System']
    sysp = a.get('/admin/system').text
    assert all(u in sysp for u in ('/admin/jobs', '/admin/system/grid', '/admin/architecture', '/admin/demo', 'Uploaded files'))


def test_sign_out_everywhere_from_my_account(content, login):
    s = login(make_user(content, 'leaver').username)
    before = content.query(User).filter_by(username='leaver').one().session_version
    assert s.post('/account/signout-everywhere').headers['location'] == '/login'
    content.expire_all()
    assert content.query(User).filter_by(username='leaver').one().session_version == before + 1
    assert s.get('/student', follow_redirects=False).status_code in (302, 303, 401)


def test_header_team_never_contradicts_not_in_a_team(content, login):
    from app.models import CourseMember
    u = make_user(content, 'loose', team='Test Team')               # AC4: the account keeps an old team label ...
    for m in content.query(CourseMember).filter_by(user_id=u.id):
        m.team = None                                                # ... but in this course the student is in no team
    content.commit()
    page = login('loose').get('/student').text
    hello = page.split('class="hello"', 1)[1].split('</div>', 1)[0]
    assert 'team Test Team' not in hello                                                       # no "team X" in the header
    assert 'team Test Team' not in main(page)


def test_tours_follow_the_new_pages(content, login):
    assert tours.VERSION >= 2                                                                  # AC5: offered again once
    stu, q, aid, t, te = _setup_attempt(content, login)
    pages = {'student': login(stu.username).get('/student').text, 'faculty': te.get('/teacher').text}
    for role, html in pages.items():
        for sel, title, _ in tours.STEPS[role]:
            tags = re.findall(r'\[data-tour=([a-z-]+)\]', sel)
            if tags and not any(x in sel for x in ('nav a', '.tabs-more', 'bell', 'search', 'help', 'team-card')):
                assert any(f'data-tour="{x}"' in html for x in tags), (role, title)
    titles = [t for _, t, _ in tours.STEPS['faculty']]
    assert 'Needs you now' in titles and 'Create' in titles and 'Requires attention' not in titles
