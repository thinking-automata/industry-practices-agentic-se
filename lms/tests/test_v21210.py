"""LMS 2.12.10: the visual pass before the demo videos, and the Demo Centre as a local-only presenting tool.

- The Demo Centre is off unless DEMO_CENTRE is set (the live server leaves it off): its pages answer 404 and no link,
  search hit or button points at them.
- The guided steps are no longer a list on an LMS page. Two journeys (a student from a blank start, a teacher) run as an
  overlay in the corner, with Back and Next.
- Layout: card grids fill the row, inputs without a type get the field style, the help page shows the real version,
  and the demo generator never gives one team two tasks with the same title.
"""
import os
import re

import pytest

from conftest import make_user
from app import __version__, config, ctx
from app.demo import guide as G, service as D
from app.models import TeamTask, User

STATIC = os.path.join(os.path.dirname(__file__), '..', 'app', 'static')
TEMPLATES = os.path.join(os.path.dirname(__file__), '..', 'app', 'templates')


@pytest.fixture
def demo(db):
    with ctx.using(1):
        D.build(db, 'w06')
        db.commit()
    return D.env(db)


@pytest.fixture
def demo_off(monkeypatch):
    monkeypatch.setattr(config, 'DEMO_CENTRE', False)


def test_demo_centre_is_off_unless_the_environment_turns_it_on(db, login, demo_off):
    make_user(db, 'boss', role='admin')
    a = login('boss')
    for url in ('/admin/demo', '/admin/demo/validate', '/demo/inbox', '/demo/admin'):
        assert a.get(url).status_code == 404, url
    assert a.post('/demo/switch', {'uid': 1}).status_code == 404
    assert a.post('/demo/guide/student/1').status_code == 404
    assert '/admin/demo' not in a.get('/admin').text
    assert '/admin/demo' not in a.get('/admin/system').text
    assert '/admin/demo' not in a.get('/search?q=demo').text


def test_demo_centre_on_locally_lists_journeys_not_steps(db, login, demo):
    make_user(db, 'boss', role='admin')
    a = login('boss')
    page = a.get('/admin/demo').text
    assert '/admin/demo' in a.get('/admin').text
    assert 'Recording journeys' in page and 'action="/demo/guide/student/1"' in page and 'action="/demo/guide/teacher/1"' in page
    assert 'Guided demonstration' not in page and '<ol class="guide' not in page and '<ol class="demoguide' not in page


def test_journeys_follow_one_person_from_a_blank_start():
    sj, tj = G.JOURNEYS['student'][1], G.JOURNEYS['teacher'][1]
    assert [k for k, *_ in sj[:9]] == ['ava'] * 9                        # 2.12.13: Ava from a blank start, then Alex mid-semester
    assert sj[0][2].endswith('First sign-in') and any('#matrix' in p for _, p, *_ in sj)
    assert {k for k, *_ in tj} <= {'coord', 'ta1'} and tj[0][1] == '/teacher'
    assert all(p.startswith('/') and not p.startswith('/admin') for _, p, *_ in sj + tj)
    assert G.step('student', 0) is None and G.step('student', len(sj) + 1) is None and G.step('nope', 1) is None


def test_journey_overlay_back_next_and_end(db, login, demo):
    make_user(db, 'boss', role='admin')
    a = login('boss')
    a.get('/admin/demo')
    r = a.post('/demo/guide/student/1')
    assert r.status_code == 303
    p = a.get(r.headers['location']).text
    n = len(G.JOURNEYS['student'][1])
    assert 'class="demostep"' in p and f'1/{n}' in p and 'First sign-in' in p
    assert 'action="/demo/guide/student/2"' in p and 'action="/demo/guide/student/0"' not in p
    ava = db.query(User).filter(User.demo_env_id == demo.id, User.full_name == 'Ava Rahman').one()
    assert ava.full_name in p                                            # the page is the persona's own page
    r = a.post('/demo/guide/student/2')
    p = a.get(r.headers['location']).text
    assert f'2/{n}' in p and 'action="/demo/guide/student/1"' in p
    r = a.post(f'/demo/guide/student/{n}')
    p = a.get(r.headers['location']).text
    assert f'{n}/{n}' in p and 'Finish' in p and f'action="/demo/guide/student/{n + 1}"' not in p
    r = a.post('/demo/guide-stop', {'next': '/student'})
    assert r.status_code == 303 and r.headers['location'] == '/student'
    assert 'class="demostep"' not in a.get('/student').text
    assert a.post('/demo/guide/student/99').status_code == 404


def test_demo_teams_never_have_two_tasks_with_one_title(db, demo):
    seen = {}
    for t in db.query(TeamTask).filter(TeamTask.course_id == D.course(db, demo).id):
        seen.setdefault(t.team, []).append(t.title)
    assert seen and all(len(v) == len(set(v)) for v in seen.values()), seen


def test_layout_rules():
    css = open(os.path.join(STATIC, 'style.css')).read()
    assert '.grid{display:grid;grid-template-columns:repeat(auto-fit,' in css      # two cards fill the row instead of half of it
    assert 'input:not([type])' in css and 'input[type=search]' in css
    assert 'html.g-docked body{padding-right:var(--gw' in css                      # the open assistant sits beside the page
    assert '.demostep{position:fixed;left:16px' in css
    for root, _, files in os.walk(TEMPLATES):                                      # .guide is the assistant widget's class only
        for f in files:
            src = open(os.path.join(root, f)).read()
            if f != '_guide.html':
                assert not re.search(r'class="guide["\s]', src), f


def test_help_footer_shows_the_lms_version(db, login, content):
    make_user(db, 'stud')
    footer = login('stud').get('/help').text.split('<footer>', 1)[1].split('</footer>', 1)[0]
    assert __version__ in footer
