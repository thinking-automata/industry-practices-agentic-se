"""2.11.2: the JetBrains-style assistant (black/ash/white, docked, resizable, Inter) and feedback on answers and pages."""
import os
import re

import pytest
from sqlalchemy import select

from conftest import make_user
from app.assist import qcache as Q
from app.models import AnswerVote, PageFeedback, User

STATIC = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'app', 'static')


@pytest.fixture(autouse=True)
def mem_cache(monkeypatch):
    monkeypatch.setattr(Q, '_redis', lambda: None)
    Q._mem.clear()
    yield


def _tok(client, path='/student'):
    return re.search(r'data-csrf="([^"]+)"', client.get(path).text).group(1)


def test_style_is_black_ash_white_with_inter():
    css = open(os.path.join(STATIC, 'style.css'), encoding='utf-8').read()
    block = css[css.index('/* 2.11.2 the LMS assistant'):css.index('@media print{.guide,.fbtab,.fbcard{display:none}}')]
    assert 'var(--chrome-2)' in block and 'var(--chrome-3)' in block   # 2.13.2: the chrome colours are tokens (#1A202A, #202733)
    code = re.sub(r'/\*.*?\*/', '', block, flags=re.S)                                   # comments may say what is not used
    assert not re.search(r'#23308C|#0E9C9C|#7FE3DE|#141A46|orange', code, re.I)
    assert 'Inter' in block and os.path.getsize(os.path.join(STATIC, 'fonts', 'inter-400.woff2')) < 40000
    assert 'top:0;right:0;bottom:0;width:var(--gw)' in block and 'cursor:ew-resize' in block


def test_panel_markup_and_feedback_tab(db, login):
    make_user(db, 'vs1', role='student')
    s = login('vs1')
    page = s.get('/student').text
    for marker in ('id="guide-resize"', 'data-lang="en"', 'id="guide-clear"', 'id="guide-pagectx"', 'class="g-disc"', 'data-guide-open',
                   'id="fbtab"', 'Was this page helpful?'):
        assert marker in page, marker


def test_one_vote_per_answer_changeable_and_private(db, login):
    make_user(db, 'vs2', role='student')
    make_user(db, 'vs3', role='student')
    s = login('vs2')
    tok = _tok(s)
    r = s.post('/assistant/widget/ask', {'q': 'Team page কোথায়?', 'path': '/student', 'csrf': tok}).json()
    mid = r['mid']
    assert s.post('/assistant/widget/vote', {'mid': mid, 'value': 1, 'csrf': tok}).json()['vote'] == 1
    s.post('/assistant/widget/vote', {'mid': mid, 'value': -1, 'reason': 'unclear', 'comment': 'too short', 'csrf': tok})
    rows = db.scalars(select(AnswerVote).where(AnswerVote.message_id == mid)).all()
    assert len(rows) == 1 and rows[0].vote == -1 and rows[0].reason == 'unclear' and rows[0].qhash and rows[0].source in ('builtin', 'cache')
    other = login('vs3')
    assert other.post('/assistant/widget/vote', {'mid': mid, 'value': 1, 'csrf': _tok(other)}).status_code == 404
    hist = s.get('/assistant/widget?path=/student').json()['history']
    assert any(h.get('id') == mid and h.get('vote') == -1 for h in hist)


def test_thumbs_down_on_a_cached_answer_expires_it(db, login):
    make_user(db, 'vs4', role='student')
    s = login('vs4')
    tok = _tok(s)
    s.post('/assistant/widget/ask', {'q': 'Materials page কোথায়?', 'csrf': tok})
    r = s.post('/assistant/widget/ask', {'q': 'Materials page কোথায়?', 'csrf': tok}).json()
    assert r['cached'] == 'exact' and r['scope']
    out = s.post('/assistant/widget/vote', {'mid': r['mid'], 'value': -1, 'reason': 'wrong', 'source': 'cache', 'scope': r['scope'], 'csrf': tok}).json()
    assert out['flagged'] is True and Q.lookup(r['scope'], 'Materials page কোথায়?') == (None, None)


def test_page_feedback_admin_list_resolve_csv_and_attention(db, login):
    make_user(db, 'vs5', role='student')
    s = login('vs5')
    tok = _tok(s)
    assert s.post('/feedback/page', {'helpful': 'no', 'comment': 'Hard to find Gate 1', 'path': '/student/tasks', 'include_url': '1', 'csrf': tok}).json()['ok']
    s.post('/feedback/page', {'helpful': 'yes', 'path': '/student', 'include_url': '0', 'csrf': tok})
    rows = db.scalars(select(PageFeedback).order_by(PageFeedback.id)).all()
    assert rows[0].path == '/student/tasks' and rows[0].role == 'STUDENT' and rows[1].path is None
    for _ in range(8):
        s.post('/feedback/page', {'helpful': 'no', 'path': '/x', 'include_url': '1', 'csrf': tok})
    assert s.post('/feedback/page', {'helpful': 'no', 'path': '/x', 'csrf': tok}).status_code == 429
    assert s.get('/admin/feedback').status_code == 403
    make_user(db, 'fadmin', role='admin')
    a = login('fadmin')
    page = a.get('/admin/feedback?kind=page&helpful=no').text
    assert 'Hard to find Gate 1' in page and '/student/tasks' in page
    from app.assist import engine as E
    assert any('not helpful' in t for _, t, _ in E.admin_summary(db)['items'])
    a.post(f'/admin/feedback/page/{rows[0].id}/resolve')
    db.expire_all()
    assert db.get(PageFeedback, rows[0].id).resolved_at is not None
    csv = a.get('/admin/feedback.csv?state=all').text
    assert csv.startswith('kind,when,role,helpful') and 'Hard to find Gate 1' in csv
