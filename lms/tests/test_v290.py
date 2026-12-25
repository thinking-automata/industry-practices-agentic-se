"""2.9: the floating guide: one ask box routed between the LMS's records and the user's own AI, the shared answer cache,
page links, email preferences, stats and to-dos, Bangla first."""
import threading
import time

import pytest
from sqlalchemy import select

from conftest import make_user
from app import config
from app.assist import gateway as G, guide, qcache as Q
from app.models import Course, User


@pytest.fixture(autouse=True)
def fresh_cache(monkeypatch):
    monkeypatch.setattr(Q, '_redis', lambda: None)
    Q._mem.clear()
    Q._flight.clear()
    yield


def _bn(s):
    return any('ঀ' <= ch <= '৿' for ch in s)


def test_normalised_keys_and_near_duplicates():
    a = Q.words('What is the DEADLINE for Gate 1?')
    assert a == Q.words('deadline gate 1, please') == Q.words('Gate ১ deadline')        # case, filler, order, Bangla digits
    Q.store('s1', 'deadline of gate 1 submission', {'text': 'x'})
    assert Q.lookup('s1', 'Gate 1 submission deadline?') == ({'text': 'x'}, 'exact')
    Q.store('s2', 'how do i submit gate one report on time', {'text': 'y'})
    assert Q.lookup('s2', 'how do i submit gate one report on time today')[1] == 'near'
    assert Q.lookup('s3', 'deadline of gate 1 submission') == (None, None)               # scopes never mix


def test_single_flight_computes_once():
    calls = []

    def compute():
        calls.append(1)
        time.sleep(0.6)
        r = {'text': 'answer'}
        Q.store('sf', 'what is bpmn', r)
        return r
    out = []
    ts = [threading.Thread(target=lambda: out.append(Q.single_flight('sf', 'what is bpmn', compute)[0])) for _ in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(calls) == 1 and out == [{'text': 'answer'}] * 4


def _student(db, name='gstud'):
    make_user(db, name, role='student')
    return db.scalar(select(User).where(User.username == name))


def test_router_builtin_answers_in_bangla(db):
    u = _student(db)
    c = db.scalar(select(Course).where(Course.code == 'CSE-AgenticSE'))
    r = guide.answer(db, u, 'Email notification চালু করব কীভাবে?', 'STUDENT', c.id, '/student', False)
    assert r['card'] == 'email' and r['source'] == 'builtin' and _bn(r['text'])
    r = guide.answer(db, u, 'আমার Team page কোথায়?', 'STUDENT', c.id, '/student', False)
    assert any(l['url'] == '/student/team' for l in r['links']) and r['cached'] is None
    r2 = guide.answer(db, make_user(db, 'gstud2', role='student') or _student(db, 'gstud2'), 'আমার Team page কোথায়?', 'STUDENT', c.id, '/x', False)
    assert r2['cached'] == 'exact'                          # navigation answers (the LMS's own) are shared, for the same question
    r = guide.answer(db, u, 'আমার অগ্রগতি দেখাও', 'STUDENT', c.id, '/student', False)
    assert r['chart'] and r['chart']['bars'] and _bn(r['text'])
    r = guide.answer(db, u, 'আমার এই সপ্তাহের Deadline কী কী?', 'STUDENT', c.id, '/student', False)
    assert r['source'] == 'builtin'


def test_course_material_ai_answers_stay_with_the_asker(db, monkeypatch):
    """2.12.14 (S2): an AI-written answer is cached for its asker only; classmates get their own."""
    c = db.scalar(select(Course).where(Course.code == 'CSE-AgenticSE'))
    a, b = _student(db, 'ka'), _student(db, 'kb')
    monkeypatch.setattr(G, 'ready', lambda db, user, f: (True, None))
    monkeypatch.setattr(G, 'course_policy', lambda *a, **k: True)
    from app.assist import knowledge as K
    monkeypatch.setattr(K, 'search', lambda db, cid, q, k=3, limit=900: [{'id': 'S1', 'title': 'Week 1: Goals', 'url': '/student/week/1', 'text': 'Industry works…'}])
    calls = []

    def fake_run(db, user, feature, cid, role, ctx_, **kw):
        calls.append(kw.get('language'))
        return {'ok': True, 'data': {'answer': 'Industry-তে Client, Product, Team ও Delivery।', 'sourceIds': ['S1'], 'uncertain': False}}
    monkeypatch.setattr(G, 'run', fake_run)
    r1 = guide.answer(db, a, 'How does industry really work?', 'STUDENT', c.id, '/materials', False)
    r1b = guide.answer(db, a, 'How does industry really work?', 'STUDENT', c.id, '/materials', False)
    r2 = guide.answer(db, b, 'How does industry really work?', 'STUDENT', c.id, '/materials', False)
    assert r1['source'] == 'ai' and r1b['cached'] == 'exact' and r2['source'] == 'ai' and not r2.get('cached')
    assert calls == ['bn', 'bn']                                     # the asker's repeat is cached; the classmate is not served it
    assert r1['links'] == [{'title': 'Week 1: Goals', 'url': '/student/week/1'}]


def test_widget_endpoints(db, login):
    u = _student(db, 'wstud')
    s = login('wstud')
    page = s.get('/student').text
    assert 'id="guide"' in page and '/static/guide.js' in page and 'style=' not in page.split('id="guide"', 1)[1].split('</div>', 1)[0]
    d = s.get('/assistant/widget?path=/student/team').json()
    assert d['role'] == 'STUDENT' and d['page'] == 'Team' and len(d['stats']) == 3 and d['nav'] and d['email']['prefs'] and _bn(d['headline'])
    assert d['suggestions'] and _bn(d['suggestions'][0])
    assert s.post('/assistant/widget/ask', {'q': 'Team page কোথায়?', 'csrf': 'forged'}).status_code == 403   # CSRF required
    s.get('/student')
    import re
    tok = re.search(r'data-csrf="([^"]+)"', s.get('/student').text).group(1)
    r = s.post('/assistant/widget/ask', {'q': 'Team page কোথায়?', 'path': '/student', 'csrf': tok}).json()
    assert any(l['url'] == '/student/team' for l in r['links'])
    s.post('/assistant/widget/prefs', {'csrf': tok, 'deadlines': 'off', 'announcements': 'instant'})   # 2.11.4: modes
    db.expire_all()
    m = db.get(User, u.id).email_prefs['modes']
    assert m['deadlines'] == 'off' and m['announcements'] == 'instant' and 'urgent' not in m
    assert 'Ask (built-in)' not in s.get('/assistant').text and 'Ask my AI' not in s.get('/assistant').text


def test_teacher_and_admin_panels(db, login):
    make_user(db, 'gteach', role='faculty')
    t = login('gteach')
    t.get('/teacher')
    d = t.get('/assistant/widget?path=/teacher/grading').json()
    assert d['role'] in ('FACULTY', 'ADMINISTRATOR') and d['page'] == 'Grading' and any(n['url'] == '/teacher/grading' for n in d['nav'])
    make_user(db, 'gadmin', role='admin')
    a = login('gadmin')
    d = a.get('/assistant/widget?path=/admin').json()
    assert 'cache' in d and any(n['url'] == '/admin/notify' for n in d['nav'])
