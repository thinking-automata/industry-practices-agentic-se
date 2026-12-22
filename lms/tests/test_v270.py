"""2.7.0: course 1 set up completely from its own sources; dates follow the term; the teachers' Start here list."""
from datetime import date

from sqlalchemy import select

from conftest import make_user
from app import coursesetup, ctx, settings
from app.coursesetup import cse_agenticse as S
from app.models import Announcement, Attempt, Course, FormTemplate, PeerForm, Quiz, Task, Term


def _course(db):
    return db.scalar(select(Course).where(Course.code == 'CSE-AgenticSE'))


def test_setup_is_complete_additive_and_idempotent(db):
    c = _course(db)
    make_user(db, 'shamim', role='faculty')
    with ctx.using(c.id):
        settings.put(db, 'insights', {**settings.get(db, 'insights'), 'policies': 'The teacher wrote this.'})
    db.add(PeerForm(course_id=c.id, kind='peer', title='Peer feedback', dimensions=[{'id': 'communication', 'label': 'Communication'}],
                    scale=5, prompts=[{'id': 'strength', 'label': 'One thing they did well'}], anonymous=True, active=True))
    db.commit()
    done = coursesetup.apply(db, c.id, log=lambda m: None)
    db.commit()
    db.refresh(c)
    tasks = {t.category: t for t in db.scalars(select(Task).where(Task.course_id == c.id))}
    weights = {w['key'] for w in settings.DEFAULT_WEIGHTS if w['key'] != 'quizzes'}
    assert set(tasks) == weights                                                   # one marked part per weighting key
    assert [(tasks[k].week, tasks[k].max_points) for k in ('gate1', 'gate2', 'gate3', 'gate4')] == [(5, 100), (8, 100), (11, 100), (14, 100)]
    assert all('Responsible AI' in tasks[k].rubric and tasks[k].ai_policy == 'open' and tasks[k].due_at is None for k in ('gate1', 'gate4'))
    assert not tasks['participation'].allow_files and tasks['individual'].week == 13 and 'Git record' in tasks['individual'].description
    ins = c.settings['insights']
    assert ins['policies'] == 'The teacher wrote this.'                            # a teacher's text is never overwritten
    assert 'CO7' in ins['outcomes'] and 'PO11' in ins['co_po'] and 'Scrum Guide' in ins['reading'] and 'Friday at 23:59' in ins['schedule']
    wc = c.settings['week_content']
    assert len(wc) == 14 and not wc['1']['outline'] and wc['3']['outline'] and wc['3']['objectives'][0].startswith('Not written yet')
    assert 'teams 1–3' in wc['4']['team'] and 'Gate 1' in wc['5']['team']
    forms = {f.source: f for f in db.scalars(select(FormTemplate).where(FormTemplate.course_id == c.id))}
    log = forms['repo:templates/ai-usage-log.md']
    assert log.owner == 'team' and log.weeks == list(range(1, 15)) and log.kind == 'reflection'
    assert forms['design-v3:8.4'].owner == 'individual'
    peers = {p.title: p for p in db.scalars(select(PeerForm).where(PeerForm.course_id == c.id))}
    for g, w in (('2', 8), ('3', 11), ('4', 14)):
        p = peers[f'Peer evaluation: Gate {g}']
        assert p.week == w and not p.active and p.opens_at is None and p.dimensions == peers['Peer feedback'].dimensions
    assert peers['Peer feedback'].active                                            # the existing form is left as it was
    ann = db.scalar(select(Announcement).where(Announcement.course_id == c.id, Announcement.title == S.WELCOME['title']))
    assert ann and not ann.active and not ann.send_email                            # a draft; never e-mailed
    assert [i['id'] for i in c.settings['start_here']][:2] == ['ai_notice', 'term_dates'] and c.settings['setup']['gaps'] == S.GAPS
    n = len(done)
    assert coursesetup.apply(db, c.id, log=lambda m: None) == []                    # second run: nothing to add
    db.commit()
    assert db.query(Task).filter_by(course_id=c.id).count() == 7 and n > 30


def test_term_dates_give_deadlines_and_peer_windows(db, login):
    c = _course(db)
    coursesetup.apply(db, c.id, log=lambda m: None)
    db.commit()
    make_user(db, 'boss', role='admin')
    a = login('boss')
    a.get('/admin/terms')
    r = a.post(f'/admin/terms/{c.term_id}', {'name': '2026-27', 'start': '2027-01-03', 'end': '2027-04-10', 'position': '1', 'grading_until': ''},
               follow_redirects=True)
    assert 'now have dates' in r.text
    db.expire_all()
    g1 = db.scalar(select(Task).where(Task.course_id == c.id, Task.category == 'gate1'))
    from zoneinfo import ZoneInfo
    local = g1.due_at.astimezone(ZoneInfo('Asia/Dhaka'))
    assert local.date() == date(2027, 2, 5) and local.strftime('%H:%M') == '23:59'           # Friday of Week 5, course time
    p = db.scalar(select(PeerForm).where(PeerForm.course_id == c.id, PeerForm.title == 'Peer evaluation: Gate 2'))
    assert p.active and p.opens_at.astimezone(ZoneInfo('Asia/Dhaka')).date() == date(2027, 2, 26) and (p.closes_at - p.opens_at).days == 7
    assert db.get(Term, c.term_id).grading_until == date(2027, 4, 24)


def test_dashboard_start_here_and_term_banner(db, login):
    c = _course(db)
    coursesetup.apply(db, c.id, log=lambda m: None)
    db.commit()
    make_user(db, 'lead', role='faculty')
    from app.models import CourseMember, User
    u = db.scalar(select(User).where(User.username == 'lead'))
    if not db.scalar(select(CourseMember).where(CourseMember.user_id == u.id, CourseMember.course_id == c.id)):
        db.add(CourseMember(course_id=c.id, user_id=u.id, role='faculty'))
        db.commit()
    a = login('lead')
    page = a.get(f'/c/{c.id}?to=teacher', follow_redirects=True).text
    assert 'Set term dates in Admin › Terms to turn on deadlines' in page and 'Start here' in page and 'Confirm the AI notice once' in page
    r = a.post('/teacher/start-here/ai_notice', follow_redirects=True)
    assert 'Confirm the AI notice once' not in r.text and 'Read the welcome announcement' in r.text
    assert a.post('/teacher/start-here/nope').status_code == 404
    students_page = a.get('/teacher/announcements').text
    assert S.WELCOME['title'] in students_page


def test_week_plans_next_to_the_repository_pages_and_student_work_untouched(db, login):
    c = _course(db)
    q = db.scalar(select(Quiz).where(Quiz.course_id == c.id))
    before = (db.query(Attempt).count(), q.locked if q else None)
    coursesetup.apply(db, c.id, log=lambda m: None)
    db.commit()
    assert (db.query(Attempt).count(), q.locked if q else None) == before
    make_user(db, 'stud', role='student')
    a = login('stud')
    page = a.get('/materials/week/5').text
    assert 'Industry standards' in page and 'outline' in page and 'Stream B lab' in page and 'Gate 1' in page
    idx = a.get('/materials').text
    assert '/materials/week/' in idx or 'No weeks' in idx or 'not added' in idx
    course_page = a.get('/student/course').text
    assert 'CO1' in course_page and 'Gate' in course_page and 'Industry visits' in course_page


def test_cli_dry_run_changes_nothing(db, capsys):
    from app.coursesetup.__main__ import main
    c = _course(db)
    assert main([str(c.id)]) == 0
    out = capsys.readouterr().out
    assert '[dry run] assignment: Gate 1: Problem and as-is' in out and 'nothing changed' in out
    db.expire_all()
    assert db.query(Task).filter_by(course_id=c.id).count() == 0
