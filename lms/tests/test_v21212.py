"""LMS 2.12.12: three fixes from the demo recordings.

1. Materials: a link typed in while "A file" stayed selected is added as a link (and a file chosen under "A link" as a
   file); nothing filled in says what to do.
2. Office hours: publishing always says what happened: the times published, any that had already started (skipped), and
   which ones are inside the booking cut-off.
3. AI on the submission page: the rubric-suggestion button and endpoint are off until a calibrated model is available;
   "Draft feedback with AI" and "AI Assessment" follow their own switches (portal and course).
"""
from datetime import timedelta

from sqlalchemy import select

from app import policy
from app.assist import grading
from app.models import CourseResource, OfficeSlot, Submission, Task, now
from app.web import tz
from conftest import make_user

PDF = b'%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n'


def _post(te, follow=True, **data):
    files = [('upload', data.pop('file'))] if 'file' in data else None
    return te.post('/teacher/materials', {'week': '1', 'title': data.pop('title', ''), **data}, files=files, follow_redirects=follow)


def test_link_with_file_radio_is_added_as_a_link(db, content, login):
    make_user(db, 'teach', role='faculty')
    te = login('teach')
    page = _post(te, source='file', url='https://www.youtube.com/watch?v=abc', title='Talk').text
    r = db.scalar(select(CourseResource).where(CourseResource.title == 'Talk'))
    assert r is not None and r.kind != 'file' and r.url.startswith('https://www.youtube.com') and 'Added to week 1' in page
    page = _post(te, source='link', file=('notes.pdf', PDF, 'application/pdf'), title='Notes').text
    assert db.scalar(select(CourseResource).where(CourseResource.title == 'Notes')).kind == 'file'
    page = _post(te, source='file').text
    assert 'Nothing was added: choose a file, or paste a web address' in page
    page = _post(te, source='file', file=('a.exe', b'MZ..', 'application/octet-stream')).text
    assert 'put it on Google Drive and add the link instead' in page
    t = te.get('/teacher/materials').text
    assert 'data-picks="src_link"' in t and 'id="src_link"' in t                 # typing a link selects "A link"


def _slots(te, first, count=4, minutes=15):
    loc = first.astimezone(tz())
    return te.post('/teacher/office-hours', {'on': loc.date().isoformat(), 'at': loc.strftime('%H:%M'), 'minutes': str(minutes),
                                            'count': str(count), 'capacity': '1', 'mode': 'in_person', 'place': 'CSE building, room 301'},
                   follow_redirects=True).text


def test_office_hours_publish_always_reports_the_result(db, content, login):
    make_user(db, 'teach', role='faculty')
    te = login('teach')
    t = now().astimezone(tz()).replace(second=0, microsecond=0)
    page = _slots(te, t + timedelta(minutes=40))                                    # inside the 2-hour cut-off
    assert 'Published 4 slots on' in page and 'They are listed under This day' in page
    assert 'Students can book until 2 hours before a slot starts' in page and 'can no longer be booked online' in page
    n = db.query(OfficeSlot).count()
    page = _slots(te, t - timedelta(hours=3), count=1)
    assert 'Nothing was published' in page and 'has already passed' in page and db.query(OfficeSlot).count() == n
    page = _slots(te, t - timedelta(minutes=20), count=3, minutes=15)               # first two started, third still ahead
    assert 'Published 1 slot on' in page and 'Skipped 2 that had already started' in page and db.query(OfficeSlot).count() == n + 1
    page = _slots(te, t + timedelta(days=3), count=2)                               # well ahead: no cut-off note
    assert 'Published 2 slots on' in page and 'can no longer be booked' not in page


def _submission(db):
    stu = make_user(db, 'stud')
    task = Task(course_id=1, title='Assignment 02', description='Do it.', week=1, max_points=10,
                rubric='| Clarity | 5 | Clear |\n| Evidence | 5 | Sources |')
    db.add(task)
    db.flush()
    s = Submission(task_id=task.id, user_id=stu.id, text='My answer')
    db.add(s)
    db.commit()
    return s


def test_ai_buttons_follow_calibration_and_the_course_switches(db, content, login, monkeypatch):
    s = _submission(db)
    make_user(db, 'teach', role='faculty')
    te = login('teach')
    on = {'assess': True, 'feedback': True}
    monkeypatch.setattr(policy, 'ai_on', lambda feature=None: on.get(feature, True))
    page = te.get(f'/teacher/submission/{s.id}').text                               # no model has passed calibration
    assert 'Generate AI rubric suggestion' not in page and 'Draft feedback with AI' in page
    assert te.post(f'/teacher/submission/{s.id}/ai-rubric').status_code == 403
    monkeypatch.setattr(grading, 'calibrated', lambda model: (True, ''))
    assert 'Generate AI rubric suggestion' in te.get(f'/teacher/submission/{s.id}').text
    on['assess'] = False                                                            # the course turned AI assessment off
    page = te.get(f'/teacher/submission/{s.id}').text
    assert 'Generate AI rubric suggestion' not in page and '>AI Assessment<' not in page and 'Draft feedback with AI' in page
    assert te.post(f'/teacher/submission/{s.id}/ai-rubric').status_code == 403
    on['feedback'] = False                                                          # and AI feedback drafts off
    page = te.get(f'/teacher/submission/{s.id}').text
    assert 'Draft feedback with AI' not in page
    assert te.post(f'/teacher/submission/{s.id}/ai-feedback').status_code == 403


def test_ai_grading_suggestions_are_off_by_default():
    """No model has passed calibration, so the default marker model is refused (course 1 and the demo included)."""
    from app import ai
    assert not grading.calibrated(ai.marker_alias())[0]
