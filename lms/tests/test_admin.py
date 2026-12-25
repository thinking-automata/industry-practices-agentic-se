"""Admin portal (1.3): permissions on every route, owner and last-admin protection, dangerous-action checks,
rollover, view-as, TA access, policies, communication, content and system pages."""
import io
import os
import re
import zipfile
from datetime import timedelta

import pytest

from app import config, mailer, policy
from app.main import all_routes, app
from app.models import Archive, Attempt, AuditLog, EmailLog, Feedback, LoginFailure, Quiz, Submission, Task, User, now
from conftest import PASSWORD, Client, make_user
from test_quizzes import full_answers, unlock

OWNER = 'jahidapon@gmail.com'


def owner(db):
    u = make_user(db, 'owner', role='admin', roles=['admin', 'faculty', 'student'], preview=True)
    u.email = OWNER
    db.commit()
    return u


def admin_routes():
    out = []
    for r in all_routes():
        path = getattr(r, 'path', '')
        if path.startswith('/admin'):
            for m in r.methods:
                out.append((m, re.sub(r'\{[^}]+\}', '1', path)))
    return out


def test_every_admin_route_refuses_teachers_and_students(db, login):
    make_user(db, 'teach', role='faculty')
    make_user(db, 'ta1', role='ta')
    make_user(db, 'stu')
    routes = admin_routes()
    assert len(routes) > 40
    for name in ('teach', 'ta1', 'stu'):
        c = login(name)
        for method, path in routes:
            r = c.get(path) if method == 'GET' else c.post(path, {})
            assert r.status_code == 403, (name, method, path, r.status_code)
    anon = Client()
    assert anon.get('/admin', follow_redirects=False).status_code == 303


def test_admin_pages_render(content, login):
    owner(content)
    a = login('owner')
    for _, path in admin_routes():
        if _ == 'GET' and '/1' not in path and not path.endswith('.csv'):
            assert a.get(path).status_code == 200, path
    assert a.get('/admin/people/1').status_code == 200
    home = a.get('/admin').text                                              # 2.11.3: one top bar + tabs; role switch in the avatar menu
    assert 'class="maintabs"' in home and '>Home</a>' in home and 'class="tb-roles"' in home
    assert a.get('/admin/people.csv').text.startswith('username,')


def test_owner_cannot_be_demoted_deactivated_or_deleted(db, login):
    o = owner(db)
    make_user(db, 'other', role='admin', roles=['admin'])
    for actor in ('other', 'owner'):
        c = login(actor)
        c.get(f'/admin/people/{o.id}')
        c.post(f'/admin/people/{o.id}/roles', {'role_faculty': '1', 'password': PASSWORD, 'typed': f'CHANGE ADMIN {o.username}'})
        c.post(f'/admin/people/{o.id}/active')
        c.post(f'/admin/people/{o.id}/delete', {'password': PASSWORD, 'typed': f'DELETE {o.username}'})
        c.post(f'/admin/people/{o.id}/edit', {'full_name': 'X', 'email': 'someone@gmail.com'})
        db.expire_all()
        u = db.get(User, o.id)
        assert u and u.has('admin') and u.active and u.email == OWNER, actor


def test_last_admin_cannot_be_removed(db, login):
    a = make_user(db, 'solo', role='admin', roles=['admin', 'faculty'])
    c = login('solo')
    c.get(f'/admin/people/{a.id}')
    c.post(f'/admin/people/{a.id}/roles', {'role_faculty': '1', 'password': PASSWORD, 'typed': f'CHANGE ADMIN {a.username}'})
    c.post(f'/admin/people/{a.id}/active')
    db.expire_all()
    u = db.get(User, a.id)
    assert u.has('admin') and u.active


def test_admin_role_change_needs_password_and_typed_confirmation(db, login):
    owner(db)
    t = make_user(db, 'teach', role='faculty')
    c = login('owner')
    c.get(f'/admin/people/{t.id}')
    c.post(f'/admin/people/{t.id}/roles', {'role_faculty': '1', 'role_admin': '1'})                      # nothing typed
    c.post(f'/admin/people/{t.id}/roles', {'role_faculty': '1', 'role_admin': '1', 'password': 'wrong-password', 'typed': 'CHANGE ADMIN teach'})
    db.expire_all()
    assert not db.get(User, t.id).has('admin')
    c.post(f'/admin/people/{t.id}/roles', {'role_faculty': '1', 'role_admin': '1', 'password': PASSWORD, 'typed': 'CHANGE ADMIN teach'})
    db.expire_all()
    assert db.get(User, t.id).has('admin')
    c.post(f'/admin/people/{t.id}/roles', {'role_admin': '1', 'role_faculty': '1', 'role_ta': '1'})     # admin kept: no password needed
    db.expire_all()
    assert db.get(User, t.id).has('admin') and db.get(User, t.id).has('ta')
    log = db.query(AuditLog).filter_by(action='roles_change').order_by(AuditLog.id).all()
    assert log[0].detail['after'] == ['admin', 'faculty']


def test_add_faculty_and_ta(db, login, monkeypatch):
    owner(db)
    c = login('owner')
    c.get('/admin/people')
    r = c.post('/admin/people/add', {'full_name': 'New TA', 'email': 'newta@orangebd.com', 'role': 'ta'})
    assert r.status_code == 303 and mailer.OUTBOX[-1]['To'] == 'newta@orangebd.com'       # invitation by email
    link = re.search(r'http://testserver(/reset\?token=[\w-]+)', mailer.OUTBOX[-1].get_body(('plain',)).get_content()).group(1)
    anon = Client()
    page = anon.get(link)
    token = link.split('=')[1]
    anon.post('/reset', {'token': token, 'new': 'ta-own-password-1', 'confirm': 'ta-own-password-1'})
    assert Client().login('newta@orangebd.com', 'ta-own-password-1').status_code == 303
    assert 'Choose a new password' in page.text
    monkeypatch.setattr(config, 'MAIL_BACKEND', 'smtp')
    monkeypatch.setattr(config, 'SMTP_PASSWORD', '')
    r = c.post('/admin/people/add', {'full_name': 'Prof X', 'email': 'profx@mbstu.ac.bd', 'role': 'faculty'})
    assert 'class="pw"' in r.text                                                          # no email: one-time password shown


def test_ta_reads_and_marks_only(content, login):
    make_user(content, 'ta1', role='ta')
    make_user(content, 'stu')
    s = login('stu')
    p = unlock(content, 'week-01/practice-1')
    s.post(f'/student/practice/{p.id}', full_answers(p))
    a = content.query(Attempt).one()
    t = login('ta1')
    assert t.get('/teacher').status_code == 200 and t.get(f'/teacher/attempt/{a.id}').status_code == 200
    ans = [x for x in a.answers if x.status == 'manual'][0]
    assert t.post(f'/teacher/attempt/{a.id}/grade', {f'pts_{ans.id}': '1'}).status_code == 303
    assert t.post(f'/teacher/quiz/{p.id}/lock').status_code == 403
    assert t.post('/teacher/students/add', {'student_id': '9', 'full_name': 'X', 'email': 'x@gmail.com'}).status_code == 403
    content.expire_all()
    assert next(x for x in content.get(Attempt, a.id).answers if x.id == ans.id).manual_points == 1


def test_view_as_student_is_read_only_and_audited(content, login):
    owner(content)
    s = make_user(content, 'stu')
    content.add(Feedback(course_id=1, student_id=s.id, text='Keep going'))
    content.commit()
    c = login('owner')
    c.get(f'/admin/people/{s.id}')
    r = c.post(f'/admin/view-as/{s.id}')
    assert r.headers['location'] == '/student'
    page = c.get('/student').text
    assert 'Read-only view as' in page and 'Stu' in page
    c.get('/student/feedback')
    content.expire_all()
    assert content.query(Feedback).one().read_at is None                                  # nothing changes
    p = unlock(content, 'week-01/practice-1')
    assert c.post(f'/student/practice/{p.id}', full_answers(p)).status_code == 403
    assert content.query(Attempt).count() == 0
    c.post('/admin/view-as-stop')
    assert 'Read-only view as' not in c.get('/student').text
    acts = [x.action for x in content.query(AuditLog)]
    assert 'view_as_start' in acts and 'view_as_stop' in acts


def test_rollover_archives_then_cleans(content, login):
    owner(content)
    s = make_user(content, 'stu')
    t = Task(course_id=1, title='Gate task', description='x', week=1, category='gate1', max_points=10)
    content.add(t)
    content.commit()
    st = login('stu')
    q = unlock(content, 'week-01/graded')
    aid = int(st.post(f'/student/quiz/{q.id}/start').headers['location'].rsplit('/', 1)[1])
    st.post(f'/student/attempt/{aid}/submit', full_answers(q))
    st.get(f'/student/task/{t.id}')
    st.post(f'/student/task/{t.id}', {'text': 'answer'}, files=[('files', ('a.txt', b'file', 'text/plain'))])
    c = login('owner')
    c.get('/admin/rollover')
    label = policy.get('course')['semester_label']
    c.post('/admin/rollover', {'new_label': '2027-28', 'password': PASSWORD, 'typed': 'ROLLOVER wrong'})
    assert content.query(Archive).count() == 0 and content.query(Attempt).count() == 1      # refused
    c.post('/admin/rollover', {'new_label': '2027-28', 'password': PASSWORD, 'typed': f'ROLLOVER {label}'})
    content.expire_all()
    arch = content.query(Archive).one()
    with zipfile.ZipFile(arch.path) as z:
        names = z.namelist()
        assert any(n.endswith('grades.xlsx') for n in names) and any('/quizzes/' in n for n in names)
        task_zip = zipfile.ZipFile(io.BytesIO(z.read([n for n in names if '/tasks/' in n][0])))
        assert any(n.endswith('/a.txt') for n in task_zip.namelist())
    # 2.0: nothing is deleted; the old offering is archived (read-only) and the course starts again in the new term
    assert content.query(Attempt).count() == 1 and content.query(Submission).count() == 1 and content.query(Task).count() == 1
    from app.models import Course
    old, new = content.query(Course).order_by(Course.id).all()
    assert old.status == 'archived' and old.read_only() and new.status == 'active' and new.term.name == '2027-28'
    assert new.settings['sync_repo'] and not old.settings['sync_repo']
    assert all(x.locked for x in content.query(Quiz).filter_by(course_id=new.id))
    assert content.query(Quiz).filter_by(course_id=new.id).count() == content.query(Quiz).filter_by(course_id=old.id).count()
    assert content.get(User, s.id).active and 'student' not in content.get(User, s.id).course_roles(new.id)
    from app import ctx
    with ctx.using(new.id):
        assert policy.get('course')['semester_label'] == '2027-28'
    assert c.get(f'/admin/archives/{arch.id}').content[:2] == b'PK'


def test_policies(content, login):
    owner(content)
    c = login('owner')
    c.get('/admin/policies')
    base = {'graded_attempts': '2', 'late_penalty': '20', 'max_file_mb': '20', 'max_files': '3', 'allowed_ext': ['pdf', 'txt'], 'timezone': 'Asia/Dhaka'}
    c.post('/admin/policies', base)                                                      # 60 MB > budget: refused
    assert policy.get('policies')['max_file_mb'] == 10
    c.post('/admin/policies', dict(base, max_file_mb='5', max_files='2'))
    policy.clear()
    assert policy.get('policies')['max_files'] == 2 and policy.allowed_ext() == ('pdf', 'txt')
    make_user(content, 'stu')
    t = Task(course_id=1, title='T', description='x', max_points=10)
    content.add(t)
    content.commit()
    s = login('stu')
    s.get(f'/student/task/{t.id}')
    r = s.post(f'/student/task/{t.id}', {'text': 'x'}, files=[('files', ('a.py', b'x', 'text/plain'))])
    assert r.status_code == 400 and 'not allowed' in r.text
    r = s.post(f'/student/task/{t.id}', {'text': 'x'}, files=[('files', ('a.txt', b'x', 'text/plain'))] * 3)
    assert r.status_code == 400 and 'at most 2' in r.text
    c.post('/admin/policies', dict(base, timezone='Mars/Base'))
    policy.clear()
    assert policy.timezone() == 'Asia/Dhaka'


def test_week_visibility(content, login):
    owner(content)
    make_user(content, 'stu')
    p = unlock(content, 'week-01/practice-1')
    s = login('stu')
    assert s.get('/student/week/1').status_code == 200
    c = login('owner')
    c.get('/admin/course')
    tomorrow = (now() + timedelta(days=2)).date().isoformat()
    c.post('/admin/weeks', {'visible_1': '1', 'release_1': tomorrow, 'visible_2': ''})
    policy.clear()
    assert s.get('/student/week/1').status_code == 404 and s.get(f'/student/quiz/{p.id}').status_code == 404
    assert s.post(f'/student/practice/{p.id}', full_answers(p)).status_code == 404
    assert s.get('/student/week/2').status_code == 404
    assert c.get(f'/teacher/quiz/{p.id}').status_code == 200                              # teachers still see it


def test_access_signup_and_domains(db, login):
    owner(db)
    c = login('owner')
    c.get('/admin/access')
    c.post('/admin/access', {'domains': 'example.org', 'subdomains': '', 'session_minutes': '60'})   # sign-up closed
    anon = Client()
    assert 'Sign-up is closed' in anon.get('/signup').text
    r = anon.post('/signup', {'email': 'a@example.org', 'full_name': 'A', 'password': 'a-good-password', 'confirm': 'a-good-password'})
    assert r.status_code == 403
    c.post('/admin/access', {'signup_open': '1', 'domains': 'example.org', 'subdomains': '', 'session_minutes': '60', 'auto_link_roster': '1'})
    policy.clear()
    r = anon.post('/signup', {'email': 'a@gmail.com', 'full_name': 'A', 'password': 'a-good-password', 'confirm': 'a-good-password'})
    assert r.status_code == 400 and 'example.org' in r.text
    r = anon.post('/signup', {'email': 'a@example.org', 'full_name': 'A', 'password': 'a-good-password', 'confirm': 'a-good-password'})
    assert r.status_code == 200


def test_session_timeout_and_logout_all(db, login, monkeypatch):
    owner(db)
    make_user(db, 'stu')
    s = login('stu')
    c = login('owner')
    c.get('/admin/access')
    c.post('/admin/access/logout-all', {'confirm': 'yes'})
    assert s.get('/student', follow_redirects=False).status_code == 303 and c.get('/admin', follow_redirects=False).status_code == 303
    s = login('stu')
    import time
    real = time.time
    monkeypatch.setattr(time, 'time', lambda: real() + 13 * 3600)                       # default timeout is 12 hours
    assert s.get('/student', follow_redirects=False).status_code == 303


def test_digest_recipients_owner_rule(db, login):
    owner(db)
    other = make_user(db, 'other', role='admin', roles=['admin'])
    c = login('other')
    c.get('/admin/email')
    c.post('/admin/email/digest', {'time': '08:00', 'recipients': f'shamim@orangebd.com, {OWNER}', 'enabled': '1'})
    from app import settings
    db.expire_all()
    assert settings.get(db, 'digest')['recipients'] == ['shamim@orangebd.com']
    o = login('owner')
    o.get('/admin/email')
    o.post('/admin/email/digest', {'time': '08:00', 'recipients': f'shamim@orangebd.com, {OWNER}', 'enabled': '1'})
    db.expire_all()
    assert OWNER in settings.get(db, 'digest')['recipients']
    assert other.id


def test_email_log_and_previews(db, login):
    owner(db)
    c = login('owner')
    c.get('/admin/email')
    c.post('/admin/email/test')
    row = db.query(EmailLog).one()
    assert row.to == OWNER and row.status == 'sent' and 'link' not in (row.error or '')
    page = c.get('/admin/email').text
    assert 'Test email from Orangebd LMS' in page
    for name in ('verify', 'reset', 'invite', 'announcement', 'test', 'digest'):
        r = c.get(f'/admin/email/preview/{name}')
        assert r.status_code == 200 and '/static/orangebd-logo.png' in r.text and 'Orangebd LMS' in r.text, name


def test_content_bulk_and_void(content, login):
    owner(content)
    make_user(content, 'stu')
    c = login('owner')
    c.get('/admin/content')
    c.post('/admin/content/bulk', {'action': 'unlock', 'week': '1', 'kind': 'all'})
    content.expire_all()
    assert not content.query(Quiz).filter_by(key='week-01/graded').one().locked and content.query(Quiz).filter_by(key='week-02/graded').one().locked
    s = login('stu')
    q = content.query(Quiz).filter_by(key='week-01/graded').one()
    aid = int(s.post(f'/student/quiz/{q.id}/start').headers['location'].rsplit('/', 1)[1])
    s.post(f'/student/attempt/{aid}/submit', full_answers(q))
    c.post('/admin/content/void', {'quiz_id': q.id, 'reason': 'leaked online', 'password': PASSWORD, 'typed': 'VOID nope'})
    content.expire_all()
    assert content.get(Attempt, aid).status == 'submitted'
    c.post('/admin/content/void', {'quiz_id': q.id, 'reason': 'leaked online', 'password': PASSWORD, 'typed': 'VOID week-01/graded'})
    content.expire_all()
    assert content.get(Attempt, aid).status == 'voided'
    c.post('/admin/content/bulk', {'action': 'lock', 'week': 'all', 'kind': 'all'})
    content.expire_all()
    assert all(x.locked for x in content.query(Quiz))


def test_weighting_lock(db, login):
    owner(db)
    make_user(db, 'teach', role='faculty')
    c = login('owner')
    c.get('/admin/grading')
    c.post('/admin/grading/lock')
    t = login('teach')
    t.get('/teacher/weights')
    from app import settings
    form = {}
    for i, w in enumerate(settings.DEFAULT_WEIGHTS):
        form.update({f'key_{i}': w['key'], f'label_{i}': w['label'], f'weight_{i}': str(w['weight'])})
    t.post('/teacher/weights', dict(form, weight_0='10', weight_7='5'))
    db.expire_all()
    assert settings.get(db, 'weights')[0]['weight'] == 15
    c.post('/teacher/weights', dict(form, weight_0='10', weight_7='5', **{'from': 'admin'}))
    db.expire_all()
    assert settings.get(db, 'weights')[0]['weight'] == 10


def test_backups_and_system(db, login):
    owner(db)
    os.makedirs(config.HOST_BACKUPS_DIR, exist_ok=True)
    with open(os.path.join(config.HOST_BACKUPS_DIR, 'lms-2026-12-17_0230.dump'), 'wb') as fh:
        fh.write(b'PGDMP fake')
    c = login('owner')
    page = c.get('/admin/system').text
    assert 'lms-2026-12-17_0230.dump' in page and 'db' in page
    c.post('/admin/system/backup')
    assert os.path.exists(os.path.join(config.HOST_BACKUPS_DIR, '.backup-requested'))
    r = c.post('/admin/system/backup/download', {'password': PASSWORD, 'typed': 'download backup'})
    assert r.status_code == 303
    r = c.post('/admin/system/backup/download', {'password': PASSWORD, 'typed': 'DOWNLOAD BACKUP'})
    assert r.content == b'PGDMP fake'
    acts = [x.action for x in db.query(AuditLog)]
    assert 'backup_download' in acts and 'backup_download_refused' in acts and 'backup_request' in acts


def test_people_tools(db, login):
    owner(db)
    s = make_user(db, 'stu', student_id='S1')
    c = login('owner')
    for _ in range(5):
        Client().login('stu', 'wrong-password-x')
    assert Client().login('stu').status_code == 429
    c.get(f'/admin/people/{s.id}')
    c.post(f'/admin/people/{s.id}/unlock')
    assert Client().login('stu').status_code == 303
    c.post(f'/admin/people/{s.id}/edit', {'full_name': 'Stu Dent', 'email': 'stu@student.mbstu.ac.bd', 'student_id': 'S2'})
    db.expire_all()
    u = db.get(User, s.id)
    assert u.student_id == 'S2' and u.email == 'stu@student.mbstu.ac.bd' and not u.email_verified
    assert db.query(AuditLog).filter_by(action='person_edit').one().detail['before']['student_id'] == 'S1'
    r = c.post(f'/admin/people/{s.id}/reset', {'mode': 'otp'})
    assert 'class="pw"' in r.text
    assert 'Stu Dent' in c.get('/admin/people?q=dent').text and 'Stu Dent' not in c.get('/admin/people?role=faculty').text


def test_audit_filters_and_csv(db, login):
    owner(db)
    c = login('owner')
    c.post('/admin/system/backup')
    page = c.get('/admin/audit?action=backup').text
    assert 'backup_request' in page
    csv_text = c.get('/admin/audit.csv?action=backup').text
    assert csv_text.startswith('at,actor,action') and 'backup_request' in csv_text and 'login' not in csv_text.split('\n', 1)[1]
