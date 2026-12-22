"""2.12.7 (Q-9): one AI switch per course: Off / Teachers only / Teachers and students."""
from app import ctx, policy, settings
from conftest import make_user

STUDENT_AI = ['/assistant', '/assistant/summary', '/assistant/plan', '/assistant/widget', '/assistant/settings']


def _set(te, aud):
    te.post('/teacher/course/defaults', {'graded_attempts': '1', 'late_penalty': '0', 'ai_help': aud})


def test_existing_courses_keep_their_behaviour(content):
    with ctx.using(1):
        assert policy.ai_audience({'enabled': True, 'features': {}}) == 'all'
        assert policy.ai_audience({'enabled': False}) == 'off'
        assert policy.ai_audience({}) == 'all'                                                     # AC2: no change


def test_teachers_only_hides_ai_from_students_everywhere(content, login):
    make_user(content, 'stu')
    make_user(content, 'teach', role='faculty')
    te, s = login('teach'), login('stu')
    page = s.get('/student').text
    assert 'data-guide-open' in page and '/assistant/plan' in page                                 # on by default
    _set(te, 'teachers')
    with ctx.using(1):
        assert (settings.get(content, 'course_ai') or {}).get('audience') == 'teachers'
    policy.clear()
    page = s.get('/student').text
    assert 'data-guide-open' not in page and '/assistant/plan' not in page and '/assistant/summary' not in page   # AC1
    for url in STUDENT_AI:                                                                         # AC3: no AI route reachable
        assert s.get(url).status_code == 403, url
    assert s.post('/assistant/ask', {'q': 'hello'}).status_code == 403
    assert s.post('/assistant/widget/ask', {'q': 'hello'}).status_code == 403
    assert s.post('/student/attempt/1/explain/q1').status_code in (403, 404)
    assert te.get('/assistant/summary').status_code == 200                                         # teachers keep it
    assert 'data-guide-open' in te.get('/teacher').text


def test_off_turns_ai_off_for_everyone_and_back(content, login):
    make_user(content, 'stu')
    make_user(content, 'teach', role='faculty')
    te, s = login('teach'), login('stu')
    _set(te, 'off')
    policy.clear()
    assert te.get('/assistant/summary').status_code == 403 and s.get('/assistant').status_code == 403
    with ctx.using(1):
        assert policy.ai_on() is False
    page = te.get('/teacher/course').text
    assert 'value="off" checked' in page and 'Advanced: the detailed AI switches' in page
    _set(te, 'all')
    policy.clear()
    assert s.get('/assistant/summary').status_code == 200


def test_admin_ai_pages_are_grouped_under_system(content, login):
    make_user(content, 'boss', role='admin')
    a = login('boss')
    page = a.get('/admin/system').text
    assert 'id="ai"' in page and '/admin/ai-endpoints' in page
    assert 'System › AI' in a.get('/admin/ai').text
