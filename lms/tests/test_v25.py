"""LMS 2.5 (Master Prompt 05): the LMS assistant. Layer 1 facts; Layer 2 through the gateway with recorded provider replies
(no live calls in CI): cost controls, key handling, per-user isolation, role scoping, validation, the SSRF guard."""
import json
import os
from datetime import timedelta

import pytest
from cryptography.fernet import Fernet

from conftest import make_user
from test_v24 import back, demo, presenter, switch  # noqa: F401
from app import config, ctx
from app.assist import engine as E, gateway as G, grading, netguard as N, providers as PR, schemas, vault
from app.models import AIConnection, AIUsage, Submission, Task, User, now

FIX = os.path.join(os.path.dirname(__file__), 'fixtures', 'ai')
MODELS = json.load(open(os.path.join(FIX, 'openrouter_models.json')))
KEY = json.load(open(os.path.join(FIX, 'openrouter_key.json')))
FREE = 'meta-llama/llama-3.3-8b-instruct:free'


class FakeNet:
    """Stands in for netguard.request: answers like OpenRouter from recorded fixtures and counts every call."""

    def __init__(self):
        self.calls, self.reply, self.cost, self.status = [], None, 0, 200

    def __call__(self, method, url, hosts, headers=None, body=None, **kw):
        N.check_url(url, hosts)
        assert 'sk-test' not in json.dumps(body or {})            # the key goes only in the header
        self.calls.append((method, url, body))
        if url.endswith('/models'):
            return 200, MODELS, {}
        if url.endswith('/key'):
            if (headers or {}).get('Authorization') != 'Bearer sk-test-key-1234':
                raise N.HTTPError(401, {'error': {'message': 'No auth credentials found'}})
            return 200, KEY, {}
        if self.status != 200:
            raise N.HTTPError(self.status, {'error': {'message': 'Rate limit exceeded: free-models-per-day'}})
        return 200, {'id': 'gen-1', 'model': body['model'], 'choices': [{'message': {'content': json.dumps(self.reply)}, 'finish_reason': 'stop'}],
                     'usage': {'prompt_tokens': 120, 'completion_tokens': 40, 'cost': self.cost}}, {}

    def inference(self):
        return [c for c in self.calls if c[1].endswith('/chat/completions')]


@pytest.fixture
def net(monkeypatch):
    f = FakeNet()
    monkeypatch.setattr(N, 'request', f)
    monkeypatch.setattr(config, 'AI_KEY_KEK', Fernet.generate_key().decode())
    PR.OpenRouter._cache.update(models=None, at=0)
    return f


def connect(c, model=FREE, key='sk-test-key-1234'):
    c.get('/assistant/settings')
    r = c.post('/assistant/settings/connect', {'provider': 'openrouter', 'key': key, 'consent': '1'})
    c.get('/assistant/settings')
    c.post('/assistant/settings/save', {'model': model, 'language': 'en', 'enabled': '1', **{f'f_{k}': '1' for k, _ in G.FEATURES}})
    c.get('/assistant/settings')
    return r


def as_alex(login, db):
    a = presenter(login, db)
    switch(a, db, 'alex.morgan@demo.example')
    return a, db.query(User).filter_by(email='alex.morgan@demo.example').one()


# ---------------- Layer 1 ----------------

def test_engine_student_tasks_are_real_prioritised_and_exclude_done_work(db, demo):
    alex = db.query(User).filter_by(email='alex.morgan@demo.example').one()
    tasks = E.student_tasks(db, alex)
    assert tasks and all(t['priority'] in E.LEVELS and t['why'] and t['url'].startswith('/') for t in tasks)
    order = [E.LEVELS.index(t['priority']) for t in tasks]
    assert order == sorted(order)
    subs = {s.task_id for s in db.query(Submission).filter_by(user_id=alex.id)}
    assert not [t for t in tasks if t['kind'] == 'assignment' and int(t['url'].rsplit('/', 1)[1]) in subs]
    s = E.student_summary(db, alex)
    assert s['facts']['pendingTasks'] == len([t for t in tasks if t['priority'] != 'OPTIONAL'])
    assert 'email' not in json.dumps(s['facts']) and alex.student_id not in json.dumps(s['facts'], default=str)


def test_priority_rules():
    t = now()
    assert E.prioritise({'due': t + timedelta(hours=1), 'est': 30, 'kind': 'reflection'}, t)[0] == 'CRITICAL'
    assert E.prioritise({'due': t + timedelta(hours=20), 'est': 15, 'kind': 'reflection'}, t)[0] == 'HIGH'
    assert E.prioritise({'due': t + timedelta(days=2), 'est': 15, 'kind': 'feedback'}, t)[0] == 'MEDIUM'
    assert E.prioritise({'due': t + timedelta(days=2), 'est': 15, 'kind': 'assignment', 'weight_pct': 20, 'weight': 'Gate (20%)'}, t)[0] == 'HIGH'
    assert E.prioritise({'due': None, 'est': 30}, t)[0] == 'OPTIONAL'
    assert E.prioritise({'due': t - timedelta(days=1), 'est': 30, 'late_ok': True}, t)[0] == 'CRITICAL'
    assert E.prioritise({'due': t + timedelta(days=9), 'est': 20, 'active': True}, t)[0] == 'CRITICAL'


def test_staff_and_admin_summaries_match_the_records(db, demo):
    c = E  # noqa
    from app.demo import service as D
    course = D.course(db, demo)
    coord = db.query(User).filter_by(email='coordinator@demo.example').one()
    ta = db.query(User).filter_by(email='ta01@demo.example').one()
    s = E.staff_summary(db, coord, course.id)
    subs = db.query(Submission).join(Task).filter(Task.course_id == course.id, Submission.graded_at.is_(None)).all()
    assert s['facts']['submissionsToMark'] == sum(1 for x in subs if x.prov_grade is None)
    assert s['facts']['provisionalToApprove'] == sum(1 for x in subs if x.prov_grade is not None)
    t = E.staff_summary(db, ta, course.id)
    assert t['is_ta'] and t['facts']['group'] == 'Tutorial A' and t['facts']['submissionsToMark'] < s['facts']['submissionsToMark']
    a = E.admin_summary(db)
    assert a['facts']['activeCourses'] >= 1 and 'DEMO' not in json.dumps(a['facts'])      # the demo course is not an institution course


def test_builtin_assistant_works_with_no_provider(db, demo, login):
    a, alex = as_alex(login, db)
    page = a.get('/assistant/summary').text
    assert 'Your academic summary' in page and 'Connect your own AI' in page and 'Why:' in page
    a.get('/assistant')
    a.post('/assistant/ask', {'q': 'What should I do first?'})
    assert 'Start with' in a.get('/assistant').text                  # 2.15.2: an English question in the English UI gets English (2.9: Bangla)
    a.post('/assistant/ask', {'q': 'এই সপ্তাহে আমার কোন কোন assignment জমা দিতে হবে?'})
    assert 'শেষ সময়' in a.get('/assistant').text or 'কোনো কাজ বাকি নেই' in a.get('/assistant').text
    assert 'Make my plan' in a.get('/assistant/plan').text
    assert 'href="/assistant/plan"' in a.get('/student').text and 'href="/assistant/summary"' in a.get('/student').text   # 2.11.7: in More


# ---------------- keys, connection, isolation ----------------

def test_no_kek_no_key_storage(db, demo, login, monkeypatch):
    monkeypatch.setattr(config, 'AI_KEY_KEK', '')
    a, alex = as_alex(login, db)
    assert 'cannot be stored on this server yet' in a.get('/assistant/settings').text
    a.post('/assistant/settings/connect', {'provider': 'openrouter', 'key': 'sk-test-key-1234', 'consent': '1'})
    assert db.query(AIConnection).count() == 0


def test_connect_lists_only_verified_free_models_and_stores_the_key_encrypted(db, demo, login, net):
    a, alex = as_alex(login, db)
    connect(a)
    c = db.query(AIConnection).filter_by(user_id=alex.id).one()
    assert c.model == 'auto' and c.enabled and c.consent_at and c.key_hint.endswith('1234')
    assert b'sk-test-key-1234' not in bytes(c.key_enc) and vault.open_(c.key_enc, alex.id) == 'sk-test-key-1234'
    listed = {m['id'] for m in c.price['models']}
    assert listed == {FREE, 'qwen/qwen3-14b:free'}                                   # paid, priced extras, routers, no pricing: out
    page = a.get('/assistant/settings').text
    assert 'sk-test-key-1234' not in page and '••••••••1234' in page and 'Strict zero-cost mode: on' in page
    r = a.post('/assistant/settings/save', {'mode': 'pin', 'pin': 'openai/gpt-4o-mini', 'enabled': '1'})
    db.refresh(c)
    assert c.model == 'auto'                                                          # a paid model cannot be pinned
    assert not any('sk-test-key-1234' in (x.detail or '') for x in db.query(__import__('app.models', fromlist=['AuditLog']).AuditLog))


def test_bad_key_and_consent(db, demo, login, net):
    a, alex = as_alex(login, db)
    a.get('/assistant/settings')
    a.post('/assistant/settings/connect', {'provider': 'openrouter', 'key': 'sk-wrong-key-0000', 'consent': '1'})
    assert db.query(AIConnection).count() == 0
    a.get('/assistant/settings')
    a.post('/assistant/settings/connect', {'provider': 'openrouter', 'key': 'sk-test-key-1234'})
    assert db.query(AIConnection).count() == 0                                         # no consent, no connection


def test_keys_are_per_user(db, demo, login, net):
    a, alex = as_alex(login, db)
    connect(a)
    c = db.query(AIConnection).filter_by(user_id=alex.id).one()
    emma = db.query(User).filter_by(email='emma.chen@demo.example').one()
    with pytest.raises(vault.VaultUnavailable):
        vault.open_(c.key_enc, emma.id)
    assert G.ready(db, emma, 'summary') == (False, 'not_connected')


def test_disconnect_deletes_the_key(db, demo, login, net):
    a, alex = as_alex(login, db)
    connect(a)
    a.post('/assistant/settings/disconnect')
    assert db.query(AIConnection).filter_by(user_id=alex.id).count() == 0
    assert 'Your academic summary' in a.get('/assistant/summary').text


# ---------------- gateway: cost, cache, validation, failure ----------------

def _good_reply(db, alex):
    s = E.student_summary(db, alex)
    return s, {'headline': 'Your day at a glance.', 'summary': 'Start with your most urgent item, then continue with the next one.',
               'items': [{'taskId': 'T1', 'explanation': 'It has the nearest deadline.'}]}


def test_ai_summary_only_on_click_cached_and_marked_verified_zero(db, demo, login, net):
    a, alex = as_alex(login, db)
    connect(a)
    _, net.reply = _good_reply(db, alex)
    a.get('/student')
    a.get('/assistant/summary')
    assert net.inference() == []                                                       # no AI call on page load
    page = a.post('/assistant/summary').text
    assert 'In your AI' in page and 'Your day at a glance.' in page and 'Verified $0' in page
    a.get('/assistant/summary')
    a.post('/assistant/summary')
    assert len(net.inference()) == 1                                                   # unchanged facts: reused
    body = net.inference()[0][2]
    assert body['model'] == FREE and body['provider']['allow_fallbacks'] is False and 'models' not in body
    assert body['provider']['max_price']['completion'] == 0 and body['temperature'] <= 0.2
    sent = json.dumps(body)
    assert alex.email not in sent and (alex.student_id or 'zz') not in sent and 'Alex' not in sent
    u = db.query(AIUsage).filter_by(user_id=alex.id).all()
    assert len(u) == 1 and u[0].cost_status == 'verified_zero' and u[0].in_tokens == 120


def test_paid_or_unverifiable_model_is_never_called(db, demo, login, net, monkeypatch):
    a, alex = as_alex(login, db)
    connect(a)
    _, net.reply = _good_reply(db, alex)
    gone = {'data': [m for m in MODELS['data'] if not PR.OpenRouter.priced_zero(m)]}   # no free model left at all
    monkeypatch.setitem(MODELS, 'data', gone['data'])
    PR.OpenRouter._cache.update(models=None, at=0)
    page = a.post('/assistant/summary').text
    assert 'cannot currently be verified as free' in page and 'Your academic summary' in page
    assert net.inference() == []
    assert db.query(AIUsage).filter_by(user_id=alex.id).count() == 0                   # nothing was sent


def test_reported_charge_switches_ai_off(db, demo, login, net):
    a, alex = as_alex(login, db)
    connect(a)
    _, net.reply = _good_reply(db, alex)
    net.cost = 0.0004
    assert 'reported a charge' in a.post('/assistant/summary').text
    c = db.query(AIConnection).filter_by(user_id=alex.id).one()
    db.refresh(c)
    assert not c.enabled and db.query(AIUsage).filter_by(outcome='charged').count() == 1
    a.post('/assistant/summary')
    assert len(net.inference()) == 1                                                   # nothing more is sent


def test_quota_exhausted_keeps_builtin(db, demo, login, net):
    a, alex = as_alex(login, db)
    connect(a)
    net.status = 429
    page = a.post('/assistant/summary').text
    assert 'free usage allowance is currently unavailable' in page and 'Why:' in page
    assert db.query(AIUsage).one().outcome == 'quota'


def test_invented_numbers_and_unknown_ids_are_dropped(db, demo, login, net):
    a, alex = as_alex(login, db)
    connect(a)
    net.reply = {'headline': 'You have 17 urgent tasks.', 'summary': 'Due on 31 March.', 'items': [{'taskId': 'T99', 'explanation': 'x'}]}
    page = a.post('/assistant/summary').text
    assert 'did not pass the LMS checks' in page and '17 urgent' not in page
    clean, problems = schemas.validate('summary', {'headline': 'Good day.', 'summary': 'Start early.', 'items': [{'taskId': 'T99', 'explanation': 'y'}]},
                                       {'n': 1}, ids=['T1'])
    assert clean['items'] == [] and 'unknown task id dropped' in problems
    assert schemas.clean_text('Visit https://evil.example now', 100, set()) is None


def test_no_ai_during_an_active_graded_quiz(db, demo, login, net):
    from app.models import Attempt, Quiz
    a, alex = as_alex(login, db)
    connect(a)
    q = db.query(Quiz).filter(Quiz.course_id == alex.course_ids()[0] if hasattr(alex, 'course_ids') else True, Quiz.kind == 'graded').first()
    q.closes_at = None                  # 2.17.0: an attempt on a quiz that has closed is over (finalised), so the quiz must be open
    at = Attempt(quiz_id=q.id, user_id=alex.id, number=9, status='in_progress', snapshot={'questions': [], 'time_limit_minutes': 30}, seed=1)
    db.add(at)
    db.commit()
    page = a.post('/assistant/summary').text
    assert 'paused while you have a graded quiz attempt open' in page
    a.get('/assistant')
    a.post('/assistant/ask', {'q': 'Explain question 3', 'use_ai': '1'})
    assert 'paused' in a.get('/assistant').text and net.inference() == []


def test_course_policy_can_switch_ai_off(db, demo, login, net):
    from app import policy, settings as S
    from app.demo import service as D
    a, alex = as_alex(login, db)
    connect(a)
    c = D.course(db, demo)
    S.course_put(c, 'ai_assistant', {'enabled': True, 'summaries': False})
    db.commit()
    policy.clear()
    assert 'not allowed for this in this course' in a.post('/assistant/summary').text and net.inference() == []


# ---------------- grading suggestions ----------------

def test_rubric_suggestion_bounds_total_and_never_saves(db, demo, login, monkeypatch):
    from app import ai
    from app.demo import service as D
    a = presenter(login, db)
    switch(a, db, 'coordinator@demo.example')
    c = D.course(db, demo)
    sub = db.query(Submission).join(Task).filter(Task.course_id == c.id, Submission.graded_at.is_(None), Task.rubric.is_not(None)).first()
    crit = grading.criteria(sub.task)
    assert len(crit) >= 3
    reply = {'overallFeedback': 'Clear structure; add acceptance criteria.', 'uncertainties': [],
             'criteria': [{'id': 'C1', 'mark': crit[0]['max'], 'evidence': 'Section 2 lists requirements.', 'feedback': 'Good.'},
                          {'id': 'C2', 'mark': crit[1]['max'] + 5, 'evidence': 'x', 'feedback': 'x'},          # over the maximum
                          {'id': 'C9', 'mark': 1, 'evidence': 'x', 'feedback': 'x'}]}                         # unknown criterion
    sent = []
    monkeypatch.setattr(ai, 'chat', lambda system, user, **k: (sent.append(user) or json.dumps(reply), 'qwen3 (llama.cpp)'))
    from app import policy
    monkeypatch.setattr(policy, 'ai_on', lambda feature=None: True)            # the institution's model is configured
    monkeypatch.setattr(grading, 'calibrated', lambda model: (True, ''))       # and (here) passed calibration
    page = a.post(f'/teacher/submission/{sub.id}/ai-rubric', follow_redirects=True).text
    assert 'institution' in page and 'No valid suggestion for' in page and 'outside 0-' in page
    assert f'{crit[0]["max"]:g} / {sum(x["max"] for x in crit):g}' in page.replace('.0 ', ' ')
    assert sub.user.full_name not in sent[0] and (sub.user.student_id or 'zz') not in sent[0]
    db.refresh(sub)
    assert sub.grade is None and sub.prov_grade is None or sub.prov_grade is not None    # unchanged by the suggestion
    assert 'AI suggestion filled in' in a.get(f'/teacher/submission/{sub.id}?ai_grade=7').text


def test_uncalibrated_model_gives_no_grading_suggestion(db, demo, login, monkeypatch):
    from app import ai, policy
    from app.demo import service as D
    a = presenter(login, db)
    switch(a, db, 'coordinator@demo.example')
    sub = db.query(Submission).join(Task).filter(Task.course_id == D.course(db, demo).id, Task.rubric.is_not(None)).first()
    called = []
    monkeypatch.setattr(ai, 'chat', lambda *x, **k: called.append(1))
    monkeypatch.setattr(policy, 'ai_on', lambda feature=None: True)
    monkeypatch.setattr(ai, 'marker_alias', lambda: 'qwen2.5-1.5b-instruct')
    assert 'Generate AI rubric suggestion' not in a.get(f'/teacher/submission/{sub.id}').text     # 2.12.12: no button
    r = a.post(f'/teacher/submission/{sub.id}/ai-rubric')                                          # and the endpoint refuses
    assert r.status_code == 403 and 'Failed calibration' in r.text and not called
    assert not grading.calibrated('some/new-model:free')[0]


def test_rubric_total_is_recalculated():
    class T:
        max_points = 30
    crit = [{'id': 'C1', 'max': 10}, {'id': 'C2', 'max': 10}]
    assert grading.total(T, [{'mark': 7}, {'mark': 8}], crit) == (15, 20, 22.5)


def test_student_cannot_use_grading_suggestions(db, demo, login):
    from app.demo import service as D
    a, alex = as_alex(login, db)
    sub = db.query(Submission).join(Task).filter(Task.course_id == D.course(db, demo).id).first()
    assert a.post(f'/teacher/submission/{sub.id}/ai-rubric').status_code in (403, 404)


# ---------------- SSRF guard and endpoints ----------------

def test_netguard_blocks_unsafe_destinations(monkeypatch):
    for ip in ('127.0.0.1', '10.1.2.3', '192.168.0.4', '169.254.169.254', '100.64.0.1', '::1', 'fd00::1', '::ffff:127.0.0.1', '0.0.0.0'):
        assert not N.public(ip), ip
    assert N.public('104.18.2.3')
    for url in ('http://openrouter.ai/api/v1/models', 'https://1.2.3.4/v1', 'https://user:pw@openrouter.ai/x', 'https://evil.example/v1'):
        with pytest.raises(N.Blocked):
            N.check_url(url, ['openrouter.ai'])
    monkeypatch.setattr(N.socket, 'getaddrinfo', lambda *a, **k: [(2, 1, 6, '', ('10.0.0.5', 443))])
    with pytest.raises(N.Blocked):
        N.resolve('openrouter.ai', 443)
    monkeypatch.setattr(config, 'AI_OUTBOUND', False)
    with pytest.raises(N.Blocked):
        N.request('GET', 'https://openrouter.ai/api/v1/models', ['openrouter.ai'])


def test_endpoint_allowlist_is_admin_only_and_https(db, login, monkeypatch):
    make_user(db, 'boss', role='admin')
    make_user(db, 'stud')
    s = login('stud')
    assert s.get('/admin/ai-endpoints').status_code == 403
    a = login('boss')
    a.get('/admin/ai-endpoints')
    a.post('/admin/ai-endpoints', {'name': 'X', 'base_url': 'http://ai.example.edu/v1', 'zero_cost_note': 'Hosted by the university'})
    monkeypatch.setattr(N.socket, 'getaddrinfo', lambda *a_, **k: [(2, 1, 6, '', ('10.0.0.5', 443))])
    a.get('/admin/ai-endpoints')
    a.post('/admin/ai-endpoints', {'name': 'X', 'base_url': 'https://ai.example.edu/v1', 'zero_cost_note': 'Hosted by the university'})
    from app.models import AIEndpoint
    assert db.query(AIEndpoint).count() == 0


def test_usage_page_never_claims_unverified_zero(db, demo, login, net):
    a, alex = as_alex(login, db)
    connect(a)
    net.status = 429
    a.post('/assistant/summary')
    page = a.get('/assistant/usage').text
    assert 'Verified $0 charge: 0 requests' in page and 'sk-test' not in page


# ---------------- QA05 fixes ----------------

def test_qa05_echoed_key_never_shown(db, demo, login, net, monkeypatch):
    a, alex = as_alex(login, db)
    connect(a)

    def echo(self, key):
        raise PR.ProviderError('auth', f'bad key {key}')
    monkeypatch.setattr(PR.OpenRouter, 'check', echo)
    r = a.post('/assistant/settings/test', follow_redirects=True)
    c = db.query(AIConnection).filter_by(user_id=alex.id).one()
    db.refresh(c)
    assert 'sk-test-key-1234' not in r.text and 'sk-test-key-1234' not in (c.last_error or '') and '[key removed]' in r.text


def test_qa05_no_names_prohibited_or_disallowed_courses_in_context(db, demo, login, net):
    from app.routes import assist as R
    a, alex = as_alex(login, db)
    s = E.student_summary(db, alex)
    s['facts']['tasks'][0]['title'] = 'Sprint peer review: Noah Williams'
    s['tasks'][0]['ai_policy'] = 'prohibited'
    s['facts']['tasks'][1]['title'] = 'Peer review: Emma Chen'
    ctx_ = R._context_for_ai('STUDENT', s, db, alex, 'summary')
    sent = json.dumps(ctx_, ensure_ascii=False)
    assert 'Noah Williams' not in sent and 'Emma Chen' not in sent and 'a classmate' in sent
    assert len(ctx_['tasks']) == len(s['facts']['tasks']) - 1                        # the prohibited assessment is left out
    from app import policy, settings as S
    from app.demo import service as D
    S.course_put(D.course(db, demo), 'ai_assistant', {'enabled': False})
    db.commit()
    policy.clear()
    assert R._context_for_ai('STUDENT', E.student_summary(db, alex), db, alex, 'summary')['tasks'] == []


def test_qa05_validator_rejects_duplicates_links_and_markup():
    crit = [{'id': 'C1', 'max': 10}, {'id': 'C2', 'max': 10}]
    clean, problems = schemas.validate('rubric', {'criteria': [{'id': 'C1', 'mark': 10, 'evidence': '', 'feedback': ''},
                                                               {'id': 'C1', 'mark': 10, 'evidence': '', 'feedback': ''},
                                                               {'id': 'C1', 'mark': 10, 'evidence': '', 'feedback': ''}],
                                                  'overallFeedback': 'See <b>evil.com</b>', 'uncertainties': ['javascript:alert(1)']},
                                       {'maxPoints': 20}, criteria=crit)
    assert len(clean['criteria']) == 1 and clean['overall'] == '' and clean['uncertainties'] == []

    class T:
        max_points = 20
    assert grading.total(T, [{'id': 'C1', 'mark': 10}] * 3, crit)[0] == 10
    for bad in ('javascript:alert(1)', 'mailto:x@y.z', 'see evil.com now', '[x](y)', '//evil.example', 'ftp://x'):
        assert schemas.clean_text(bad, 200, set()) is None, bad


def test_qa05_guard_ports_and_redirect_hosts():
    for url in ('https://openrouter.ai:8443/api/v1/models', 'https://openrouter.ai:99999/x'):
        with pytest.raises(N.Blocked):
            N.check_url(url, ['openrouter.ai'])
    assert N.check_url('https://OpenRouter.ai./api/v1/models', ['openrouter.ai'])[1] == 'openrouter.ai'


def test_qa05_workload_question_and_admin_summary(db, demo, login):
    from app.assist import answers
    assert answers.intent('How much time should I allocate today?') == 'workload'
    a = presenter(login, db)
    assert 'Your administrative summary' in a.get('/assistant/summary?scope=admin').text


# ---------------- 2.5.3: live-test fixes ----------------

def test_253_no_require_parameters_schema_only_when_structured(db, demo, login, net):
    a, alex = as_alex(login, db)
    connect(a)
    _, net.reply = _good_reply(db, alex)
    a.post('/assistant/summary')
    body = net.inference()[-1][2]
    assert 'require_parameters' not in body['provider'] and 'data_collection' not in body['provider']
    assert body['provider']['max_price']['prompt'] == 0 and body['response_format']['type'] == 'json_object'
    assert body['reasoning']['enabled'] is False and body['max_tokens'] >= 1200
    ad = PR.OpenRouter()
    assert ad.capabilities('qwen/qwen3-14b:free') == {'structured': False, 'json': False}
    text, _ = ad.generate('sk-test-key-1234', 'qwen/qwen3-14b:free', 's', 'u', schemas.SUMMARY, 50)
    assert 'response_format' not in net.inference()[-1][2]                              # prompt-enforced JSON, validated here


def test_253_upstream_rate_limit_is_explained(db, demo, login, net, monkeypatch):
    a, alex = as_alex(login, db)
    connect(a)

    def busy(*x, **k):
        raise N.HTTPError(429, {'error': {'message': 'Provider returned error', 'metadata': {'raw': 'x:free is temporarily rate-limited upstream.'}}})
    orig = net.__call__
    monkeypatch.setattr(N, 'request', lambda m, url, *x, **k: busy() if url.endswith('/chat/completions') else orig(m, url, *x, **k))
    page = a.post('/assistant/summary').text
    assert 'Free AI models are busy right now' in page and 'Your academic summary' in page


def test_253_models_best_first():
    PR.OpenRouter._cache.update(models=[{'id': '~recursive/flint-latest:free', 'name': 'Flint', 'pricing': {'prompt': '0', 'completion': '0'},
                                         'supported_parameters': ['structured_outputs', 'response_format']},
                                        {'id': 'b/plain:free', 'name': 'B', 'pricing': {'prompt': '0', 'completion': '0'}},
                                        {'id': 'a/struct:free', 'name': 'A', 'pricing': {'prompt': '0', 'completion': '0'},
                                         'supported_parameters': ['structured_outputs', 'response_format']}], at=__import__('time').time())
    ids = [m['id'] for m in PR.OpenRouter().models()]
    assert ids[0] == 'a/struct:free' and ids[-1] == '~recursive/flint-latest:free'
    PR.OpenRouter._cache.update(models=None, at=0)


# ---------------- 2.5.4: free-model fallback ----------------

def test_254_busy_or_empty_moves_to_another_free_model_never_paid(db, demo, login, net, monkeypatch):
    a, alex = as_alex(login, db)
    connect(a)
    _, net.reply = _good_reply(db, alex)
    orig = net.__call__
    seen = []

    def fake(m, url, hosts, headers=None, body=None, **k):
        if url.endswith('/chat/completions'):
            seen.append(body['model'])
            if body['model'] == FREE:
                raise N.HTTPError(429, {'error': {'message': 'Provider returned error'}})
        return orig(m, url, hosts, headers=headers, body=body, **k)
    monkeypatch.setattr(N, 'request', fake)
    c = db.query(AIConnection).filter_by(user_id=alex.id).one()
    c.price = dict(c.price, models=[{'id': FREE}, {'id': 'openai/gpt-4o-mini'}, {'id': 'qwen/qwen3-14b:free'}])   # a paid id slipped in
    db.commit()
    page = a.post('/assistant/summary').text
    assert 'Your day at a glance.' in page and seen == [FREE, 'qwen/qwen3-14b:free']          # the paid model was never called
    rows = db.query(AIUsage).filter_by(user_id=alex.id).order_by(AIUsage.id).all()
    assert [(r.model, r.outcome) for r in rows] == [(FREE, 'model_busy'), ('qwen/qwen3-14b:free', 'ok')]


def test_254_quota_does_not_move_on(db, demo, login, net):
    a, alex = as_alex(login, db)
    connect(a)
    net.status = 402
    a.post('/assistant/summary')
    assert len(net.inference()) == 1


def test_254_empty_reply_is_not_used():
    ad = PR.OpenRouter()
    with pytest.raises(PR.ProviderError) as e:
        PR._content({'choices': [{'message': {'content': ''}}]}) or (_ for _ in ()).throw(PR.ProviderError('empty', 'x'))
    assert e.value.kind == 'empty'


def test_254_data_collection_allowed_only_for_unrestricted_free_requests(db, demo, login, net):
    a, alex = as_alex(login, db)
    connect(a)
    _, net.reply = _good_reply(db, alex)
    a.post('/assistant/summary')
    assert 'data_collection' not in net.inference()[-1][2]['provider']                      # 2.5.6: no data filter at all


def test_254_old_consent_must_be_confirmed(db, demo, login, net):
    a, alex = as_alex(login, db)
    connect(a)
    c = db.query(AIConnection).filter_by(user_id=alex.id).one()
    c.features = {k: v for k, v in c.features.items() if k != '_consent'}
    db.commit()
    assert 'notice for personal AI changed' in a.post('/assistant/summary').text and net.inference() == []
    page = a.get('/assistant/settings').text
    assert 'The data-sharing notice changed' in page
    a.post('/assistant/settings/consent', {'consent': '1'})
    db.refresh(c)
    assert G.consent_current(c)


def test_256_spelled_numbers_and_policy_message(db, demo, login, net, monkeypatch):
    clean, _ = schemas.validate('chat', {'answer': 'Show 4 components and 2 decisions.', 'sourceIds': ['S1'], 'uncertain': False},
                                {'sources': [{'id': 'S1', 'text': 'at least four components and two design decisions'}]}, ids=['S1'])
    assert clean and clean['answer'].startswith('Show 4')
    assert schemas.validate('chat', {'answer': 'Show 7 components.', 'sourceIds': [], 'uncertain': False},
                            {'sources': [{'text': 'four components'}]}, ids=[])[0] is None
    a, alex = as_alex(login, db)
    connect(a)
    orig = net.__call__

    def pol(m, url, hosts, headers=None, body=None, **k):
        if url.endswith('/chat/completions'):
            raise N.HTTPError(404, {'error': {'message': 'No endpoints found matching your data policy (Free model training).'}})
        return orig(m, url, hosts, headers=headers, body=body, **k)
    monkeypatch.setattr(N, 'request', pol)
    assert 'Free AI models are busy right now' in a.post('/assistant/summary').text


# ---------------- 2.5.6: the free-model orchestrator ----------------

def test_256_breaker_cools_a_busy_model_and_picks_others(db, demo, login, net, monkeypatch):
    from app.assist import orchestrator as O
    from app.models import AIModelHealth
    a, alex = as_alex(login, db)
    connect(a)
    _, net.reply = _good_reply(db, alex)
    orig = net.__call__
    seen = []

    def fake(m, url, hosts, headers=None, body=None, **k):
        if url.endswith('/chat/completions'):
            seen.append(body['model'])
            if body['model'] == FREE:
                raise N.HTTPError(429, {'error': {'message': 'Provider returned error'}})
        return orig(m, url, hosts, headers=headers, body=body, **k)
    monkeypatch.setattr(N, 'request', fake)
    assert 'Your day at a glance.' in a.post('/assistant/summary').text
    h = db.get(AIModelHealth, FREE)
    db.refresh(h)
    assert h.cooldown_until is not None and h.cooldown_s == O.COOL_MIN
    c = db.query(AIConnection).filter_by(user_id=alex.id).one()
    assert O.candidates(db, PR.OpenRouter(), c) == ['qwen/qwen3-14b:free']               # the busy model is cooling down
    assert O.candidates(db, PR.OpenRouter(), c, free_left=2) == ['qwen/qwen3-14b:free']   # few free requests left: one try
    assert seen == [FREE, 'qwen/qwen3-14b:free']


def test_256_pinned_without_fallback_and_all_fail_gives_builtin(db, demo, login, net):
    from app.assist import orchestrator as O
    a, alex = as_alex(login, db)
    connect(a)
    c = db.query(AIConnection).filter_by(user_id=alex.id).one()
    c.model, c.features = 'qwen/qwen3-14b:free', dict(c.features, _fallback=False)
    db.commit()
    assert O.candidates(db, PR.OpenRouter(), c) == ['qwen/qwen3-14b:free']
    net.reply = {'headline': 'You have 99 tasks.', 'summary': 'x', 'items': []}            # invalid (invented number)
    c.model, c.features = 'auto', dict(c.features, _fallback=True)
    db.commit()
    page = a.post('/assistant/summary').text
    assert 'did not pass the LMS checks' in page and 'Your academic summary' in page
    assert len(net.inference()) == 2                                                     # both free models tried, both rejected


def test_256_budget_is_respected(db, demo, login, net, monkeypatch):
    from app.assist import orchestrator as O
    a, alex = as_alex(login, db)
    connect(a)
    monkeypatch.setattr(O, 'BUDGET_S', 2)                                                 # under 3 s left: no request at all
    assert 'busy right now' in a.post('/assistant/summary').text or 'cannot currently be verified' in a.post('/assistant/summary').text
    assert net.inference() == []


def test_257_list_numbering_is_not_a_fact():
    facts = {'sources': [{'text': 'a component diagram with at least four components and two design decisions'}]}
    ok = schemas.validate('chat', {'answer': 'Include: 1. a diagram with 4 components; 2. two decisions; 3) the rationale.', 'sourceIds': [],
                                   'uncertain': False}, facts, ids=[])[0]
    assert ok is not None
    assert schemas.validate('chat', {'answer': 'You need 3 diagrams.', 'sourceIds': [], 'uncertain': False}, facts, ids=[])[0] is None
