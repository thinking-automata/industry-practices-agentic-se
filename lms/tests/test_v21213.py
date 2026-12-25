"""LMS 2.12.13: demo videos v2 (full feature coverage).

- The journey overlay is twice as large and the page leaves room below its content for it.
- The journeys follow use-cases-v2: student S1-S26 (Ava S1-S8, then Alex) and teacher T1-T23 (Sarah for T10); a step may name a
  demo item by key, filled in when the step opens.
- The Week 6 stage has what the steps show: a rubric-marked assignment, a returned-for-revision submission, a practice attempt
  with a wrong answer, attendance history, office-hour slots, a file and a link, an unanswered message, a team-only thread.
- The demo course's AI switch is "Teachers and students"; persona AI connections survive a stage load and a snapshot restore.
"""
import os
from datetime import datetime

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select

from conftest import make_user
from app import config, ctx, logic
from app.assist import vault
from app.demo import content as C, guide as G, service as D
from app.main import all_routes, app
from app.models import (AIConnection, AttendanceMark, BankComment, ClassSession, Conversation, CourseResource, OfficeSlot, PeerForm,
                        PeerResponse, Quiz, Submission, Task, Thread, User, now)

STATIC = os.path.join(os.path.dirname(__file__), '..', 'app', 'static')


@pytest.fixture
def demo(db):
    with ctx.using(1):
        D.build(db, 'w06')
        db.commit()
    return D.env(db)


def persona(db, e, key):
    return D.persona_by_key(db, e, key)


def test_overlay_is_twice_as_large_and_leaves_room():
    css = open(os.path.join(STATIC, 'style.css')).read()
    box = css.split('.demostep{position:fixed', 1)[1].split('}', 1)[0]
    assert 'width:min(680px' in box and 'font-size:27px' in box          # 2x 340 px and 13.5 px
    assert 'body:has(.demostep[open]) main{padding-bottom:' in css


def test_journeys_cover_use_cases_v2():
    sj, tj = G.JOURNEYS['student'][1], G.JOURNEYS['teacher'][1]
    assert len(sj) == 27 and len(tj) == 24                        # 2.15.2: + S3 and T2, the course timeline
    assert [t.split(' · ')[0] for _, _, t, _ in sj] == [f'S{i}' for i in range(1, 28)]
    assert [t.split(' · ')[0] for _, _, t, _ in tj] == [f'T{i}' for i in range(1, 25)]
    assert [k for k, *_ in sj] == ['ava'] * 9 + ['alex'] * 18
    assert [k for k, *_ in tj] == ['coord'] * 10 + ['ta1'] + ['coord'] * 13
    paths = {r.path for r in all_routes() if 'GET' in (getattr(r, 'methods', None) or ())}

    def known(p):
        p = G.TOKEN.sub('1', p.split('#')[0].split('?')[0])
        return p in paths or any(r.count('/') == p.count('/') and all(a == b or a.startswith('{') for a, b in zip(r.split('/'), p.split('/')))
                                 for r in paths)
    for _, p, title, text in sj + tj:
        assert known(p), (title, p)
        assert text.endswith('.') and len(text) < 200, title


def test_step_paths_are_filled_in_from_the_demo(db, demo):
    c = D.course(db, demo)
    a1 = db.scalar(select(Task.id).where(Task.course_id == c.id, Task.category == 'a1'))
    assert G.resolve(db, demo, '/student/task/{task:a1}') == f'/student/task/{a1}'
    att = G.resolve(db, demo, '/student/attempt/{practice-attempt}')
    assert att.startswith('/student/attempt/') and att != '/student/attempt/0'
    assert G.resolve(db, demo, '/teacher/student/{student:ethan}') == f'/teacher/student/{persona(db, demo, "ethan").id}'
    assert G.resolve(db, demo, '/student/task/{task:zz}') == '/student/tasks'


def test_journey_step_opens_the_filled_in_page(db, login, demo):
    make_user(db, 'boss', role='admin')
    a = login('boss')
    a.get('/admin/demo')
    r = a.post('/demo/guide/student/13')                                  # S13: Alex's practice attempt
    assert r.status_code == 303 and r.headers['location'].startswith('/student/attempt/')
    p = a.get(r.headers['location'])
    assert p.status_code == 200 and 'S13' in p.text and 'Explain' in p.text


def test_week6_has_what_the_steps_show(db, demo):
    c, alex = D.course(db, demo), persona(db, demo, 'alex')
    tasks = {t.category: t for t in db.scalars(select(Task).where(Task.course_id == c.id))}
    assert all(t.rubric_data and t.rubric_data['criteria'][0]['cos'] for t in tasks.values())
    s1 = db.scalar(select(Submission).where(Submission.task_id == tasks['a1'].id, Submission.user_id == alex.id))
    assert s1.rubric_marks and s1.grade == s1.rubric_marks['raw'] / s1.rubric_marks['max'] * tasks['a1'].max_points and s1.feedback
    s2 = db.scalar(select(Submission).where(Submission.task_id == tasks['a2'].id, Submission.user_id == alex.id))
    v = logic.versions(db, s2)
    assert s2.revision_state == 'returned' and s2.revision_due_at > now() and v and v[0].return_note and v[0].grade is not None
    pq = db.scalar(select(Quiz).where(Quiz.course_id == c.id, Quiz.kind == 'practice'))
    from app.models import Attempt
    at = db.scalar(select(Attempt).where(Attempt.quiz_id == pq.id, Attempt.user_id == alex.id))
    assert any(x.status in ('wrong', 'partial') for x in at.answers)
    sess = list(db.scalars(select(ClassSession).where(ClassSession.course_id == c.id)))
    assert len(sess) == 5 and all(s.starts_at < now() for s in sess)
    assert db.scalar(select(AttendanceMark).where(AttendanceMark.student_id == alex.id, AttendanceMark.status == 'late'))
    slots = list(db.scalars(select(OfficeSlot).where(OfficeSlot.course_id == c.id)))
    assert len(slots) >= 5 and all(s.starts_at > now() for s in slots)
    kinds = {r.kind for r in db.scalars(select(CourseResource).where(CourseResource.course_id == c.id))}
    assert kinds == {'file', 'link'}
    assert db.scalar(select(Conversation).where(Conversation.course_id == c.id, Conversation.state == 'open'))
    assert db.scalar(select(Conversation).where(Conversation.course_id == c.id, Conversation.student_id == alex.id, Conversation.state == 'answered'))
    assert db.scalar(select(Thread).where(Thread.course_id == c.id, Thread.team.is_not(None)))
    assert db.scalar(select(BankComment).where(BankComment.user_id == persona(db, demo, 'ta1').id))
    open_forms = [f.id for f in db.scalars(select(PeerForm).where(PeerForm.course_id == c.id)) if f.opens_at <= now() < f.closes_at]
    assert open_forms and not db.scalar(select(PeerResponse).where(PeerResponse.form_id.in_(open_forms), PeerResponse.from_user_id == alex.id))
    assert (c.settings['course_ai'] or {}).get('audience') == 'all'
    st = D.stats(db, demo)
    assert st['quizzes'] == 6 and st['practice'] == 1


def test_student_pages_of_the_journey_render(db, login, demo):
    make_user(db, 'boss', role='admin')
    a = login('boss')
    a.get('/admin/demo')
    for n in range(9, 27):
        r = a.post(f'/demo/guide/student/{n}')
        assert r.status_code == 303, (n, r.status_code, r.text[:300])
        p = a.get(r.headers['location'])
        assert p.status_code == 200, (n, r.headers['location'])
    for n in range(1, 24):
        r = a.post(f'/demo/guide/teacher/{n}')
        assert r.status_code == 303, (n, r.status_code, r.text[:300])
        p = a.get(r.headers['location'].split('#')[0])
        assert p.status_code == 200, (n, r.headers['location'])


def test_persona_ai_connections_survive_stage_load_and_restore(db, demo, monkeypatch):
    monkeypatch.setattr(config, 'AI_KEY_KEK', Fernet.generate_key().decode())
    alex = persona(db, demo, 'alex')
    old_id = alex.id
    db.add(AIConnection(user_id=alex.id, provider='openrouter', model='auto', key_enc=vault.seal('sk-or-test-not-real-1234', alex.id),
                        key_hint=vault.hint('sk-or-test-not-real-1234'), enabled=True, status='connected', consent_at=now()))
    db.commit()
    snap = D.save_snapshot(db, demo, 'with key', None)
    db.commit()
    with ctx.using(1):
        D.build(db, 'w06')
        db.commit()
    alex = persona(db, demo, 'alex')
    assert alex.id != old_id
    conn = db.scalar(select(AIConnection).where(AIConnection.user_id == alex.id))
    assert conn and conn.enabled and conn.status == 'connected' and vault.open_(conn.key_enc, alex.id) == 'sk-or-test-not-real-1234'
    D.restore_snapshot(db, demo, snap)
    db.commit()
    alex = persona(db, demo, 'alex')
    conn = db.scalar(select(AIConnection).where(AIConnection.user_id == alex.id))
    assert vault.open_(conn.key_enc, alex.id) == 'sk-or-test-not-real-1234'
    assert db.query(AIConnection).filter(AIConnection.user_id.in_(select(User.id).where(User.demo_env_id == demo.id))).count() == 1
