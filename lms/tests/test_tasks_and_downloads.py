"""Home tasks, uploads (size, type, count), CSV import and every download."""
import csv
import io
import zipfile
from datetime import timedelta

from app import config
from app.models import Quiz, Submission, Task, User, now
from conftest import make_user


def task(db, **kw):
    t = Task(course_id=1, title=kw.pop('title', 'Write a problem statement'), description='Do it.', week=kw.pop('week', 1), **kw)
    db.add(t)
    db.commit()
    return t


def f(name, size=100, content=None):
    return ('files', (name, content if content is not None else b'x' * size, 'application/octet-stream'))


def test_submit_text_and_files_then_teacher_grades(db, login):
    stu = make_user(db, 'stu')
    make_user(db, 'teach', role='faculty')
    t = task(db, max_points=10)
    s = login('stu')
    s.get(f'/student/task/{t.id}')
    r = s.post(f'/student/task/{t.id}', {'text': 'My answer'}, files=[f('report.pdf'), f('code.py'), f('notes.md')])
    assert r.status_code == 303
    sub = db.query(Submission).one()
    assert sub.text == 'My answer' and len(sub.files) == 3 and not sub.is_late
    fid = sub.files[0].id
    assert s.get(f'/file/{fid}').content == b'x' * 100
    # teacher sees, downloads and grades it
    te = login('teach')
    assert te.get(f'/file/{fid}').status_code == 200
    te.get(f'/teacher/submission/{sub.id}')
    assert te.post(f'/teacher/submission/{sub.id}/grade', {'grade': '11'}).status_code == 303  # refused: over max
    te.post(f'/teacher/submission/{sub.id}/grade', {'grade': '8.5', 'feedback': 'Clear and short.'})
    db.expire_all()
    assert db.get(Submission, sub.id).grade == 8.5
    page = s.get(f'/student/task/{t.id}')
    assert 'Clear and short.' in page.text and '8.5' in page.text
    # graded work is closed
    assert s.post(f'/student/task/{t.id}', {'text': 'change'}).status_code == 400
    assert stu.id == sub.user_id


def test_upload_limits(db, login):
    make_user(db, 'stu')
    t = task(db)
    s = login('stu')
    s.get(f'/student/task/{t.id}')
    r = s.post(f'/student/task/{t.id}', {'text': 'x'}, files=[f('a.pdf'), f('b.pdf'), f('c.pdf'), f('d.pdf')])
    assert r.status_code == 400 and 'at most 3 files' in r.text
    r = s.post(f'/student/task/{t.id}', {'text': 'x'}, files=[f('virus.exe')])
    assert r.status_code == 400 and 'not allowed' in r.text
    r = s.post(f'/student/task/{t.id}', {'text': 'x'}, files=[f('page.html')])
    assert r.status_code == 400
    r = s.post(f'/student/task/{t.id}', {'text': 'x'}, files=[f('big.zip', config.MAX_FILE_BYTES + 1)])
    assert r.status_code == 400 and 'larger than 10 MB' in r.text
    r = s.post(f'/student/task/{t.id}', {'text': 'x'}, files=[f('empty.txt', 0)])
    assert r.status_code == 400
    assert db.query(Submission).count() == 0
    r = s.post(f'/student/task/{t.id}', {'text': 'x'}, files=[f('ok.zip', config.MAX_FILE_BYTES)])
    assert r.status_code == 303


def test_filename_is_cleaned(db, login):
    make_user(db, 'stu')
    t = task(db)
    s = login('stu')
    s.get(f'/student/task/{t.id}')
    s.post(f'/student/task/{t.id}', {'text': ''}, files=[f('../../etc/pass wd<>.txt')])
    sf = db.query(Submission).one().files[0]
    assert sf.original_name == 'pass wd_.txt' and '..' not in sf.stored_name


def test_resubmit_replaces_files(db, login):
    make_user(db, 'stu')
    t = task(db)
    s = login('stu')
    s.get(f'/student/task/{t.id}')
    s.post(f'/student/task/{t.id}', {'text': 'v1'}, files=[f('a.txt'), f('b.txt')])
    s.post(f'/student/task/{t.id}', {'text': 'v2'})
    db.expire_all()
    sub = db.query(Submission).one()
    assert sub.text == 'v2' and len(sub.files) == 2
    s.post(f'/student/task/{t.id}', {'text': 'v3'}, files=[f('c.txt')])
    db.expire_all()
    sub = db.query(Submission).one()
    assert [x.original_name for x in sub.files] == ['c.txt']


def test_late_policies(db, login):
    make_user(db, 'stu')
    past = now() - timedelta(days=1)
    t_block = task(db, title='blocked', due_at=past, late_policy='block')
    t_pen = task(db, title='penalty', due_at=past, late_policy='penalty', late_penalty=20, max_points=10)
    s = login('stu')
    s.get('/student/tasks')
    assert s.post(f'/student/task/{t_block.id}', {'text': 'late'}).status_code == 400
    assert s.post(f'/student/task/{t_pen.id}', {'text': 'late'}).status_code == 303
    sub = db.query(Submission).one()
    assert sub.is_late
    make_user(db, 'teach', role='faculty')
    te = login('teach')
    te.get(f'/teacher/submission/{sub.id}')
    te.post(f'/teacher/submission/{sub.id}/grade', {'grade': '10'})
    assert '8' in s.get(f'/student/task/{t_pen.id}').text


def test_task_targets_and_privacy(db, login):
    alice = make_user(db, 'alice', team='red')
    make_user(db, 'bob', team='blue')
    t_team = task(db, title='Red only', target='team', target_team='red')
    t_one = task(db, title='Alice only', target='student', target_user_id=alice.id)
    a, b = login('alice'), login('bob')
    assert 'Red only' in a.get('/student/tasks').text and 'Alice only' in a.get('/student/tasks').text
    bt = b.get('/student/tasks').text
    assert 'Red only' not in bt and 'Alice only' not in bt
    assert b.get(f'/student/task/{t_team.id}').status_code == 404
    assert b.post(f'/student/task/{t_one.id}', {'text': 'x'}).status_code == 404
    a.get(f'/student/task/{t_one.id}')
    a.post(f'/student/task/{t_one.id}', {'text': 'mine'}, files=[f('a.txt')])
    fid = db.query(Submission).one().files[0].id
    assert b.get(f'/file/{fid}').status_code == 404


def test_teacher_assigns_task_from_form(db, login):
    make_user(db, 'stu', team='red')
    make_user(db, 'teach', role='faculty')
    te = login('teach')
    te.get('/teacher/tasks')
    r = te.post('/teacher/tasks', {'title': 'Team task', 'week': '2', 'target': 'team', 'team': 'red', 'due_at': '2027-01-10T23:59',
                                   'late_policy': 'allow', 'late_penalty': '0', 'max_points': '10', 'allow_files': '1'})
    assert r.status_code == 303
    t = db.query(Task).one()
    assert t.target_team == 'red' and t.due_at.utcoffset() is not None and t.due_at.hour in (17, 23)
    assert 'Team task' in login('stu').get('/student/tasks').text


def test_csv_import(db, login):
    make_user(db, 'teach', role='faculty')
    make_user(db, 'taken', student_id='S-EXISTS')
    te = login('teach')
    te.get('/teacher/students')
    data = ('student_id,name,email,username,team\n'
            'CE21001,Rahim Uddin,rahim@gmail.com,,red\n'
            'CE21002,Karima Akter,karima@student.mbstu.ac.bd,karima@student.mbstu.ac.bd,blue\n'
            'S-EXISTS,Dup Id,dup@gmail.com,,\n'
            'CE21004,Bad User,bad@yahoo.com,,\n'
            ',No Id,noid@gmail.com,,\n')
    r = te.post('/teacher/students/import', files={'file': ('class.csv', data.encode(), 'text/csv')})
    assert r.status_code == 200
    # 2.16.0: with email working, each new student gets an invitation email instead of a password on screen
    assert '2 invitation emails sent' in r.text and 'class="pw"' not in r.text and 'line 4' in r.text and 'line 5' in r.text and 'line 6' in r.text
    rahim = db.query(User).filter_by(username='rahim@gmail.com').one()
    assert rahim.team == 'red' and rahim.must_change_password and rahim.student_id == 'CE21001'
    bad = te.post('/teacher/students/import', files={'file': ('x.csv', b'id,name\n1,x\n', 'text/csv')})
    assert bad.status_code == 303


def _setup_attempt(db, login):
    stu = make_user(db, 'stu')
    make_user(db, 'teach', role='faculty')
    q = db.query(Quiz).filter_by(key='week-01/practice-1').one()
    q.locked = False
    db.commit()
    s = login('stu')
    s.get(f'/student/quiz/{q.id}')
    from test_quizzes import full_answers
    r = s.post(f'/student/practice/{q.id}', full_answers(q))
    t = task(db)
    s.get(f'/student/task/{t.id}')
    s.post(f'/student/task/{t.id}', {'text': '=HYPERLINK("http://x")'}, files=[f('report.pdf')])
    return stu, q, int(r.headers['location'].rsplit('/', 1)[1]), t, login('teach')


def test_downloads(content, login):
    stu, q, aid, t, te = _setup_attempt(content, login)
    r = te.get(f'/teacher/attempt/{aid}/script.pdf')
    assert r.status_code == 200 and r.content[:4] == b'%PDF' and 'attachment' in r.headers['content-disposition']
    r = te.get(f'/teacher/attempt/{aid}/script.html')
    assert 'Put the five steps' in r.text and 'Key:' in r.text
    r = te.get(f'/teacher/student/{stu.id}/record.pdf')
    assert r.content[:4] == b'%PDF'
    r = te.get(f'/teacher/student/{stu.id}/record.html')
    assert 'HYPERLINK' in r.text
    r = te.get(f'/teacher/quiz/{q.id}/results.csv')
    rows = list(csv.reader(io.StringIO(r.text)))
    assert rows[0][:3] == ['student_id', 'username', 'name'] and rows[1][1] == 'stu'
    z = zipfile.ZipFile(io.BytesIO(te.get(f'/teacher/quiz/{q.id}/scripts.zip').content))
    names = z.namelist()
    assert any(n.endswith('results.csv') for n in names) and any('/scripts/' in n and n.endswith('.html') for n in names)
    z = zipfile.ZipFile(io.BytesIO(te.get(f'/teacher/task/{t.id}/submissions.zip').content))
    names = z.namelist()
    assert any(n.endswith('/report.pdf') for n in names) and any(n.endswith('submissions.csv') for n in names)
    sub_csv = z.read([n for n in names if n.endswith('submissions.csv')][0]).decode()
    assert '=HYPERLINK' not in sub_csv or "'=HYPERLINK" in sub_csv
    r = te.get('/teacher/grades.csv')
    assert r.status_code == 200 and 'student_id' in r.text.splitlines()[0]


def test_dashboards_render(content, login):
    stu, q, aid, t, te = _setup_attempt(content, login)
    d = te.get('/teacher')
    assert d.status_code == 200 and 'Class overview' in d.text and 'uploaded files stored' not in d.text   # 2.11.7: storage is in Admin › System
    assert te.get('/teacher/overview').status_code == 200 and 'Graded quizzes' in te.get('/teacher/overview').text
    for url in ('/teacher/students', f'/teacher/student/{stu.id}', '/teacher/quizzes', f'/teacher/quiz/{q.id}', f'/teacher/attempt/{aid}',
                '/teacher/grading', '/teacher/tasks', f'/teacher/task/{t.id}', '/teacher/audit', f'/teacher/preview/{q.id}'):
        assert te.get(url).status_code == 200, url
    s = login('stu')
    for url in ('/student', '/student/week/1', '/student/tasks', f'/student/task/{t.id}', '/student/feedback', f'/student/quiz/{q.id}'):
        assert s.get(url).status_code == 200, url
    te.get(f'/teacher/student/{stu.id}')
    te.post(f'/teacher/student/{stu.id}/feedback', {'text': 'Keep going', 'week': '1'})
    assert 'new feedback' in s.get('/student').text
    assert 'Keep going' in s.get('/student/week/1').text
