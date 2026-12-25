"""2.15.2 (videos v3): the recording journeys after 2.13-2.15.

- The course timeline is a step in both journeys: S3 (the student's To do page) and T2 (Teacher > Timeline).
- T22 explains the class view with AI (one student's record is restricted data and is not sent to an outside model).
- The assistant answers an English question in English unless Bangla was chosen, and the floating assistant starts in the
  page language. "What is due this week?" is a deadline question, not a request for the Materials page, and "week" alone
  ("What does the Week 6 lecture say ...?") is not a deadline question.
"""
import os

import pytest
from sqlalchemy import select

from conftest import make_user
from app import ctx
from app.assist import answers as A
from app.demo import guide as G, service as D
from app.models import User

STATIC = os.path.join(os.path.dirname(__file__), '..', 'app', 'static')


@pytest.fixture
def demo(db):
    with ctx.using(1):
        D.build(db, 'w06')
        db.commit()
    return D.env(db)


def test_timeline_steps_in_both_journeys():
    sj, tj = G.JOURNEYS['student'][1], G.JOURNEYS['teacher'][1]
    assert (len(sj), len(tj)) == (27, 24)
    assert sj[2][:3] == ('ava', '/timeline', 'S3 · To do and the course timeline') and sj[1][2].startswith('S2 · Home')
    assert tj[1][:3] == ('coord', '/teacher/timeline', 'T2 · Course timeline') and tj[0][2].startswith('T1 · Teacher home')
    assert 'needle' in sj[2][3] and 'class totals' in tj[1][3]
    assert sj[-1][2] == 'S27 · Search, help and language' and tj[-1][2] == 'T24 · Reminders and digest'


def test_t22_explains_the_class_view():
    _, path, title, text = G.step('teacher', 22)
    assert path == '/teacher/analysis?scope=course' and 'Explain these results' in text and len(text) < 200


@pytest.mark.parametrize('journey, n, where, mark', [('student', 3, '/timeline', 'id="ctl"'), ('teacher', 2, '/teacher/timeline', 'id="ctl"'),
                                                      ('teacher', 22, '/teacher/analysis?scope=course', 'Explain these results')])
def test_new_steps_open_their_page(db, login, demo, journey, n, where, mark):
    make_user(db, 'boss', role='admin')
    a = login('boss')
    a.get('/admin/demo')
    r = a.post(f'/demo/guide/{journey}/{n}')
    assert r.status_code == 303 and r.headers['location'].startswith(where)
    p = a.get(r.headers['location']).text
    assert f'{journey[0].upper()}{n} · ' in p and mark in p


def test_week_alone_is_not_a_deadline_question():
    assert A.intent('What is due this week?') == 'week'
    assert A.intent('এই সপ্তাহে কী জমা দিতে হবে?') == 'week'
    assert A.intent('What does the Week 6 lecture say about software architecture?') is None
    assert A.intent('How much time should I allocate today?') == 'workload'


def test_assistant_answers_in_the_question_language(db, login, demo):
    from test_v25 import as_alex
    a, alex = as_alex(login, db)
    a.get('/assistant')
    from app.models import AIMessage

    def last():
        db.expire_all()
        return db.scalar(select(AIMessage.text).where(AIMessage.user_id == alex.id, AIMessage.role == 'assistant').order_by(AIMessage.id.desc()))
    a.post('/assistant/ask', {'q': 'What is due this week?'})
    t = last()
    assert 'Materials' not in t and 'এই পাতাগুলো' not in t                      # not the page shortcut
    assert not any('\u0980' <= ch <= '\u09ff' for ch in t)                       # Alex's own deadlines, in English
    a.post('/assistant/ask', {'q': 'এই সপ্তাহে কী জমা দিতে হবে?'})
    assert any('\u0980' <= ch <= '\u09ff' for ch in last())                      # Bangla question, Bangla answer


def test_floating_assistant_starts_in_the_page_language():
    js = open(os.path.join(STATIC, 'guide.js')).read()
    assert "localStorage.getItem('guide_lang') || 'bn'" not in js
    assert "document.documentElement.lang" in js


def test_launch_button_word_follows_the_language(db, login):
    make_user(db, 'stu1')
    a = login('stu1')
    assert 'id="guide-launch-text">Assistant</span>' in a.get('/student').text
    js = open(os.path.join(STATIC, 'guide.js')).read()
    assert "$('guide-launch-text').textContent = l === 'bn' ? T.bn.title : 'Assistant';" in js
