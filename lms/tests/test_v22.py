"""LMS 2.2: seat-matrix team formation (with real parallel concurrency tests), reflections and documents in the LMS, peer
feedback, course feature switches, next activity, teacher attention list, reminders. Synthetic accounts only."""
import json
import random
import re
import threading
from datetime import timedelta

import pytest
from sqlalchemy import select, text

from app import ctx, forms as F, mailer, policy, settings, teams
from app.db import SessionLocal
from app.models import CourseMember, FormResponse, FormTemplate, Notification, PeerForm, User, now
from app.security import hash_password
from conftest import PASSWORD, make_user
from test_v20 import add_course


def flashes(r):
    import html
    return html.unescape(' '.join(re.findall(r'class="flash \w+">(.*?)</div>', r.text, re.S)))


def set_rules(db, **kw):
    with ctx.using(1):
        r = teams.rules(db)
        r.update(kw)
        settings.put(db, 'team_rules', r)
        db.commit()
    policy.clear()


def make_teams(db, n, prefix='Team'):
    with ctx.using(1):
        teams.generate(db, None, n, prefix)
        db.commit()
    policy.clear()


def bulk_students(db, n, prefix='s'):
    """n synthetic students in course 1, fast (one password hash)."""
    h = hash_password(PASSWORD)
    ids = []
    for i in range(n):
        u = User(username=f'{prefix}{i:03d}', email=f'{prefix}{i:03d}@example.edu', full_name=f'Student {prefix}{i:03d}', role='student',
                 roles=['student'], password_hash=h, must_change_password=False)
        db.add(u)
        db.flush()
        db.add(CourseMember(course_id=1, user_id=u.id, role='student', active=True))
        ids.append(u.id)
    db.commit()
    return ids


def team_sizes(db):
    rows = db.execute(text("select team, count(*) from course_members where course_id=1 and role='student' and team is not null group by team")).all()
    return {t: n for t, n in rows}


# ---------------- seat matrix ----------------

def test_student_takes_a_free_place_and_confirms(db, login):
    make_teams(db, 3)
    set_rules(db, mode='open', min_size=2, max_size=3)
    for n in ('ana', 'ben', 'cai', 'dia'):
        make_user(db, n)
    a = login('ana')
    page = a.get('/student/team').text
    assert 'Confirm and join team' in page and page.count('type="radio" name="team"') == 9
    r = a.post('/student/team/join', {'team': 'Team 01'}, follow_redirects=True)
    assert 'You are now in team "Team 01"' in flashes(r)
    assert '<h1>Team 01</h1>' in r.text
    r = a.post('/student/team/join', {'team': 'Team 01'}, follow_redirects=True)                   # double click / second tab
    assert 'already in "Team 01"' in flashes(r)
    r = a.post('/student/team/join', {'team': 'Team 02'}, follow_redirects=True)                   # a second team at once
    assert 'already in team "Team 01"' in flashes(r)
    data = json.loads(login('ben').get('/student/team/matrix.json').text)
    row = [t for t in data['teams'] if t['name'] == 'Team 01'][0]
    assert row['n'] == 1 and row['free'] == 2 and row['places'].count('taken') == 1
    assert 'Ana' not in login('ben').get('/student/team').text                                     # taken places are anonymous by default


def test_full_locked_closed_and_explanations(db, login):
    make_teams(db, 2)
    set_rules(db, mode='open', min_size=1, max_size=1)
    for n in ('ana', 'ben', 'cai'):
        make_user(db, n)
    login('ana').post('/student/team/join', {'team': 'Team 01'})
    r = login('ben').post('/student/team/join', {'team': 'Team 01'}, follow_redirects=True)
    assert 'is full' in flashes(r) and 'Team 02 (1 free)' in flashes(r)                          # clear reason + alternatives
    with ctx.using(1):
        teams.set_team_lock(db, None, 'Team 02', True)
        db.commit()
    policy.clear()
    r = login('ben').post('/student/team/join', {'team': 'Team 02'}, follow_redirects=True)
    assert 'locked by the teacher' in flashes(r)
    set_rules(db, deadline=(now() - timedelta(hours=1)).isoformat())
    r = login('cai').post('/student/team/join', {'team': 'Team 02'}, follow_redirects=True)
    assert 'deadline has passed' in flashes(r)
    assert team_sizes(db) == {'Team 01': 1}


def test_teacher_overview_feasibility_generate_and_place(db, login):
    make_user(db, 'teach', role='faculty')
    bulk_students(db, 10)
    t = login('teach')
    t.get('/teacher/teams')
    t.post('/teacher/teams/rules', {'mode': 'open', 'self_formation': '1', 'min_size': '4', 'max_size': '4', 'allow_create': '1'})
    page = t.get('/teacher/teams').text
    assert 'cannot all be placed in teams of 4–4' in page                                           # 10 students, teams of exactly 4
    t.post('/teacher/teams/rules', {'mode': 'open', 'self_formation': '1', 'min_size': '3', 'max_size': '4', 'allow_create': '1'})
    assert '10 students fit in 3 to 3 teams' in t.get('/teacher/teams').text
    t.post('/teacher/teams/generate', {'count': '3'})
    r = t.post('/teacher/teams/place', follow_redirects=True)
    assert '10 students placed' in flashes(r)
    s = team_sizes(db)
    assert sum(s.values()) == 10 and max(s.values()) <= 4 and len(s) == 3


# ---------------- Scenarios B and C: real parallel requests against PostgreSQL ----------------

def _join_worker(uid, team_names, results, barrier=None, tries=60):
    s = SessionLocal()
    try:
        with ctx.using(1):
            user = s.get(User, uid)
            if barrier:
                barrier.wait()
            order = team_names[:]
            random.shuffle(order)
            for name in order[:tries]:
                try:
                    teams.join_seat(s, user, name)
                    s.commit()
                    results.append((uid, name, 'ok'))
                    return
                except teams.TeamError as e:
                    s.rollback()
                    results.append((uid, name, str(e)[:40]))
            results.append((uid, None, 'gave up'))
    finally:
        s.close()


def test_scenario_b_200_students_50_teams_in_parallel(db):
    make_teams(db, 50)
    set_rules(db, mode='open', min_size=4, max_size=4)
    ids = bulk_students(db, 200)
    with ctx.using(1):
        names = teams.names(db)
    results = []
    threads = [threading.Thread(target=_join_worker, args=(uid, names, results)) for uid in ids]
    for th in threads:
        th.start()
    for th in threads:
        th.join(timeout=120)
    sizes = team_sizes(db)
    ok = [r for r in results if r[2] == 'ok']
    assert len(ok) == 200, (len(ok), [r for r in results if r[2] == 'gave up'][:3])
    assert len(sizes) == 50 and all(n == 4 for n in sizes.values())                              # no team over capacity, all full
    per_student = db.execute(text("select user_id, count(*) from course_members where course_id=1 and role='student' group by user_id having count(*) > 1")).all()
    assert per_student == []                                                                      # one membership each
    assert db.execute(text("select count(*) from course_members where course_id=1 and role='student' and team is null")).scalar() == 0
    with ctx.using(1):
        c = teams.overview_counts(db)
    assert c['assigned'] == 200 and c['unassigned'] == 0 and c['complete'] == 50 and c['incomplete'] == 0
    races = sum(1 for r in results if r[2].startswith('Sorry'))
    print(f'scenario B: 200 joined, {races} lost a race and retried another team')


def test_scenario_c_race_for_the_last_place(db):
    """Two students press Confirm on the last place at the same instant, 25 times over."""
    for round_ in range(25):
        db.execute(text('TRUNCATE course_members, users RESTART IDENTITY CASCADE'))
        db.commit()
        policy.clear()
        with ctx.using(1):
            c = settings._course(db)
            s = dict(c.settings or {})
            s['teams'] = []
            c.settings = s
            db.commit()
        policy.clear()
        make_teams(db, 1)
        set_rules(db, mode='open', min_size=1, max_size=4)
        ids = bulk_students(db, 5, prefix=f'r{round_}x')
        for uid in ids[:3]:
            db.execute(text("update course_members set team='Team 01' where user_id=:u"), {'u': uid})
        db.commit()
        results, barrier = [], threading.Barrier(2)
        th = [threading.Thread(target=_join_worker, args=(uid, ['Team 01'], results, barrier, 1)) for uid in ids[3:5]]
        for x in th:
            x.start()
        for x in th:
            x.join(timeout=30)
        outcomes = sorted(r[2] for r in results if r[1])
        assert [o for o in outcomes if o == 'ok'] == ['ok'], outcomes                              # exactly one wins
        assert any(o.startswith('Sorry, "Team 01" is full') for o in outcomes)                       # the other is told why
        assert team_sizes(db) == {'Team 01': 4}


def test_same_student_double_confirm_in_parallel(db):
    make_teams(db, 2)
    set_rules(db, mode='open', min_size=1, max_size=4)
    uid = bulk_students(db, 1)[0]
    results, barrier = [], threading.Barrier(2)
    th = [threading.Thread(target=_join_worker, args=(uid, [n], results, barrier, 1)) for n in ('Team 01', 'Team 02')]
    for x in th:
        x.start()
    for x in th:
        x.join(timeout=30)
    assert sum(1 for r in results if r[2] == 'ok') == 1                                          # two tabs, two teams: one membership
    assert sum(team_sizes(db).values()) == 1


# ---------------- reflections and documents ----------------

def test_weekly_reflection_from_the_course_template_draft_submit_feedback(content, login):
    with ctx.using(1):
        t = content.scalar(select(FormTemplate).where(FormTemplate.source == 'repo:templates/weekly-reflection.md'))
    assert t and t.kind == 'reflection' and t.owner == 'individual' and len(t.questions) == 5
    assert t.questions[0]['label'].startswith('What I learned in Stream A')                     # the course's own questions
    make_user(content, 'stu')
    make_user(content, 'teach', role='faculty')
    s = login('stu')
    assert 'Weekly reflection' in s.get('/reflections').text
    page = s.get(f'/forms/{t.id}?week=1').text
    assert 'you and your teachers only' in page                                                   # visibility said before writing
    qid = t.questions[0]['id']
    r = s.c.post(f'/forms/{t.id}/save?week=1', data={'csrf': s.token, f'q_{qid}': 'Agents do the labour'}, headers={'X-Autosave': '1'})
    assert r.status_code == 200 and r.json()['ok']                                                # autosave
    assert 'Agents do the labour' in s.get(f'/forms/{t.id}?week=1').text                         # leave and come back: draft kept
    r = s.post(f'/forms/{t.id}/save?week=1', {f'q_{qid}': 'Agents do the labour', 'submit': '1'}, follow_redirects=True)
    assert 'Answer these before submitting' in flashes(r)                                         # required questions
    data = {f'q_{q["id"]}': f'answer {i}' for i, q in enumerate(t.questions)}
    data['submit'] = '1'
    r = s.post(f'/forms/{t.id}/save?week=1', data, follow_redirects=True)
    assert 'Submitted' in flashes(r)
    tc = login('teach')
    page = tc.get(f'/teacher/forms/{t.id}?week=1').text
    assert '1</b>submitted' in page.replace('\n', '')
    resp = content.scalar(select(FormResponse).where(FormResponse.template_id == t.id))
    tc.post(f'/teacher/forms/response/{resp.id}/feedback', {'feedback': 'Clear and honest.'})
    assert 'Clear and honest.' not in s.get(f'/forms/{t.id}?week=1').text                         # draft feedback stays private
    tc.post(f'/teacher/forms/response/{resp.id}/feedback', {'feedback': 'Clear and honest.', 'release': '1'})
    assert 'Clear and honest.' in s.get(f'/forms/{t.id}?week=1').text
    assert 'Clear and honest.' in s.get('/feedback').text
    lst = s.get('/reflections')
    assert lst.status_code == 200 and 'Submitted (1)' in lst.text                                  # finished work folds away


def test_team_charter_is_shared_and_never_silently_overwritten(content, login):
    with ctx.using(1):
        t = content.scalar(select(FormTemplate).where(FormTemplate.source == 'repo:templates/team-charter.md'))
    assert t.owner == 'team' and any(q['label'] == 'Our goal' for q in t.questions)
    make_user(content, 'ana', team='Blue')
    make_user(content, 'ben', team='Blue')
    make_user(content, 'out')
    a, b = login('ana'), login('ben')
    goal = next(q['id'] for q in t.questions if q['label'] == 'Our goal')
    a.get(f'/forms/{t.id}')
    a.c.post(f'/forms/{t.id}/save', data={'csrf': a.token, f'q_{goal}': 'Ship a working e-service', 'version': '0'}, headers={'X-Autosave': '1'})
    assert 'Ship a working e-service' in b.get(f'/forms/{t.id}').text                            # one shared document
    r = b.c.post(f'/forms/{t.id}/save', data={'csrf': b.token, f'q_{goal}': 'old text', 'version': '0'}, headers={'X-Autosave': '1'})
    assert r.status_code == 409 and r.json()['stale']                                             # stale version refused
    assert 'Ship a working e-service' in a.get(f'/forms/{t.id}').text
    assert login('out').get(f'/forms/{t.id}', follow_redirects=False).status_code == 303          # no team: sent to join one


def test_teacher_sets_up_a_recurring_reflection(content, login):
    make_user(content, 'teach', role='faculty')
    t = login('teach')
    t.get('/teacher/forms/new')
    r = t.post('/teacher/forms/new', {'title': 'Sprint check', 'kind': 'reflection', 'owner': 'individual',
                                      'questions': 'What did you finish?\nWhat blocked you? | be specific\nTeam name (short)', 'weeks': '2-4, 6'},
               follow_redirects=True)
    assert 'weeks 2-4, 6' in flashes(r)
    tpl = content.scalar(select(FormTemplate).where(FormTemplate.title == 'Sprint check'))
    assert tpl.weeks == [2, 3, 4, 6] and [q['type'] for q in tpl.questions] == ['long', 'long', 'short']
    assert tpl.questions[1]['help'] == 'be specific'


# ---------------- peer feedback ----------------

def test_peer_feedback_anonymous_summary_after_release(content, login):
    for n in ('ana', 'ben', 'cai'):
        make_user(content, n, team='Red')
    make_user(content, 'teach', role='faculty')
    t = login('teach')
    t.get('/teacher/feedback-forms')
    t.post('/teacher/feedback-forms', {'title': 'Gate 1 peer review', 'kind': 'peer', 'dimensions': 'Reliability\nCommunication',
                                       'prompts': 'What did they do well?', 'scale': '5', 'anonymous': '1', 'recipient_view': 'summary'})
    f = content.scalar(select(PeerForm))
    ids = {u.username: u.id for u in content.scalars(select(User))}
    a, b, c = login('ana'), login('ben'), login('cai')
    assert a.get(f'/feedback/{f.id}/u:{ids["teach"]}').status_code == 404                        # only teammates
    for who, score in ((b, 4), (c, 2)):
        who.get('/feedback')
        r = who.post(f'/feedback/{f.id}/u:{ids["ana"]}', {'r_reliability': str(score), 'r_communication': '5',
                                                          'c_what-did-they-do-well': f'note from {score}', 'submit': '1'}, follow_redirects=True)
        assert 'Feedback submitted' in flashes(r)
    assert '3.0' not in a.get('/feedback').text.split('<footer>')[0]                               # nothing before release (the footer holds the version)
    t.post(f'/teacher/feedback-forms/{f.id}/state', {'action': 'release'})
    page = a.get('/feedback').text
    assert '3.0' in page and 'note from 4' in page and 'Ben' not in page and 'Cai' not in page    # averages, no names
    detail = t.get(f'/teacher/feedback-forms/{f.id}').text
    assert 'Ben' in detail and 'Cai' in detail                                                     # staff see authors


# ---------------- features, next activity, attention, reminders ----------------

def test_features_off_hide_and_refuse_but_keep_records(content, login):
    make_user(content, 'stu', team='Blue')
    make_user(content, 'teach', role='faculty')
    s, t = login('stu'), login('teach')
    assert '>Team</a>' in s.get('/student').text and '>Reflections &amp; forms</a>' in s.get('/student').text
    t.get('/teacher/course')
    form = {k: '1' for k in policy.FEATURES if k not in ('teams', 'reflections', 'reminders')}
    form.update(team_days='2', reflection_days='1', feedback_days='1')
    t.post('/teacher/course/features', form)
    policy.clear()
    home = s.get('/student').text
    assert '>Team</a>' not in home and '>Reflections &amp; forms</a>' not in home
    assert s.get('/student/team').status_code == 404
    assert 'Weekly reflection' not in s.get('/reflections').text                                  # documents may stay on; reflections are gone
    with ctx.using(1):
        assert teams.team_of(content, content.scalar(select(User).where(User.username == 'stu')).id) == 'Blue'   # kept


def test_next_activity_and_week_page(content, login):
    make_teams(content, 2)
    set_rules(content, mode='open', min_size=1, max_size=4)
    make_user(content, 'stu')
    s = login('stu')
    home = s.get('/student').text
    assert 'Project team required' in home and 'Choose a team' in home              # 2.3: the team card replaces the duplicate next step
    s.post('/student/team/join', {'team': 'Team 01'})
    home = s.get('/student').text
    assert 'Weekly reflection' in home.split('Your next activity')[1][:600]                       # then the reflection
    week = s.get('/student/week/1').text
    assert 'What you need to do' in week and 'Join your team' in week and 'Weekly reflection' in week
    assert '✓' in week                                                                             # joining is shown as done


def test_teacher_attention_and_idempotent_reminders(content, login, monkeypatch):
    make_teams(content, 2)
    set_rules(content, mode='open', min_size=2, max_size=4, deadline=(now() + timedelta(hours=20)).isoformat())
    make_user(content, 'a1')
    make_user(content, 'a2')
    make_user(content, 'teach', role='faculty')
    login('a1').post('/student/team/join', {'team': 'Team 01'})
    page = login('teach').get('/teacher').text
    assert 'below the minimum of 2' in page and 'without a team' in page
    from app import automation
    with ctx.using(1):
        settings.put(content, 'features', dict(settings.get(content, 'features'), reminders=True))
        content.commit()
        policy.clear()
        mailer.OUTBOX.clear()
        n1 = automation.run(content)
        content.commit()
        n2 = automation.run(content)
        content.commit()
    assert n1 == 1 and n2 == 0                                                                    # once per student, only the one without a team
    notes = content.scalars(select(Notification)).all()
    assert [x.kind for x in notes] == ['team']
    assert 'Join a project team' in login('a2').get('/student').text or '>Reminder</span>' in login('a2').get('/student').text


@pytest.mark.parametrize('name,on,absent', [
    ('quiz-based course', {'quizzes', 'assignments', 'materials', 'analytics'}, ['>Team</a>', '>Reflections &amp; forms</a>', '>Discussions</a>']),
    ('reflection course', {'reflections', 'discussions', 'materials'}, ['>Team</a>', '>Assignments</a>']),
    ('team project without GitHub', set(policy.FEATURES) - {'github', 'reminders'}, ['Team repository']),
])
def test_scenario_f_course_configurations(content, login, name, on, absent):
    """Scenario F: one LMS, different courses: what a course turns off disappears; what it keeps works."""
    make_user(content, 'stu', team='Blue')
    with ctx.using(1):
        settings.put(content, 'features', {k: (k in on) for k in policy.FEATURES})
        content.commit()
    policy.clear()
    s = login('stu')
    pages = s.get('/student').text + (s.get('/student/team').text if 'teams' in on else '')
    for a in absent:
        assert a not in pages, (name, a)
    if 'reflections' in on:
        assert 'Weekly reflection' in s.get('/reflections').text
    if 'quizzes' in on:
        assert s.get('/student/week/1').status_code == 200


# ---------------- independent QA findings (2.2 QA pass) ----------------

def test_qa_d1_students_cannot_delete_teacher_teams(db, login):
    make_teams(db, 2)
    set_rules(db, mode='open', min_size=1, max_size=4)
    make_user(db, 'ana')
    a = login('ana')
    a.post('/student/team/join', {'team': 'Team 02'})
    a.post('/student/team/leave', {'confirm': '1'})
    with ctx.using(1):
        assert teams.names(db) == ['Team 01', 'Team 02']                                          # the empty teacher team stays


def test_qa_d3_locked_team_refuses_invites_requests_accepts_and_leaving(db, login):
    set_rules(db, mode='invite', min_size=1, max_size=4, allow_create=True, allow_invite=True)
    for n in ('ana', 'ben', 'cai'):
        make_user(db, n)
    a, b, c = login('ana'), login('ben'), login('cai')
    a.post('/student/team/create', {'name': 'Red'})
    ids = {u.username: u.id for u in db.scalars(select(User))}
    a.post('/student/team/invite', {'to': ids['ben']})
    c.post('/student/team/request', {'team': 'Red'})
    with ctx.using(1):
        teams.set_team_lock(db, None, 'Red', True)
        db.commit()
    policy.clear()
    from app.models import TeamInvite
    inv = db.scalar(select(TeamInvite).where(TeamInvite.kind == 'invite'))
    r = b.post(f'/student/team/answer/{inv.id}', {'accept': '1'}, follow_redirects=True)
    assert 'locked' in flashes(r)
    req = db.scalar(select(TeamInvite).where(TeamInvite.kind == 'request'))
    r = a.post(f'/student/team/answer/{req.id}', {'accept': '1'}, follow_redirects=True)
    assert 'locked' in flashes(r)
    r = a.post('/student/team/leave', {'confirm': '1'}, follow_redirects=True)
    assert 'locked' in flashes(r)
    assert team_sizes(db) == {'Red': 1}


def test_qa_d4_submitted_reflection_changes_only_by_submitting_again(content, login):
    with ctx.using(1):
        t = content.scalar(select(FormTemplate).where(FormTemplate.source == 'repo:templates/weekly-reflection.md'))
    make_user(content, 'stu')
    s = login('stu')
    data = {f'q_{q["id"]}': f'answer {i}' for i, q in enumerate(t.questions)}
    s.get(f'/forms/{t.id}?week=1')
    s.post(f'/forms/{t.id}/save?week=1', dict(data, submit='1'))
    first = content.scalar(select(FormResponse)).submitted_at
    r = s.c.post(f'/forms/{t.id}/save?week=1', data={'csrf': s.token, f'q_{t.questions[0]["id"]}': 'sneaky edit'}, headers={'X-Autosave': '1'})
    assert r.status_code == 400 and not r.json()['ok']
    content.expire_all()
    resp = content.scalar(select(FormResponse))
    assert resp.answers[t.questions[0]['id']] == 'answer 0' and resp.submitted_at == first      # the submission is untouched
    s.post(f'/forms/{t.id}/save?week=1', dict(data, **{f'q_{t.questions[0]["id"]}': 'better answer', 'submit': '1'}))
    content.expire_all()
    resp = content.scalar(select(FormResponse))
    assert resp.answers[t.questions[0]['id']] == 'better answer' and resp.submitted_at > first   # resubmitting replaces it, new time


def test_qa_d5_every_member_signs_the_charter_in_the_lms(content, login):
    with ctx.using(1):
        t = content.scalar(select(FormTemplate).where(FormTemplate.source == 'repo:templates/team-charter.md'))
    assert any(q['type'] == 'signatures' for q in t.questions)
    make_user(content, 'ana', team='Blue')
    make_user(content, 'ben', team='Blue')
    a, b = login('ana'), login('ben')
    a.get(f'/forms/{t.id}')
    r = a.post(f'/forms/{t.id}/sign', {'agree': '1'}, follow_redirects=True)
    assert 'Fill in the document before signing' in flashes(r)                                     # QA R2: no signing an empty charter
    filled = {f'q_{q["id"]}': 'agreed text' for q in t.questions if q['type'] != 'signatures'}
    a.post(f'/forms/{t.id}/save', dict(filled, version='0', draft='1'))
    a.post(f'/forms/{t.id}/sign', {'agree': '1'})
    assert 'Signed by 1 of 2' in b.get(f'/forms/{t.id}').text
    b.post(f'/forms/{t.id}/sign', {'agree': '1'})
    assert 'Signed by 2 of 2' in a.get(f'/forms/{t.id}').text
    v = content.scalar(select(FormResponse)).version
    b.post(f'/forms/{t.id}/save', dict(filled, version=str(v), draft='1'))                         # same text: signatures stay
    assert 'Signed by 2 of 2' in a.get(f'/forms/{t.id}').text
    content.expire_all()
    v = content.scalar(select(FormResponse)).version
    b.post(f'/forms/{t.id}/save', dict(filled, **{'version': str(v), 'draft': '1', next(iter(filled)): 'changed text'}))
    assert 'Signed by 0 of 2' in a.get(f'/forms/{t.id}').text                                    # QA R1: changed text needs new signatures


def test_qa_d6_feature_off_refuses_actions_not_only_pages(content, login):
    make_teams(content, 2)
    set_rules(content, mode='open', min_size=1, max_size=4, allow_create=True)
    make_user(content, 'stu')
    make_user(content, 'teach', role='faculty')
    s, t = login('stu'), login('teach')
    s.post('/student/team/join', {'team': 'Team 01'})
    with ctx.using(1):
        settings.put(content, 'features', dict(settings.get(content, 'features'), teams=False, peer_feedback=False))
        content.commit()
    policy.clear()
    assert s.post('/student/team/leave', {'confirm': '1'}).status_code == 404
    assert s.post('/student/team/create', {'name': 'X'}).status_code == 404
    assert t.get('/teacher/teams').status_code == 404
    sid = content.scalar(select(User).where(User.username == 'stu')).id
    assert t.post('/teacher/teams/assign', {'student': sid, 'team': 'Team 02'}).status_code == 404
    assert t.get('/teacher/feedback-forms').status_code == 404
    assert team_sizes(content) == {'Team 01': 1}                                                   # records kept


def test_qa_d7_stale_team_document_post_keeps_the_students_text(content, login):
    with ctx.using(1):
        t = content.scalar(select(FormTemplate).where(FormTemplate.source == 'repo:templates/team-charter.md'))
    make_user(content, 'ana', team='Blue')
    make_user(content, 'ben', team='Blue')
    a, b = login('ana'), login('ben')
    goal = next(q['id'] for q in t.questions if q['label'] == 'Our goal')
    a.get(f'/forms/{t.id}')
    a.post(f'/forms/{t.id}/save', {f'q_{goal}': 'Newer goal from Ana', 'version': '0', 'draft': '1'})
    b.get(f'/forms/{t.id}')
    r = b.post(f'/forms/{t.id}/save', {f'q_{goal}': 'Ben typed this offline', 'version': '0', 'draft': '1'})
    assert r.status_code == 409 and 'Ben typed this offline' in r.text and 'Newer goal from Ana' in r.text


def test_qa_d11_d13_reminders_go_away_when_done_and_zero_days_is_off(content, login):
    make_teams(content, 1)
    set_rules(content, mode='open', min_size=1, max_size=4, deadline=(now() + timedelta(hours=20)).isoformat())
    make_user(content, 'stu')
    from app import automation
    with ctx.using(1):
        settings.put(content, 'features', dict(settings.get(content, 'features'), reminders=True))
        settings.put(content, 'reminders', {'team_days': 0, 'reflection_days': 1, 'feedback_days': 1})
        content.commit()
        policy.clear()
        assert automation.run(content) == 0                                                       # 0 days = this reminder off
        settings.put(content, 'reminders', {'team_days': 2, 'reflection_days': 1, 'feedback_days': 1})
        content.commit()
        policy.clear()
        assert automation.run(content) == 1
        content.commit()
    s = login('stu')
    home = s.get('/student').text                                             # 2.11.7: the reminder is a To-do item (or a team card)
    assert '>Reminder</span>' in home or 'reminder sent' in home or 'Project team required' in home
    s.post('/student/team/join', {'team': 'Team 01'})
    home = s.get('/student').text
    assert '>Reminder</span>' not in home and 'reminder sent' not in home and 'Project team required' not in home                                              # done: the reminder is gone
