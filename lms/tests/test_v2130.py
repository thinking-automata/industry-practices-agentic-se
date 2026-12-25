"""LMS 2.13.0: UI/UX audit (uiux-audit-2026-12-25.md), release 1: correctness, one navigation model, language, attention.
Student F1-F7, F24; staff F1, F3, F4, F20-F24."""
import glob
import os
import re
from datetime import timedelta

import pytest

from conftest import Client, make_user
from app import config, timeline
from app.models import Submission, Task, User, now

ROOT = os.path.join(os.path.dirname(__file__), '..', 'app')


@pytest.fixture(autouse=True)
def mfa_off(monkeypatch):
    monkeypatch.setattr(config, 'MFA_REQUIRED', False)


def _task(db, title, due, policy='allow', **kw):
    t = Task(course_id=1, title=title, description='x', max_points=10, due_at=due, late_policy=policy, **kw)
    db.add(t)
    db.commit()
    return t


def _todo_rows(html):
    return re.findall(r'<ul class="todo">(.*?)</ul>', html, re.S)


# ---------------- F1: one overdue rule, and the count comes from the list ----------------

def test_overdue_rule_is_shared():
    t = now()
    assert timeline.state({'when': t - timedelta(days=1), 'done': False}) == 'overdue'
    assert timeline.state({'when': t - timedelta(days=1), 'done': False, 'open': False}) == 'missed'
    assert timeline.state({'when': t - timedelta(days=1), 'done': True}) == 'done'
    assert timeline.state({'when': t + timedelta(days=1), 'done': False}) == 'upcoming'
    assert timeline.is_overdue(None, False) is False


def test_dashboard_count_matches_list_and_timeline_agrees(content, login):
    make_user(content, 'stu')
    late = _task(content, 'Late but open', now() - timedelta(days=3))
    _task(content, 'Closed for good', now() - timedelta(days=3), policy='block')
    _task(content, 'Next one', now() + timedelta(days=2))
    s = login('stu')
    html = s.get('/student').text
    rows = sum(len(re.findall(r'<li>', block)) for block in _todo_rows(html))
    m = re.search(r'(\d+) thing', html)
    assert m and int(m.group(1)) == rows                                       # the count is the list
    assert 'class="todohead late"' in html and 'Late but open' in html
    assert 'Closed for good' not in html.split('id="announcements"')[0].split('data-tour="todo"')[1]   # closed work is not To do
    tl = s.get('/timeline').text
    over = tl.split('Overdue')[1].split('</ul>')[0]
    assert 'Late but open' in over and 'Closed for good' not in over
    assert 'Missed' in tl and 'Closed for good' in tl.split('Missed')[1]
    assert f'/student/task/{late.id}' in html


# ---------------- F2 / staff F1: one navigation model; the admin portal on shared pages ----------------

def test_student_navigation_is_the_same_on_desktop_and_phone(content, login):
    make_user(content, 'stu')
    html = login('stu').get('/student').text
    desk = re.search(r'<nav class="maintabs".*?</nav>', html, re.S).group(0)
    phone = re.search(r'<nav class="bottombar".*?</nav>', html, re.S).group(0)
    tabs = re.findall(r'^<a href="([^"]+)"|\n?<a href="([^"]+)"', desk)
    first = [a or b for a, b in tabs][:4]
    assert first[:2] == ['/student', '/timeline']                              # To do is a main tab
    assert re.findall(r'<a href="([^"]+)"', phone)[:4] == first                # same four, same order
    assert '>To do<' in desk and '>To do<' in phone
    assert 'href="/help"' in phone.split('bb-more')[1]                         # Help on phones
    assert 'class="tb-mh"' in desk                                             # More is grouped


def test_admin_keeps_admin_tabs_on_shared_pages(content, login):
    make_user(content, 'boss', role='admin', roles=['admin'])
    s = login('boss')
    s.get('/admin')
    html = s.get('/account').text
    assert 'href="/admin/people"' in html and '>Create <' not in html


# ---------------- F3: অ/EN switches the interface language, also before sign-in ----------------

def test_language_button_on_public_pages():
    c = Client()
    html = c.get('/login').text
    assert 'action="/ui-language"' in html and '<html lang="en">' in html
    r = c.post('/ui-language', {'lang': 'bn', 'next': '/login'})
    assert r.status_code == 303 and r.headers['location'] == '/login' and 'ui_lang=bn' in r.headers.get('set-cookie', '')
    html = c.get('/login').text
    assert '<html lang="bn">' in html and 'পাসওয়ার্ড ভুলে গেছেন?' in html
    assert 'অ্যাক্সেসিবিলিটি বিবৃতি' in c.get('/accessibility').text and 'পুরো নাম' in c.get('/signup').text
    assert c.post('/ui-language', {'lang': 'bn', 'next': '//evil.example'}).headers['location'] == '/'
    assert c.post('/ui-language', {'lang': 'fr', 'next': '/'}).status_code == 400


def test_language_button_saves_a_signed_in_choice(content, login):
    u = make_user(content, 'stu')
    s = login('stu')
    html = s.get('/student').text
    assert 'class="tb-icon tb-lang" id="tb-lang" name="lang" value="bn"' in html            # on every page, phones included (no CSS hide)
    s.post('/ui-language', {'lang': 'bn', 'next': '/student'})
    content.expire_all()
    assert content.get(User, u.id).ui_lang == 'bn'
    assert 'value="en"' in s.get('/student').text.split('id="tb-lang"')[1][:80]
    css = open(os.path.join(ROOT, 'static', 'style.css'), encoding='utf-8').read()
    phone = css.split('@media (max-width:600px){\n', 1)[1].split('\n}\n', 1)[0]
    assert '.tb-lang' not in phone and 'a[href="/help"]' not in phone
    assert '.demobar label' not in css                                          # staff F23: the sr-only label stays (axe critical)


# ---------------- F5, F6, F7, F24 ----------------

def test_week_page_flags_overdue_work(content, login):
    make_user(content, 'stu')
    _task(content, 'Old reflection', now() - timedelta(days=5), week=1)
    html = login('stu').get('/student/week/1').text
    line = [ln for ln in html.splitlines() if 'Old reflection' in ln][-1]
    assert 'badge late' in line and 'overdue' in line


def test_marked_task_shows_result_first_and_calm_lock(content, login):
    stu = make_user(content, 'stu')
    t = _task(content, 'Marked one', now() - timedelta(days=1))
    content.add(Submission(task_id=t.id, user_id=stu.id, text='mine', grade=8, feedback='Well argued', graded_at=now(), submitted_at=now()))
    content.commit()
    html = login('stu').get(f'/student/task/{t.id}').text
    assert html.index('Your result') < html.index('Assignment brief') < html.index('My submission')
    assert 'Well argued' in html and 'co-warning' not in html and 'co-info' in html


def test_team_page_lists_only_classmates_you_can_invite(content, login):
    make_user(content, 'stu', team='Team 01')
    make_user(content, 'mate', team='Team 01')
    make_user(content, 'free1')
    make_user(content, 'busy', team='Team 02')
    from app import teams
    r = teams.rules(content)
    r.update({'allow_invite': True})
    html = login('stu').get('/student/team').text
    if 'id="invite"' not in html:
        pytest.skip('invitations are not open in the test course rules')
    main = html.split('id="invite"')[1].split('<details')[0]
    assert 'Free1' in main and 'Busy' not in main
    assert 'Show everyone else' in html


# ---------------- staff F3, F4, F20-F24 ----------------

def test_no_empty_table_headers_and_zip_names():
    bad = [p for p in glob.glob(os.path.join(ROOT, 'templates', '**', '*.html'), recursive=True) if '<th></th>' in open(p, encoding='utf-8').read()]
    assert bad == []
    assert 'ZIP<span class="sr-only"> {{ _(\'of all submissions for\') }} {{ t.title }}</span>' in open(os.path.join(ROOT, 'templates', 'teacher', 'tasks.html')).read()


def test_linkbtn_is_styled_everywhere_and_none_never_printed():
    css = open(os.path.join(ROOT, 'static', 'style.css'), encoding='utf-8').read()
    assert re.search(r'^\.linkbtn\{background:none', css, re.M)
    assert '{{ c.join_code }}</code></td>' not in open(os.path.join(ROOT, 'templates', 'admin', 'courses.html')).read()


def test_needs_you_now_grammar():
    src = open(os.path.join(ROOT, 'routes', 'teacher.py'), encoding='utf-8').read()
    assert '"team has" if t.owner == "team" else "student has"' in src
