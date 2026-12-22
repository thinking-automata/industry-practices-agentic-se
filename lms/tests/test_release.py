"""Graded results are released by the teacher (score only, or score + answers + explanations), never shown on submit by default,
and never leak indirectly. Plus the one-click AI Assessment of a whole quiz: progress, review, release and one email per student."""
import json
import re
from datetime import timedelta

import pytest

from app import ai, batch, config, logic, mailer, policy
from app.models import AIJob, Attempt, AuditLog, Quiz, User, now
from conftest import make_user
from test_quizzes import full_answers, quiz


@pytest.fixture(autouse=True)
def outbox():
    mailer.OUTBOX.clear()
    yield mailer.OUTBOX


def open_quiz(db, key='week-01/graded', **kw):
    q = quiz(db, key)
    q.locked = False
    for k, v in kw.items():
        setattr(q, k, v)
    db.commit()
    return q


def submit(c, q, data):
    aid = int(c.post(f'/student/quiz/{q.id}/start').headers['location'].rsplit('/', 1)[1])
    c.post(f'/student/attempt/{aid}/submit', data)
    return aid


def wrong_answers(q):
    return {f'q_{x["id"]}': str((x['answer'] + 1) % len(x['options'])) for x in q.content['questions']}


def test_graded_quizzes_default_to_after_release_and_resync_keeps_it(content):
    from app.sync import sync
    g = quiz(content, 'week-01/graded')
    assert g.show_results == 'after_release' and not g.results_released
    assert quiz(content, 'week-01/practice-1').show_results == 'immediate'
    g.show_results = 'immediate'          # a teacher's own choice survives a re-sync
    content.commit()
    sync(content, log=lambda m: None)
    assert quiz(content, 'week-01/graded').show_results == 'immediate'
    assert quiz(content, 'week-02/graded').show_results == 'after_release'


def normalise(html, aid=None):
    html = re.sub(r'name="csrf" value="[^"]+"', '', html)
    html = re.sub(r'data-csrf="[^"]+"', '', html)                 # 2.9: the guide widget carries the session's token too
    html = re.sub(r'\d\d \w\w\w \d{4}, \d\d:\d\d', 'TIME', html)
    if aid:
        html = html.replace(f'/student/attempt/{aid}', '/student/attempt/N')
    return html


def test_unreleased_score_never_leaks_byte_identical(content, login):
    """Two students with the same name submit opposite answers: every student-facing page is identical."""
    q = open_quiz(content)
    pages = {}
    for name, answers in (('best', full_answers(q)), ('worst', wrong_answers(q))):
        u = make_user(content, name)
        u.full_name, u.student_id = 'Same Name', None
        content.commit()
        c = login(name)
        aid = submit(c, q, answers)
        pages[name] = {label: normalise(c.get(p).text, aid) for label, p in
                       (('dash', '/student'), ('week', '/student/week/1'), ('quiz', f'/student/quiz/{q.id}'), ('attempt', f'/student/attempt/{aid}'),
                        ('progress', '/student/progress'), ('feedback', '/student/feedback'), ('tasks', '/student/tasks'))}
        assert 'awaiting release' in pages[name]['progress'] and 'Your teacher will release the results' in pages[name]['attempt']
        for p in pages[name].values():
            assert q.content['questions'][0]['explanation'] not in p
    for p in pages['best']:
        assert pages['best'][p] == pages['worst'][p], p
    scores = sorted(a.score for a in content.query(Attempt))
    assert scores[0] != scores[1]                              # the scores really differ
    assert not mailer.OUTBOX


def test_grades_and_medians_leave_out_unreleased(content, login):
    from app import grades, settings
    settings.put(content, 'weights', [{'key': 'quizzes', 'label': 'Quizzes', 'weight': 100}])
    content.commit()
    q = open_quiz(content)
    s = make_user(content, 'stu')
    submit(login('stu'), q, full_answers(q))
    w, res = grades.compute(content, [s], for_student=True)
    assert res[s.id]['to_date'] is None and res[s.id]['final'] == 0 and res[s.id]['cats']['quizzes']['items'] == []
    w, res = grades.compute(content, [s])                                   # teachers see it
    assert res[s.id]['to_date'] == 100
    from app.routes.student import class_medians
    assert class_medians(content)[1]['graded'] is None
    t = make_user(content, 'teach', role='faculty')
    assert '100%' in login('teach').get('/teacher/overview').text and t           # 2.11.7: Class overview


def test_score_only_then_full_release_then_withdraw(content, login):
    q = open_quiz(content)
    make_user(content, 'stu')
    make_user(content, 'teach', role='faculty')
    s, t = login('stu'), login('teach')
    aid = submit(s, q, full_answers(q))
    expl = q.content['questions'][0]['explanation']
    t.get(f'/teacher/quiz/{q.id}')
    t.post(f'/teacher/quiz/{q.id}/release', {'level': 'score'})
    page = s.get(f'/student/attempt/{aid}').text
    assert '(100%)' in page and expl not in page and 'answers and explanations are not released' in page and '<b>Your answer:</b>' not in page
    t.post(f'/teacher/quiz/{q.id}/release', {'level': 'full'})
    page = s.get(f'/student/attempt/{aid}').text
    assert '(100%)' in page and expl in page and 'Correct answer' in page
    t.post(f'/teacher/quiz/{q.id}/withdraw')
    page = s.get(f'/student/attempt/{aid}').text
    assert '(100%)' not in page and 'Your teacher will release the results' in page
    acts = [x.action for x in content.query(AuditLog)]
    assert acts.count('results_release') == 2 and 'results_withdraw' in acts


def test_scheduled_release(content, login):
    q = open_quiz(content)
    make_user(content, 'stu')
    make_user(content, 'teach', role='faculty')
    s, t = login('stu'), login('teach')
    aid = submit(s, q, full_answers(q))
    t.get(f'/teacher/quiz/{q.id}')
    from app.web import tz
    later = (now() + timedelta(hours=2)).astimezone(tz()).strftime('%Y-%m-%dT%H:%M')
    t.post(f'/teacher/quiz/{q.id}/release', {'level': 'full', 'when': later, 'notify': '1'})
    assert '(100%)' not in s.get(f'/student/attempt/{aid}').text and not mailer.OUTBOX
    content.expire_all()
    g = quiz(content, 'week-01/graded')
    g.release_at = now() - timedelta(minutes=1)                       # the time has come
    content.commit()
    assert '(100%)' in s.get(f'/student/attempt/{aid}').text
    from app import tasks
    assert tasks.due_release_notices() == [g.id]
    assert tasks.notify_release(g.id) == 1 and tasks.due_release_notices() == []


def test_release_email_one_per_student_respects_level(content, login):
    q = open_quiz(content)
    for n in ('ann', 'ben'):
        make_user(content, n)
        c = login(n)
        submit(c, q, wrong_answers(q))
        submit(c, q, wrong_answers(q)) if False else None
    make_user(content, 'teach', role='faculty')
    t = login('teach')
    t.get(f'/teacher/quiz/{q.id}')
    t.post(f'/teacher/quiz/{q.id}/release', {'level': 'score', 'notify': '1'})
    assert sorted(m['To'] for m in mailer.OUTBOX) == ['ann@example.edu', 'ben@example.edu']
    body = mailer.OUTBOX[0].get_body(('plain',)).get_content()
    assert 'Score: 0 / 4' in body and 'Correct answer' not in body and 'শুধু Score release' in body
    mailer.OUTBOX.clear()
    t.post(f'/teacher/quiz/{q.id}/release', {'level': 'full', 'notify': '1'})
    body = mailer.OUTBOX[0].get_body(('plain',)).get_content()
    assert len(mailer.OUTBOX) == 2 and 'Correct answer' in body


def test_practice_unchanged(content, login):
    make_user(content, 'stu')
    s = login('stu')
    p = open_quiz(content, 'week-01/practice-1')
    r = s.post(f'/student/practice/{p.id}', full_answers(p))
    page = s.get(r.headers['location']).text
    assert p.content['questions'][0]['explanation'] in page and '/ 10' in page


# ---------------- one-click AI Assessment ----------------

@pytest.fixture
def fake_ai(monkeypatch):
    calls = {'n': 0, 'fail': set()}

    def post(url, payload, timeout):
        calls['n'] += 1
        system, user = payload['messages'][0]['content'], payload['messages'][1]['content']
        if any(f in user for f in calls['fail']):
            raise ai.AIUnavailable('the local model did not answer (timeout)')
        if 'mark one student answer' in system:
            content = json.dumps({'score': 1.5, 'feedback': 'Names accountability; add a risk.'})
        elif 'see why a quiz answer is wrong' in system:
            content = json.dumps({'feedback': 'Review ' + re.search(r'Question: (\S+)', user).group(1)[:20] + '.'})
        elif 'short, specific feedback' in system:
            ids = re.findall(r'^\[([\w-]+)\]', user, re.M)
            content = json.dumps({'feedback': {i: f'Review {i}.' for i in ids}, 'summary': 'Good effort; review the basics.'})
        else:
            content = 'Most students missed the ordering question.'
        return {'model': 'fake-model', 'choices': [{'message': {'content': content}}]}
    monkeypatch.setattr(ai, '_post', post)
    monkeypatch.setattr(config, 'LLM_URL', 'http://llm.test')
    return calls


def graded_with_open(content):
    """Use the fixture practice set with an open question as a graded quiz for these tests."""
    q = quiz(content, 'week-01/practice-1')
    q.kind, q.locked, q.show_results, q.max_attempts = 'graded', False, 'after_release', 1
    content.commit()
    return q


def test_ai_batch_review_release(content, login, fake_ai):
    q = graded_with_open(content)
    for n in ('ann', 'ben'):
        make_user(content, n)
        c = login(n)
        data = full_answers(q)
        data['q_p01'] = '0'                                          # one wrong answer each
        submit(c, q, data)
    make_user(content, 'teach', role='faculty')
    t = login('teach')
    page = t.get(f'/teacher/quiz/{q.id}').text
    assert 'ai-orange' in page and 'AI Assessment' in page
    t.post(f'/teacher/quiz/{q.id}/ai-batch')
    job = content.query(AIJob).filter_by(kind='batch').one()
    st = t.get(f'/teacher/ai-batch/{job.id}/status').json()
    # 2 written answers + 1 distinct wrong answer (both gave the same) + 2 summaries + class summary
    assert st['state'] == 'done' and st['total'] == 6 and st['done'] == st['total'] and st['percent'] == 100 and not st['failed']
    assert any('marked an open answer' in l for l in st['log']) and any('2 students gave this answer' in l for l in st['log'])
    content.expire_all()
    a = content.query(Attempt).order_by(Attempt.id).first()
    open_ans = [x for x in a.answers if x.status == 'manual'][0]
    assert open_ans.ai_points == 1.5 and open_ans.manual_points is None and 'fake-model' in open_ans.ai_model
    assert a.ai_summary.startswith('You scored ') and 'Review:' in a.ai_summary
    p01 = next(x for x in a.answers if x.question_id == 'p01')
    assert p01.ai_feedback.startswith('Review ') and p01.ai_model and 'fake-model' in p01.ai_model
    # nothing reaches students before release
    s = login('ann')
    res = s.get(f'/student/attempt/{a.id}').text
    assert p01.ai_feedback not in res and 'You scored' not in res and '/ 10' not in res and not mailer.OUTBOX
    rev = t.get(f'/teacher/quiz/{q.id}/ai-review').text
    assert 'Most students missed' in rev and 'Release results and send feedback to students' in rev
    # the teacher overrides one AI mark, then accepts the rest
    t.post(f'/teacher/quiz/{q.id}/ai-review', {f'pts_{open_ans.id}': '2', 'accept_all': '1'})
    content.expire_all()
    a = content.get(Attempt, a.id)
    other = content.query(Attempt).order_by(Attempt.id).all()[1]
    assert next(x for x in a.answers if x.id == open_ans.id).manual_points == 2
    assert next(x for x in other.answers if x.status == 'manual').manual_points == 1.5 and not other.needs_grading
    assert a.feedback.startswith('You scored ')
    log = content.query(AuditLog).filter_by(action='ai_review_accept_all').one()
    assert log.detail['changes'][0]['ai'] == 1.5 and log.detail['changes'][0]['to'] == 2
    t.post(f'/teacher/quiz/{q.id}/release', {'level': 'full', 'notify': '1'})
    assert sorted(m['To'] for m in mailer.OUTBOX) == ['ann@example.edu', 'ben@example.edu']
    body = [m for m in mailer.OUTBOX if m['To'] == 'ann@example.edu'][0].get_body(('plain',)).get_content()
    assert p01.ai_feedback in body and 'You scored' in body and 'Score: 9 / 10' in body
    res = s.get(f'/student/attempt/{a.id}').text
    assert p01.ai_feedback in res and '9 / 10' in res


def test_ai_batch_failures_retry_and_cancel(content, login, fake_ai, monkeypatch):
    q = graded_with_open(content)
    make_user(content, 'ann')
    submit(login('ann'), q, full_answers(q))
    make_user(content, 'teach', role='faculty')
    t = login('teach')
    fake_ai['fail'].add('Student answer:')                             # every open-answer call fails
    t.get(f'/teacher/quiz/{q.id}')
    t.post(f'/teacher/quiz/{q.id}/ai-batch')
    job = content.query(AIJob).filter_by(kind='batch').one()
    st = t.get(f'/teacher/ai-batch/{job.id}/status').json()
    assert st['state'] == 'done' and len(st['failed']) == 1 and 'timeout' in st['failed'][0]['error']
    assert 'Retry 1 failed' in t.get(f'/teacher/quiz/{q.id}').text
    fake_ai['fail'].clear()
    t.post(f'/teacher/ai-batch/{job.id}/retry')
    content.expire_all()
    st = t.get(f'/teacher/ai-batch/{job.id}/status').json()
    assert not st['failed'] and content.query(Attempt).one().answers[-1].ai_points == 1.5
    monkeypatch.setattr(batch, 'cancelled', lambda jid: True)
    t.post(f'/teacher/quiz/{q.id}/ai-batch')
    job2 = content.query(AIJob).filter_by(kind='batch').order_by(AIJob.id.desc()).first()
    st = t.get(f'/teacher/ai-batch/{job2.id}/status').json()
    assert st['state'] == 'cancelled' and st['done'] == 0


def test_ai_batch_on_task_publishes_only_on_accept(content, login, fake_ai):
    from app.models import Submission, Task
    task = Task(course_id=1, title='Essay', description='Explain ownership.', max_points=2, rubric='1 point each.')
    content.add(task)
    content.commit()
    make_user(content, 'ann')
    s = login('ann')
    s.get(f'/student/task/{task.id}')
    s.post(f'/student/task/{task.id}', {'text': 'People own changes.'})
    make_user(content, 'teach', role='faculty')
    t = login('teach')
    t.get(f'/teacher/task/{task.id}')
    t.post(f'/teacher/task/{task.id}/ai-batch')
    content.expire_all()
    sub = content.query(Submission).one()
    assert sub.ai_score == 1.5 and sub.grade is None
    assert '1.5' not in s.get(f'/student/task/{task.id}').text.split('My submission')[1].split('<footer')[0]   # not the version number
    t.get(f'/teacher/task/{task.id}/ai-review')
    t.post(f'/teacher/task/{task.id}/ai-review', {'publish': '1', f'grade_{sub.id}': '1.5', f'fb_{sub.id}': 'Good.'})
    assert '1.5 / 2' in s.get(f'/student/task/{task.id}').text


def test_batch_permissions(content, login):
    q = quiz(content, 'week-01/graded')
    make_user(content, 'stu')
    s = login('stu')
    assert s.post(f'/teacher/quiz/{q.id}/ai-batch').status_code == 403
    assert s.get(f'/teacher/quiz/{q.id}/ai-review').status_code == 403


def test_ai_batch_quick_mode_skips_student_feedback(content, login, fake_ai):
    q = graded_with_open(content)
    make_user(content, 'ann')
    submit(login('ann'), q, full_answers(q))
    make_user(content, 'teach', role='faculty')
    t = login('teach')
    t.get(f'/teacher/quiz/{q.id}')
    t.post(f'/teacher/quiz/{q.id}/ai-batch', {'quick': '1'})
    job = content.query(AIJob).filter_by(kind='batch').one()
    st = t.get(f'/teacher/ai-batch/{job.id}/status').json()
    assert st['state'] == 'done' and st['total'] == 3 and job.params['quick']           # one open answer + summary + class summary
    content.expire_all()
    assert all(x.ai_feedback is None for x in content.query(Attempt).one().answers if x.status != 'manual')


def test_release_refused_while_written_answers_unmarked(content, login, fake_ai):
    q = graded_with_open(content)
    make_user(content, 'ann')
    s = login('ann')
    aid = submit(s, q, full_answers(q))
    make_user(content, 'teach', role='faculty')
    t = login('teach')
    t.get(f'/teacher/quiz/{q.id}')
    t.post(f'/teacher/quiz/{q.id}/release', {'level': 'full', 'notify': '1'})
    assert 'Your teacher will release the results' in s.get(f'/student/attempt/{aid}').text and not mailer.OUTBOX
    t.post(f'/teacher/quiz/{q.id}/release', {'level': 'full', 'force': '1'})
    assert 'Your teacher will release the results' not in s.get(f'/student/attempt/{aid}').text


def test_plain_text_email_is_not_html_escaped():
    msg = mailer.build('a@gmail.com', 'x', 'announcement', title="Don't panic", body='Room <301> & lab', author="O'Neil", when='today')
    text = msg.get_body(('plain',)).get_content()
    assert "Don't panic" in text and 'Room <301> & lab' in text and '&#39;' not in text
    html = msg.get_body(('html',)).get_content()
    assert '&lt;301&gt;' in html
