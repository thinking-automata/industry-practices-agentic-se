"""2.11.9 (QW-9): personal calendar feed. Valid iCalendar; the link can be reset (old URL then 404); only the person's own
data; archived and past terms left out."""
import re
from datetime import timedelta

from app import calfeed
from app.models import Course, Task, User, now
from conftest import make_user
from fastapi.testclient import TestClient


def _feed_url(page):
    return re.search(r'id="calurl"[^>]*value="([^"]+)"', page).group(1)


def _path(url):
    return '/' + url.split('//', 1)[1].split('/', 1)[1]


def _tasks(db):
    soon = now() + timedelta(days=3)
    a = Task(course_id=1, title='Gate 1: Problem, as-is; evidence', description='x', max_points=10, due_at=soon)
    b = Task(course_id=1, title='Only for Blue', description='x', max_points=10, due_at=soon, target='team', target_team='Blue')
    db.add_all([a, b])
    db.commit()
    return a, b


def unfold(text):
    return text.replace('\r\n ', '')


def test_feed_is_valid_icalendar_with_my_dates(content, login):
    make_user(content, 'stu')
    a, b = _tasks(content)
    s = login('stu')
    page = s.get('/account').text
    url = _feed_url(page)
    assert 'Add Subscribed Calendar' in page and 'From URL' in page and 'link টি paste করুন' in page
    anon = TestClient(s.app if hasattr(s, 'app') else __import__('app.main', fromlist=['app']).app)
    r = anon.get(_path(url))                                               # no sign-in needed: the link is the key
    assert r.status_code == 200 and r.headers['content-type'].startswith('text/calendar')
    body = r.text
    assert body.startswith('BEGIN:VCALENDAR\r\n') and body.endswith('END:VCALENDAR\r\n')
    lines = body.split('\r\n')[:-1]
    assert all(len(x.encode()) <= 75 for x in lines)                      # RFC 5545 folding
    assert all(':' in x or x.startswith(' ') for x in lines)
    assert body.count('BEGIN:VEVENT') == body.count('END:VEVENT') >= 1
    flat = unfold(body)
    assert r'SUMMARY:Due: Gate 1: Problem\, as-is\; evidence' in flat    # escaped
    assert 'Only for Blue' not in flat                                     # AC3: a team's task is not mine
    for ev in re.findall(r'BEGIN:VEVENT\r\n(.*?)END:VEVENT', flat, re.S):
        for prop in ('UID:', 'DTSTAMP:', 'DTSTART:', 'DTEND:', 'SUMMARY:'):
            assert prop in ev
        st = re.search(r'DTSTART:(\d{8}T\d{6}Z)', ev).group(1)
        en = re.search(r'DTEND:(\d{8}T\d{6}Z)', ev).group(1)
        assert st < en


def test_reset_turns_the_old_link_into_404(content, login):
    make_user(content, 'stu')
    s = login('stu')
    old = _path(_feed_url(s.get('/account').text))
    assert s.get(old).status_code == 200
    s.post('/account/calendar/reset')
    new = _path(_feed_url(s.get('/account').text))
    assert new != old and s.get(old).status_code == 404 and s.get(new).status_code == 200     # AC2
    assert s.get('/calendar/1-' + 'f' * 32 + '.ics').status_code == 404 and s.get('/calendar/nonsense.ics').status_code == 404


def test_no_one_elses_data_and_archived_terms_left_out(content, login):
    me, other = make_user(content, 'stu'), make_user(content, 'other')
    a, b = _tasks(content)
    from app.models import Submission
    t2 = Task(course_id=1, title='Private extension for other', description='x', max_points=10, due_at=now() + timedelta(days=2),
              target='student', target_user_id=other.id)
    content.add(t2)
    content.commit()
    body = unfold(calfeed.ics(content, content.get(User, me.id)))
    assert 'Gate 1' in body and 'Private extension for other' not in body and 'other' not in body.lower().split('x-wr-calname')[0]
    assert 'Private extension for other' in unfold(calfeed.ics(content, content.get(User, other.id)))
    c = content.get(Course, 1)
    c.status = 'archived'                                                  # AC4
    content.commit()
    assert 'Gate 1' not in unfold(calfeed.ics(content, content.get(User, me.id)))


def test_teachers_get_their_courses_deadlines(content, login):
    make_user(content, 'teach', role='faculty')
    _tasks(content)
    body = unfold(calfeed.ics(content, content.query(User).filter_by(username='teach').one()))
    assert 'Gate 1' in body and 'Only for Blue' in body and '/teacher/task/' in body
