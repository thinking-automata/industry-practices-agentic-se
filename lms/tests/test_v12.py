"""1.2 features: roles and the portal switcher, the staff preview student, weighting and grades, the .xlsx,
announcements, sign-up / verification / reset by email, the daily digest, and every AI job (with a fake local model)."""
import io
import json
import re
from datetime import date, timedelta

import pytest

from app import ai, config, digest, exports, grades, logic, mailer, settings, tasks
from app.models import AIJob, Attempt, AuditLog, EmailToken, Quiz, Submission, Task, User, now
from conftest import PASSWORD, Client, make_user
from test_quizzes import full_answers, quiz, unlock


@pytest.fixture(autouse=True)
def outbox():
    mailer.OUTBOX.clear()
    yield mailer.OUTBOX


@pytest.fixture
def fake_ai(monkeypatch):
    """A stand-in for the llama.cpp server: answers by what the prompt asks for."""
    calls = []

    def post(url, payload, timeout):
        calls.append((url, payload))
        if url.endswith('/v1/embeddings'):
            vecs = []
            for text in payload['input']:
                v = [0.0] * 8
                for i, ch in enumerate(text.lower()[:400]):
                    v[ord(ch) % 8] += 1
                vecs.append(v)
            return {'data': [{'index': i, 'embedding': v} for i, v in enumerate(vecs)]}
        system = payload['messages'][0]['content']
        if 'mark one student answer' in system:
            content = json.dumps({'score': 1.5, 'feedback': 'Names accountability; add a risk.'})
        elif 'practice quiz questions' in system:
            content = json.dumps({'questions': [
                {'type': 'single', 'question': 'What does Git record?', 'options': ['Changes', 'Weather', 'Music', 'Coffee'], 'answer': 0, 'explanation': 'History.'},
                {'type': 'true_false', 'question': 'The agent decides what ships.', 'answer': False, 'explanation': 'People decide.'},
                {'type': 'single', 'question': 'Broken one', 'options': ['A'], 'answer': 3}]})
        else:
            content = 'A short, kind explanation.'
        return {'model': 'fake-model', 'choices': [{'message': {'content': content}}]}
    monkeypatch.setattr(ai, '_post', post)
    monkeypatch.setattr(config, 'LLM_URL', 'http://llm.test')
    monkeypatch.setattr(config, 'EMBED_URL', 'http://embed.test')
    return calls


def link_from(msg):
    return re.search(r'http://testserver(/\S+?token=[\w-]+)', msg.get_body(('plain',)).get_content()).group(1)


# ---------------- roles and switcher ----------------

def test_multi_role_switcher_and_permissions(db, login):
    make_user(db, 'boss', role='admin', roles=['admin', 'faculty', 'student'], preview=True)
    make_user(db, 'teach', role='faculty', roles=['faculty', 'student'])
    make_user(db, 'stu')
    b = login('boss')
    page = b.get('/teacher').text
    assert 'class="tb-roles"' in page and '>Admin</a>' in page and '>Teacher</a>' in page and '>Student</a>' in page
    for url in ('/teacher', '/teacher/staff', '/teacher/settings', '/student', '/student/progress', '/student/tasks'):
        assert b.get(url).status_code == 200, url
    t = login('teach')
    page = t.get('/student').text
    assert '>Teacher</a>' in page and '>Student</a>' in page and '>Admin</a>' not in page
    assert t.get('/teacher/staff').status_code == 403 and t.get('/student').status_code == 200
    s = login('stu')
    page = s.get('/student').text
    assert 'class="switcher"' not in page
    assert s.get('/teacher').status_code == 403 and s.get('/teacher/staff').status_code == 403


def test_cli_creates_multi_role_preview_account(db, capsys):
    from app import cli
    assert cli.main(['create-user', '--role', 'admin', '--roles', 'admin,faculty,student', '--preview', '--username', 'jahidapon@gmail.com',
                     '--email', 'jahidapon@gmail.com', '--name', 'Jahidul Arafat']) == 0
    out = capsys.readouterr().out.strip()
    assert out.startswith('jahidapon@gmail.com\t') and len(out.split('\t')[1]) >= 16
    db.expire_all()
    u = db.query(User).filter_by(username='jahidapon@gmail.com').one()
    assert sorted(u.roles) == ['admin', 'faculty', 'student'] and u.is_preview and u.must_change_password


# ---------------- the staff preview student is left out everywhere ----------------

def test_preview_student_excluded_from_every_statistic_and_export(content, login, monkeypatch):
    make_user(content, 'boss', role='admin', roles=['admin', 'faculty', 'student'], preview=True, student_id='PREVIEW1')
    make_user(content, 'stu', student_id='REAL0001')
    t = Task(course_id=1, title='Gate task', description='x', week=1, category='gate1', max_points=10, due_at=now() - timedelta(days=2))
    t2 = Task(course_id=1, title='Second task', description='x', week=1, category='gate1', max_points=10, due_at=now() - timedelta(days=1))
    content.add_all([t, t2])
    content.commit()
    q = unlock(content, 'week-01/graded')
    for name in ('boss', 'stu'):
        c = login(name)
        aid = int(c.post(f'/student/quiz/{q.id}/start').headers['location'].rsplit('/', 1)[1])
        assert c.post(f'/student/attempt/{aid}/submit', full_answers(q)).status_code == 303   # the preview can take quizzes
        c.get(f'/student/task/{t.id}')
        assert c.post(f'/student/task/{t.id}', {'text': f'{name} answer'}).status_code == 303   # and submit tasks
    te = login('boss')
    boss = content.query(User).filter_by(username='boss').one()
    # dashboard, matrix and counts
    d = te.get('/teacher/overview').text                                      # 2.11.7: the class grid moved to Class overview
    assert 'REAL0001' in d and 'PREVIEW1' not in d
    assert '1 active student ' in d or '1 active student ·' in d
    assert '1 active student' in te.get('/teacher').text
    # statistics
    st = logic.quiz_stats(content, quiz(content, 'week-01/graded'))
    assert st['students'] == 1 and st['n'] == 1
    # exports
    assert 'PREVIEW1' not in te.get(f'/teacher/quiz/{q.id}/results.csv').text
    import zipfile
    z = zipfile.ZipFile(io.BytesIO(te.get(f'/teacher/quiz/{q.id}/scripts.zip').content))
    assert not any('PREVIEW1' in n for n in z.namelist())
    z = zipfile.ZipFile(io.BytesIO(te.get(f'/teacher/task/{t.id}/submissions.zip').content))
    assert not any('PREVIEW1' in n for n in z.namelist()) and 'PREVIEW1' not in z.read([n for n in z.namelist() if n.endswith('.csv')][0]).decode()
    assert 'PREVIEW1' not in te.get('/teacher/grades.csv').text
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(te.get('/teacher/grades.xlsx').content))
    cells = [c.value for ws in wb.worksheets for row in ws.iter_rows() for c in row]
    assert 'REAL0001' in cells and 'PREVIEW1' not in cells
    assert 'PREVIEW1' not in te.get('/teacher/overall').text
    an = te.get('/teacher/analysis').text
    assert 'Boss' not in an.split('may need help')[1]
    # at-risk and digest
    for u in content.query(User).filter(User.username.in_(['boss', 'stu'])):
        u.last_login_at = now() - timedelta(days=9)                 # both would be flagged
    content.commit()
    assert [r['user'].id for r in logic.at_risk(content, grades.class_students(content))] == [content.query(User).filter_by(username='stu').one().id]
    data = digest.build(content, use_ai=False)
    assert all('Boss' not in r['name'] for r in data['at_risk']) and all(p['who'] != 'Boss' for p in data['pending'])
    assert dict(data['headline'])['Quiz attempts'] == 1
    # class median for students ignores the preview
    from app.routes.student import class_medians
    assert class_medians(content)[1]['graded'] is None             # unreleased: no median for students
    rq = content.query(Quiz).filter_by(key='week-01/graded').one()
    rq.results_released = True
    content.commit()
    from app import jobs as _j
    assert class_medians(content)[1]['graded'] == 100               # released: counts only the real student, not the preview
    assert boss.is_preview


# ---------------- weighting, grades, spreadsheet ----------------

def test_weighting_must_sum_to_100_and_is_audited(db, login):
    make_user(db, 'teach', role='faculty')
    t = login('teach')
    page = t.get('/teacher/weights').text
    assert 'Gate 1' in page and 'value="15"' in page
    form = {}
    for i, w in enumerate(settings.DEFAULT_WEIGHTS):
        form.update({f'key_{i}': w['key'], f'label_{i}': w['label'], f'weight_{i}': str(w['weight'])})
    bad = dict(form, weight_0='20')
    t.post('/teacher/weights', bad)
    assert settings.get(db, 'weights')[0]['weight'] == 15                 # 105%: refused
    good = dict(form, weight_0='10', weight_7='5')                          # quizzes get 5%
    t.post('/teacher/weights', good)
    db.expire_all()
    w = settings.get(db, 'weights')
    assert w[0]['weight'] == 10 and w[7]['weight'] == 5 and sum(x['weight'] for x in w) == 100
    log = db.query(AuditLog).filter_by(action='weights_change').one()
    assert log.detail['before'][0]['weight'] == 15 and log.detail['after'][0]['weight'] == 10


def test_overall_grade_recomputes(db, login):
    s = make_user(db, 'stu', student_id='S1')
    make_user(db, 'teach', role='faculty')
    t1 = Task(course_id=1, title='Gate 1', category='gate1', max_points=10, description='')
    t2 = Task(course_id=1, title='Participation', category='participation', max_points=5, description='')
    db.add_all([t1, t2])
    db.commit()
    te = login('teach')
    te.get(f'/teacher/task/{t1.id}')
    assert te.post(f'/teacher/task/{t1.id}/grade/{s.id}', {'grade': '8'}).status_code == 303     # without a submission
    te.post(f'/teacher/task/{t2.id}/grade/{s.id}', {'grade': '5'})
    db.expire_all()
    w, res = grades.compute(db, [db.get(User, s.id)])
    r = res[s.id]
    assert r['cats']['gate1']['to_date'] == 80 and r['cats']['participation']['to_date'] == 100
    assert r['to_date'] == round((15 * 80 + 5 * 100) / 20, 1)          # renormalised over marked categories
    assert r['final'] == round((15 * 80 + 5 * 100) / 100, 1)           # unmarked categories count 0
    page = te.get('/teacher/overall').text
    assert str(r['to_date']) in page
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(te.get('/teacher/grades.xlsx').content))
    assert wb.sheetnames == ['Grades', 'Weighting', 'Items', 'About']
    row = [c.value for c in wb['Grades'][2]]
    assert row[0] == 'S1' and row[-2] == r['to_date'] and row[-1] == r['final']
    assert wb['Weighting'].cell(row=wb['Weighting'].max_row, column=3).value == 100


def test_student_grade_summary_hides_unreleased_quizzes(content, login):
    settings.put(content, 'weights', [{'key': 'quizzes', 'label': 'Quizzes', 'weight': 100}])
    content.commit()
    make_user(content, 'stu')
    s = login('stu')
    q = unlock(content, 'week-01/graded', show_results='after_release')
    aid = int(s.post(f'/student/quiz/{q.id}/start').headers['location'].rsplit('/', 1)[1])
    s.post(f'/student/attempt/{aid}/submit', full_answers(q))
    page = s.get('/student/progress?view=assessments').text            # 2.3: the grade summary is under My assessment results
    assert '100.0%' not in page and 'not marked yet' in page
    q = quiz(content, 'week-01/graded')
    q.results_released = True
    content.commit()
    assert '100.0%' in s.get('/student/progress').text


# ---------------- announcements ----------------

def test_announcements_to_team_with_email(db, login):
    make_user(db, 'teach', role='faculty')
    make_user(db, 'red', team='red')
    make_user(db, 'blue', team='blue')
    t = login('teach')
    t.get('/teacher/announcements')
    t.post('/teacher/announcements', {'title': 'Lab moved', 'body': 'Room 301 today.', 'target': 'team', 'team': 'red', 'send_email': '1'})
    assert 'Lab moved' in login('red').get('/student').text
    assert 'Lab moved' not in login('blue').get('/student').text
    assert [m['To'] for m in mailer.OUTBOX] == ['red@example.edu']
    msg = mailer.OUTBOX[0]
    assert msg.get_body(('html',)).get_content().count('cid:') == 2 and 'Room 301' in msg.get_body(('plain',)).get_content()


# ---------------- sign-up, verification, reset ----------------

def test_signup_domains_verify_and_approval(db, login):
    c = Client()
    c.get('/signup')
    r = c.post('/signup', {'email': 'someone@yahoo.com', 'full_name': 'X', 'password': 'a-good-password', 'confirm': 'a-good-password'})
    assert r.status_code == 400 and 'mbstu.ac.bd' in r.text
    r = c.post('/signup', {'email': 'New.Student@student.mbstu.ac.bd', 'full_name': 'New Student', 'student_id': 'CE99',
                           'password': 'a-good-password', 'confirm': 'a-good-password'})
    assert r.status_code == 200 and 'Check your email' in r.text
    u = db.query(User).filter_by(username='new.student@student.mbstu.ac.bd').one()
    assert not u.active and u.approval == 'pending' and not u.email_verified
    assert len(mailer.OUTBOX) == 1 and mailer.OUTBOX[0]['To'] == 'new.student@student.mbstu.ac.bd'
    assert Client().login('new.student@student.mbstu.ac.bd', 'a-good-password').status_code == 401
    link = link_from(mailer.OUTBOX[0])
    tok = link.split('token=', 1)[1]
    assert 'Confirm my email' in c.get(link).text              # 2.12.14 (S1): opening the link changes nothing
    db.refresh(u)
    assert not u.email_verified
    assert 'Email confirmed' in c.post('/verify', {'token': tok}).text
    assert 'not valid' in c.post('/verify', {'token': tok}).text   # one use only
    make_user(db, 'teach', role='faculty')
    t = login('teach')
    assert 'Sign-ups waiting for approval' in t.get('/teacher/students').text
    t.post(f'/teacher/student/{u.id}/approve')
    assert Client().login('new.student@student.mbstu.ac.bd', 'a-good-password').status_code == 303


def test_signup_links_to_roster_record(db, login):
    make_user(db, 'teach', role='faculty')
    t = login('teach')
    t.get('/teacher/students')
    t.post('/teacher/students/add', {'student_id': 'CE21001', 'full_name': 'Rahim', 'email': 'rahim@gmail.com'})
    c = Client()
    c.get('/signup')
    c.post('/signup', {'email': 'rahim@gmail.com', 'full_name': 'Rahim U', 'password': 'rahims-own-password', 'confirm': 'rahims-own-password'})
    assert db.query(User).filter_by(email='rahim@gmail.com').count() == 1
    # 2.12.14 (S1): the sign-up password is never applied; the mailbox holder chooses the password through the emailed link
    m = Client()
    page = m.get(link_from(mailer.OUTBOX[-1]))
    assert 'Choose your password' in page.text and 'token=' not in str(page.url)
    assert Client().login('rahim@gmail.com', 'rahims-own-password').status_code == 401
    tok = re.search(r'name="token" value="([^"]+)"', page.text).group(1)
    m.post('/reset', {'token': tok, 'new': 'rahims-chosen-password', 'confirm': 'rahims-chosen-password'})
    r = Client().login('rahim@gmail.com', 'rahims-chosen-password')
    assert r.status_code == 303 and r.headers['location'] == '/student'


def test_signup_and_reset_rate_limited_and_expiring(db):
    u = make_user(db, 'stu')
    u.email = 'stu@gmail.com'
    db.commit()
    c = Client()
    c.get('/forgot')
    for _ in range(4):
        c.post('/forgot', {'email': 'stu@gmail.com'})
    assert len(mailer.OUTBOX) == config.MAIL_PER_HOUR           # the 4th request sends nothing
    tok = db.query(EmailToken).filter_by(purpose='reset').first()
    tok.expires_at = now() - timedelta(minutes=1)
    db.commit()
    assert 'not valid' in c.get(link_from(mailer.OUTBOX[0])).text
    link = link_from(mailer.OUTBOX[-1])
    page = c.get(link)
    assert 'Choose a new password' in page.text
    token = link.split('token=')[1]
    r = c.post('/reset', {'token': token, 'new': 'brand-new-password-1', 'confirm': 'brand-new-password-1'})
    assert 'Password changed' in r.text
    assert Client().login('stu', 'brand-new-password-1').status_code == 303
    assert Client().login('stu', PASSWORD).status_code == 401
    assert c.post('/reset', {'token': token, 'new': 'another-password-22', 'confirm': 'another-password-22'}).status_code == 400


def test_email_not_configured(db, monkeypatch):
    monkeypatch.setattr(config, 'MAIL_BACKEND', 'smtp')
    monkeypatch.setattr(config, 'SMTP_PASSWORD', '')
    c = Client()
    assert 'Email is not configured' in c.get('/signup').text
    assert 'Email is not configured' in c.get('/forgot').text
    r = c.post('/signup', {'email': 'a@gmail.com', 'full_name': 'A', 'password': 'a-good-password', 'confirm': 'a-good-password'})
    assert r.status_code == 503 and db.query(User).count() == 0
    with pytest.raises(mailer.EmailNotConfigured):
        mailer.send('a@gmail.com', 's', 'test', who='x')


def test_mail_allowlist(monkeypatch):
    monkeypatch.setattr(config, 'MAIL_ALLOWLIST', ['jahidapon@gmail.com'])
    assert mailer.send('shamim@orangebd.com', 'x', 'test', who='t') == 'skipped'
    assert mailer.send('jahidapon@gmail.com', 'x', 'test', who='t') == 'sent'
    assert [m['To'] for m in mailer.OUTBOX] == ['jahidapon@gmail.com']


# ---------------- daily digest ----------------

def test_digest_schedule_and_test_send(content, monkeypatch):
    from app.web import TZ
    today = now().astimezone(TZ).date()
    assert not digest.due(content)                                   # no semester set
    from app.models import Course
    term = content.get(Course, 1).term                               # 2.1: the term's dates are the course dates
    term.start, term.end = today - timedelta(days=10), today + timedelta(days=60)
    settings.put(content, 'digest', {'time': '00:00', 'recipients': ['shamim@orangebd.com'], 'enabled': True, 'last_sent': None})
    content.commit()
    assert digest.due(content) and digest.semester_week(content) == 2
    # the admin's test send goes only to the admin; the real recipient gets nothing and "last sent" does not move
    assert tasks.send_digest(force=True, to='jahidapon@gmail.com') == 'sent to 1'
    assert [m['To'] for m in mailer.OUTBOX] == ['jahidapon@gmail.com']
    content.expire_all()
    assert settings.get(content, 'digest')['last_sent'] is None
    html = mailer.OUTBOX[0].get_body(('html',)).get_content()
    assert 'Daily Digest' in html and 'cid:' in html
    term.start = today + timedelta(days=1)
    content.commit()
    assert not digest.due(content)                                   # before the semester


def test_admin_settings_page(db, login):
    make_user(db, 'boss', role='admin')
    b = login('boss')
    page = b.get('/teacher/settings').text
    assert 'shamim@orangebd.com' in page and '08:00' in page
    b.post('/teacher/settings', {'start': '2027-01-10', 'end': '2027-05-30', 'time': '07:30', 'recipients': 'shamim@orangebd.com', 'enabled': '1'})
    db.expire_all()
    assert settings.get(db, 'digest')['time'] == '07:30'
    assert settings.get(db, 'semester') == {'start': None, 'end': None}     # 2.1: dates belong to the term, not to this form
    assert 'Daily Digest' in b.get('/admin/email/preview/digest').text
    assert not mailer.OUTBOX                                         # previewing sends nothing


# ---------------- AI ----------------

def _practice_attempt(content, login, key='week-01/practice-1'):
    make_user(content, 'stu')
    s = login('stu')
    p = unlock(content, key)
    form = full_answers(p)
    form['q_p01'] = '0'                                              # one wrong answer
    r = s.post(f'/student/practice/{p.id}', form)
    return s, p, int(r.headers['location'].rsplit('/', 1)[1])


def test_ai_assessment_draft_then_accept(content, login, fake_ai):
    s, p, aid = _practice_attempt(content, login)
    make_user(content, 'teach', role='faculty')
    t = login('teach')
    att = content.get(Attempt, aid)
    open_ans = [a for a in att.answers if a.status == 'manual'][0]
    t.get(f'/teacher/attempt/{aid}')
    t.post(f'/teacher/answer/{open_ans.id}/ai')
    assert content.query(AIJob).count() == 0                          # off for this quiz: refused
    t.get(f'/teacher/quiz/{p.id}')
    t.post(f'/teacher/quiz/{p.id}/ai', {'enabled': '1', 'mode': 'draft'})
    t.post(f'/teacher/answer/{open_ans.id}/ai')
    content.expire_all()
    a = content.get(Attempt, aid)
    ans = next(x for x in a.answers if x.id == open_ans.id)
    assert ans.ai_points == 1.5 and ans.manual_points is None and a.needs_grading and 'fake-model' in ans.ai_model
    assert 'AI score' in t.get(f'/teacher/attempt/{aid}').text
    t.post(f'/teacher/answer/{ans.id}/ai-accept')
    content.expire_all()
    a = content.get(Attempt, aid)
    assert not a.needs_grading and next(x for x in a.answers if x.id == ans.id).manual_points == 1.5
    acts = [x.action for x in content.query(AuditLog).order_by(AuditLog.id)]
    assert 'ai_assess_answer' in acts and 'ai_accept' in acts and 'ai_settings' in acts


def test_ai_final_mode_on_task(content, login, fake_ai, monkeypatch):
    stu = make_user(content, 'stu')
    make_user(content, 'teach', role='faculty')
    t = Task(course_id=1, title='Essay', description='Explain ownership.', max_points=2, ai_enabled=True, ai_mode='final', rubric='1 point each.')
    content.add(t)
    content.commit()
    s = login('stu')
    s.get(f'/student/task/{t.id}')
    s.post(f'/student/task/{t.id}', {'text': 'People own changes.'}, files=[('files', ('notes.md', b'# notes\nmore text', 'text/markdown'))])
    sub = content.query(Submission).one()
    te = login('teach')
    te.get(f'/teacher/submission/{sub.id}')
    te.post(f'/teacher/submission/{sub.id}/ai')                  # 2.12.14 (S7): an uncalibrated model only drafts
    content.expire_all()
    sub = content.get(Submission, sub.id)
    assert sub.grade is None and sub.ai_score == 1.5
    from app.assist import grading
    monkeypatch.setattr(grading, 'calibrated', lambda model: (True, 'passed'))
    te.post(f'/teacher/submission/{sub.id}/ai')                  # a calibrated model may write the final mark
    content.expire_all()
    sub = content.get(Submission, sub.id)
    assert sub.grade == 1.5 and sub.ai_score == 1.5 and sub.graded_at and sub.feedback
    prompt = fake_ai[-1][1]['messages'][1]['content']
    assert 'People own changes.' in prompt and 'notes.md' in prompt and '1 point each.' in prompt
    te.post(f'/teacher/submission/{sub.id}/grade', {'grade': '2', 'feedback': 'Teacher override'})   # still overridable
    content.expire_all()
    assert content.get(Submission, sub.id).grade == 2
    te.post(f'/teacher/submission/{sub.id}/ai-feedback')
    assert 'A short, kind explanation.' in te.get(f'/teacher/submission/{sub.id}').text
    assert stu.id == sub.user_id


def test_explain_my_mistake_practice_only(content, login, fake_ai):
    s, p, aid = _practice_attempt(content, login)
    page = s.get(f'/student/attempt/{aid}').text
    assert 'Explain my mistake' in page
    s.post(f'/student/attempt/{aid}/explain/p01')
    assert 'A short, kind explanation.' in s.get(f'/student/attempt/{aid}').text
    assert s.post(f'/student/attempt/{aid}/explain/p02').status_code == 404     # answered right
    q = unlock(content, 'week-01/graded')
    gid = int(s.post(f'/student/quiz/{q.id}/start').headers['location'].rsplit('/', 1)[1])
    s.post(f'/student/attempt/{gid}/submit', {})
    assert s.post(f'/student/attempt/{gid}/explain/q01').status_code == 400       # not for graded quizzes


def test_question_drafts_are_validated(db, login, fake_ai):
    make_user(db, 'teach', role='faculty')
    t = login('teach')
    t.get('/teacher/ai/questions')
    r = t.post('/teacher/ai/questions', {'week': '1', 'n': '3', 'material': 'Git records changes. People decide.', 'types': ['single', 'true_false']})
    jid = int(r.headers['location'].rsplit('/', 1)[1])
    page = t.get(f'/teacher/ai/questions/{jid}').text
    assert 'What does Git record?' in page and 'Left out' in page
    raw = t.get(f'/teacher/ai/questions/{jid}/draft.json')
    draft = json.loads(raw.text)
    assert 'questions' in draft, raw.text[:300]
    from app import quizfmt
    assert len(draft['questions']) == 2 and not quizfmt.validate(draft, 'practice')[0]


def test_similarity_check(content, login, fake_ai):
    t = Task(course_id=1, title='Essay', description='x', max_points=10)
    content.add(t)
    content.commit()
    for name, text in (('ann', 'the quick brown fox jumps over the lazy dog'), ('ben', 'the quick brown fox jumps over the lazy dog!'),
                       ('cat', 'zzzz qqqq 1234 ####')):
        make_user(content, name)
        c = login(name)
        c.get(f'/student/task/{t.id}')
        c.post(f'/student/task/{t.id}', {'text': text})
    make_user(content, 'teach', role='faculty')
    te = login('teach')
    te.get(f'/teacher/task/{t.id}')
    te.post(f'/teacher/task/{t.id}/similarity')
    job = tasks.latest_job(content, 'similarity', f'task:{t.id}')
    content.refresh(job)
    top = job.result['pairs'][0]
    assert {top['a'], top['b']} == {'Ann', 'Ben'} and top['flag'] and job.result['checked'] == 3
    assert 'look closer' in te.get(f'/teacher/task/{t.id}').text


def test_at_risk_explanation_and_ai_down(content, login, fake_ai, monkeypatch):
    s = make_user(content, 'stu')
    make_user(content, 'teach', role='faculty')
    te = login('teach')
    page = te.get('/teacher/analysis').text
    assert 'Stu' in page and 'has never logged in' in page
    stu = content.get(User, s.id)
    stu.last_login_at = now() - timedelta(days=9)
    content.commit()
    assert 'no login for 7 days' in te.get('/teacher/analysis').text
    te.post(f'/teacher/at-risk/{s.id}/explain')
    assert 'A short, kind explanation.' in te.get('/teacher/analysis').text

    def down(url, payload, timeout):
        raise ai.AIUnavailable('the local model did not answer (connection refused)')
    monkeypatch.setattr(ai, '_post', down)
    te.post(f'/teacher/at-risk/{s.id}/explain')
    job = tasks.latest_job(content, 'at_risk', f'user:{s.id}')
    content.refresh(job)
    assert job.status == 'failed' and 'did not answer' in job.error


def test_digest_ai_summary(content, fake_ai):
    data = digest.build(content, use_ai=True)
    assert data['summary'] == 'A short, kind explanation.' and 'AI draft' in data['summary_source']


def test_analysis_and_progress_pages_render_charts(content, login):
    s, p, aid = _practice_attempt(content, login)
    page = s.get('/student/progress').text                             # 2.3: one view, one chart, a dropdown for the rest
    assert page.count('class="an-chart"') == 1 and 'id="mp-view"' in page and 'My learning progress' in page
    assert 'an-find' not in page and 'Choose a student' not in page    # no faculty controls
    make_user(content, 'teach', role='faculty')
    t = login('teach')
    page = t.get('/teacher/analysis').text
    assert 'data-chart="line"' in page and t.get('/static/charts.js').status_code == 200
