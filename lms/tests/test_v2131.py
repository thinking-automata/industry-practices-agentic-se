"""LMS 2.13.1: UI/UX audit release 2: grading and tables (staff F2, F5, F6, F7, F11-F13; student F13, F23)."""
import os
import re
from datetime import timedelta

import pytest
from sqlalchemy import select

from conftest import make_user
from app import config
from app.models import AuditLog, Notification, Submission, Task, now

ROOT = os.path.join(os.path.dirname(__file__), '..', 'app')


@pytest.fixture(autouse=True)
def mfa_off(monkeypatch):
    monkeypatch.setattr(config, 'MFA_REQUIRED', False)


def _setup(db):
    fac = make_user(db, 'fac', role='faculty')
    ta = make_user(db, 'ta1', role='ta')
    a, b = make_user(db, 'stua'), make_user(db, 'stub')
    t = Task(course_id=1, title='Essay', description='x', max_points=20, due_at=now() - timedelta(days=1))
    db.add(t)
    db.commit()
    return fac, ta, a, b, t


def _sub(db, t, u, late=False, minutes=0):
    s = Submission(task_id=t.id, user_id=u.id, text='work', submitted_at=now() - timedelta(minutes=minutes), is_late=late)
    db.add(s)
    db.commit()
    return s


def test_bulk_release_of_provisional_marks(content, login):
    fac, ta, a, b, t = _setup(content)
    sa, sb = _sub(content, t, a), _sub(content, t, b)
    tc = login('ta1')
    for s, m in ((sa, '15'), (sb, '12')):
        assert tc.post(f'/teacher/submission/{s.id}/grade', {'grade': m, 'feedback': 'ok'}).status_code == 303
    assert tc.post('/teacher/grading/release', {'sid': str(sa.id)}).status_code == 403          # TAs cannot release
    fc = login('fac')
    page = fc.get('/teacher/grading').text
    assert 'Provisional marks to approve <span class="count">(2)</span>' in page and 'Release all from Ta1 (2)' in page
    r = fc.post('/teacher/grading/release', {'sid': str(sa.id)})
    assert r.status_code == 303
    content.expire_all()
    assert content.get(Submission, sa.id).grade == 15 and content.get(Submission, sb.id).graded_at is None
    fc.post('/teacher/grading/release', {'marker': str(ta.id)})
    content.expire_all()
    assert content.get(Submission, sb.id).grade == 12 and content.get(Submission, sb.id).feedback == 'ok'
    assert content.scalar(select(AuditLog).where(AuditLog.action == 'submission_grade', AuditLog.target == f'submission:{sb.id}')).detail['bulk']
    assert content.scalar(select(Notification).where(Notification.user_id == b.id, Notification.text.like('%released: 12%')))


def test_one_marking_form_saves_only_changed_marks(content, login):
    fac, ta, a, b, t = _setup(content)
    _sub(content, t, a)
    fc = login('fac')
    page = fc.get(f'/teacher/task/{t.id}').text
    assert 'inputmode="decimal"' in page and page.count('Save changed marks') == 2 and f'/teacher/task/{t.id}/grade/' not in page
    r = fc.post(f'/teacher/task/{t.id}/marks', {f'm_{a.id}': '17,5', f'o_{a.id}': '', f'm_{b.id}': '99', f'o_{b.id}': ''}, follow_redirects=True)
    assert '1 mark saved' in r.text and 'Not saved' in r.text and 'Stub' in r.text
    content.expire_all()
    sa = content.scalar(select(Submission).where(Submission.task_id == t.id, Submission.user_id == a.id))
    assert sa.grade == 17.5 and content.scalar(select(Submission).where(Submission.task_id == t.id, Submission.user_id == b.id)) is None
    assert f'value="17.5"' in fc.get(f'/teacher/task/{t.id}').text                                  # pre-filled
    r = fc.post(f'/teacher/task/{t.id}/marks', {f'm_{a.id}': '17.5', f'o_{a.id}': '17.5'}, follow_redirects=True)
    assert 'No mark changed' in r.text


def test_ta_marks_from_the_form_are_provisional(content, login):
    fac, ta, a, b, t = _setup(content)
    r = login('ta1').post(f'/teacher/task/{t.id}/marks', {f'm_{a.id}': '11', f'o_{a.id}': ''})
    assert r.status_code == 303                                     # 2.13.1: TAs may use the marking form (provisional marks)
    content.expire_all()
    s = content.scalar(select(Submission).where(Submission.task_id == t.id, Submission.user_id == a.id))
    assert s.prov_grade == 11 and s.grade is None and s.graded_at is None


def test_grading_puts_late_unmarked_work_first_with_counts(content, login):
    fac, ta, a, b, t = _setup(content)
    _sub(content, t, a, minutes=60)
    _sub(content, t, b, late=True, minutes=5)
    page = login('fac').get('/teacher/grading').text
    body = page.split('Assignment submissions')[1]
    assert body.index('Stub') < body.index('Stua')
    assert 'Not marked (2)' in body and 'Late (1)' in body
    assert 'Stua' not in login('fac').get('/teacher/grading?show=late').text.split('Assignment submissions')[1]
    assert 'class="attn">2</a>' in login('fac').get('/teacher/tasks').text                         # the "To mark" column


def test_audit_log_has_pages(content, login):
    make_user(content, 'boss', role='admin', roles=['admin'])
    for i in range(130):
        content.add(AuditLog(action=f'test_{i}', target='x'))
    content.commit()
    s = login('boss')
    p1 = s.get('/admin/audit?action=test_').text
    assert 'Showing 1–100 of 130' in p1 and 'page=2' in p1 and 'action=test_' in p1.split('rel="next"')[0].split('<a href="')[-1]
    assert 'Showing 101–130 of 130' in s.get('/admin/audit?action=test_&page=2').text
    assert 'Showing' in s.get('/admin/people').text


def test_table_system_and_grouped_tables():
    css = open(os.path.join(ROOT, 'static', 'style.css'), encoding='utf-8').read()
    assert 'font-variant-numeric:tabular-nums' in css and 'td[data-label]' in css and 'thead th{position:sticky' in css
    assert re.search(r'\.matrix th:first-child,\.matrix td:first-child\{position:sticky', css)
    for rel in ('teacher/quizzes.html', 'admin/courses.html'):
        src = open(os.path.join(ROOT, 'templates', rel), encoding='utf-8').read()
        assert src.count('<table') == 1 and 'class="grouped stack"' in src and 'tr class="grp"' in src
