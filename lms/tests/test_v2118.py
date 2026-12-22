"""2.11.8 (QW-8): the rubric is shown to students unless hidden; each teacher's private comment bank."""
from app.models import BankComment, Task
from conftest import make_user


def _task(db, **kw):
    t = Task(course_id=1, title='Gate 1', description='Write the problem statement.', max_points=10,
             rubric='- States the problem (4)\n- Names the users (3)\n- Evidence (3)', **kw)
    db.add(t)
    db.commit()
    return t


def test_students_see_the_rubric_unless_hidden(content, login):
    make_user(content, 'stu')
    make_user(content, 'teach', role='faculty')
    t = _task(content)
    s = login('stu')
    assert 'How this is marked (rubric)' in s.get(f'/student/task/{t.id}').text and 'Names the users' in s.get(f'/student/task/{t.id}').text
    te = login('teach')
    assert 'students see it; tick to hide' in te.get('/teacher/tasks').text
    te.post(f'/teacher/task/{t.id}/ai', {'rubric': t.rubric, 'rubric_hidden': '1', 'mode': 'draft'})
    content.expire_all()
    assert content.get(Task, t.id).rubric_hidden and content.get(Task, t.id).rubric
    page = s.get(f'/student/task/{t.id}').text
    assert 'Names the users' not in page and 'How this is marked' not in page                 # hidden
    te.post(f'/teacher/task/{t.id}/ai', {'rubric': t.rubric, 'mode': 'draft'})                  # untick: shown again
    assert 'Names the users' in s.get(f'/student/task/{t.id}').text


def test_comment_bank_is_private_and_editable(content, login):
    make_user(content, 'stu')
    make_user(content, 'teach', role='faculty')
    make_user(content, 'other', role='faculty')
    a, b, s = login('teach'), login('other'), login('stu')
    r = a.post('/bank/comments', {'text': 'Good structure; add evidence for each claim.'})
    cid = r.json()['comment']['id']
    assert a.post('/bank/comments', {'text': 'Good structure; add evidence for each claim.'}).json()['existed']
    assert a.post('/bank/comments', {'text': 'x'}).status_code == 400
    assert [c['text'] for c in a.get('/bank/comments?q=evidence').json()['comments']] == ['Good structure; add evidence for each claim.']
    assert a.get('/bank/comments?q=nothing-like-this').json()['comments'] == []
    assert b.get('/bank/comments').json()['comments'] == []                                    # private to its owner
    assert b.post(f'/bank/comments/{cid}/delete').status_code == 404 and b.post(f'/bank/comments/{cid}/used').status_code == 404
    assert s.get('/bank/comments').status_code == 403                                          # not for students
    a.post(f'/bank/comments/{cid}/used')
    assert content.get(BankComment, cid).used == 1
    a.post(f'/bank/comments/{cid}/delete')
    content.expire_all()
    assert content.get(BankComment, cid) is None


def test_bank_is_offered_on_feedback_boxes_only_to_staff(content, login):
    from test_tasks_and_downloads import _setup_attempt
    stu, q, aid, t, te = _setup_attempt(content, login)
    page = te.get(f'/teacher/attempt/{aid}').text
    assert 'data-bank="1"' in page and '/static/bank.js' in page                               # AC3: a plain textarea, editable
    assert '/static/bank.js' not in login(stu.username).get('/student').text
