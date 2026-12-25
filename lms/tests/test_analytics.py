"""LMS 2.2 analytics: one view at a time, numbers equal to the records, CSV equal to the page, course isolation.
Synthetic accounts only."""
import csv
import io
import re
from datetime import timedelta

import pytest

from app import analytics, ctx, settings
from app.models import (Attempt, CourseMember, FormResponse, FormTemplate, Meeting, PeerForm, PeerResponse, Quiz, Submission, Task, TeamTask, User, now)
from conftest import make_user
from test_v20 import add_course, course_objects, enrol


def kpis(html):
    """{label: value} of the KPI cards on the page."""
    return dict(re.findall(r'<dt>(.*?)</dt><dd class="an-num">(.*?)</dd>', html))


def csv_rows(r):
    return list(csv.reader(io.StringIO(r.content.decode('utf-8-sig'))))


def drill_links(html):
    return re.findall(r'<a href="/teacher/student/(\d+)">', html)


@pytest.fixture
def klass(content):
    """Ann and Ben in team Alpha, Cat without a team, a staff preview record in Alpha, faculty, a TA."""
    db = content
    s = {n: make_user(db, n, team=t) for n, t in (('ann', 'Alpha'), ('ben', 'Alpha'), ('cat', None))}
    s['boss'] = make_user(db, 'boss', team='Alpha', preview=True)
    make_user(db, 'teach', role='faculty')
    make_user(db, 'helper', role='ta')
    return db, s


def add_everything(db, s):
    """One item for every view, so every view is offered."""
    t = Task(course_id=1, title='Essay one', description='x', week=1, max_points=10, due_at=now() - timedelta(days=1))
    tpl = FormTemplate(course_id=1, kind='reflection', title='Weekly reflection', owner='individual', questions=[], weeks=[1, 2])
    pf = PeerForm(course_id=1, kind='peer', title='Mid-term peer review')
    m = Meeting(course_id=1, team='Alpha', title='Kick-off', status='held', minutes_status='draft', attendance={}, minutes={})
    from app.models import AttendanceMark, ClassSession
    cs = ClassSession(course_id=1, starts_at=now() - timedelta(days=1), title='Lecture', taken=True)       # 2.12.5 (Q-7)
    db.add_all([t, tpl, pf, m, cs])
    db.flush()
    db.add(AttendanceMark(session_id=cs.id, student_id=s['ann'].id, status='present'))
    db.commit()
    return t, tpl, pf, m


def test_every_view_renders_for_staff_only(klass, login):
    db, s = klass
    add_everything(db, s)
    t, st, ta = login('teach'), login('ann'), login('helper')
    offered = []                         # 2.3: views are grouped by scope; together the scopes offer every view
    for sc in ('course', 'team', 'assessment'):
        page = t.get(f'/teacher/analysis?scope={sc}').text
        offered += re.findall(r'<option value="(\w+)"[^>]*>', page.split('id="an-view"')[1].split('</select>')[0])
    assert set(offered) == {k for k, _, _ in analytics.VIEWS}
    for key, label, _ in analytics.VIEWS:
        r = t.get(f'/teacher/analysis?view={key}')
        assert r.status_code == 200 and f'<option value="{key}" selected>' in r.text and label in r.text
        assert 'How this is calculated' in r.text and '<details class="an-table">' in r.text and 'class="an-chart" data-chart=' in r.text
        assert t.get(f'/teacher/analysis.csv?view={key}').status_code == 200
        assert ta.get(f'/teacher/analysis?view={key}').status_code == 200            # a TA can read every view
        assert ta.get(f'/teacher/analysis.csv?view={key}').status_code == 200
        assert st.get(f'/teacher/analysis?view={key}').status_code == 403
        assert st.get(f'/teacher/analysis.csv?view={key}').status_code == 403
    assert 'Boss' not in t.get('/teacher/analysis?view=support').text


def no_synced_templates(db):
    """The content sync creates course 1's repo templates (weekly reflection, team charter); some tests need none."""
    db.query(FormTemplate).filter_by(course_id=1).delete()
    db.commit()


def test_views_hidden_when_feature_off_or_no_data(klass, login):
    db, s = klass
    no_synced_templates(db)
    t = login('teach')
    page = t.get('/teacher/analysis').text
    for k in ('reflections', 'peer_feedback', 'meetings', 'assignments'):            # no data source at all
        assert f'<option value="{k}"' not in page
    add_everything(db, s)
    with ctx.using(1):
        f = settings.get(db, 'features')
        f['reflections'] = False
        f['teams'] = False                                                            # peer feedback and meetings need teams
        settings.put(db, 'features', f)
    db.commit()
    page = ''.join(t.get(f'/teacher/analysis?scope={sc}').text for sc in ('course', 'team', 'assessment'))   # 2.3: views by scope
    for k in ('reflections', 'teams', 'peer_feedback', 'meetings'):
        assert f'<option value="{k}"' not in page
    assert '<option value="assignments"' in page
    r = t.get('/teacher/analysis?view=reflections')                                 # an unavailable view falls back
    assert r.status_code == 200 and '<option value="overview" selected>' in r.text


def test_reflection_completion_two_of_three_and_csv_matches(klass, login):
    db, s = klass
    _, tpl, _, _ = add_everything(db, s)
    for n, st in (('ann', 'submitted'), ('ben', 'submitted'), ('cat', 'draft'), ('boss', 'submitted')):
        db.add(FormResponse(template_id=tpl.id, course_id=1, week=2, owner_key=f'u:{s[n].id}', user_id=s[n].id, status=st))
    db.add(FormResponse(template_id=tpl.id, course_id=1, week=1, owner_key=f'u:{s["ann"].id}', user_id=s['ann'].id, status='submitted'))
    db.commit()
    t = login('teach')
    q = f'/teacher/analysis?view=reflections&template={tpl.id}&week=2'
    page = t.get(q).text
    k = kpis(page)
    assert k['Submitted (Week 2)'] == '2 of 3' and k['Completion'] == '67%' and k['Draft'] == '1' and k['Not started'] == '0'
    assert drill_links(page.split('Not submitted yet')[1]) == [str(s['cat'].id)]
    page1 = t.get(f'/teacher/analysis?view=reflections&template={tpl.id}&week=1').text
    k1 = kpis(page1)
    assert k1['Submitted (Week 1)'] == '1 of 3' and k1['Not started'] == '2' and k1['Draft'] == '0'
    rows = csv_rows(t.get(q.replace('/analysis?', '/analysis.csv?')))
    figs = {r[0]: r[1] for r in rows if len(r) >= 2}
    for label, value in k.items():
        assert figs[label] == value
    assert ['Week 2', '3', '2', '1', '0', '67%'] in rows and ['Week 1', '3', '1', '0', '2', '33%'] in rows
    assert ['Cat (' + s['cat'].student_id + ')', 'draft'] in rows
    assert '<title>W2, Submitted: 2</title>' in page                                 # the bar carries its value


def test_team_occupancy(klass, login):
    db, s = klass
    for n in ('dan', 'eve', 'fay'):
        make_user(db, n, team='Gamma')
    with ctx.using(1):
        settings.put(db, 'teams', ['Alpha', 'Beta', 'Gamma'])
        r = settings.get(db, 'team_rules')
        r.update(min_size=2, max_size=3)
        settings.put(db, 'team_rules', r)
    db.commit()
    page = login('teach').get('/teacher/analysis?view=teams').text
    k = kpis(page)
    assert k['Complete teams'] == '2 of 3' and k['Below the minimum'] == '0' and k['Empty teams'] == '1'   # 2..3 members = complete (same rule as the Teams page)
    assert k['Students without a team'] == '1 of 6'
    assert drill_links(page.split('<h3>Students without a team</h3>')[1]) == [str(s['cat'].id)]
    assert page.count('class="an-cell an-filled"') == 5                            # Ann, Ben, Dan, Eve, Fay; not the preview
    assert page.count('class="an-cell an-open"') == 4 and 'Boss' not in page


def test_assignments_missing_list(klass, login):
    db, s = klass
    past = Task(course_id=1, title='Essay one', description='x', week=1, max_points=10, due_at=now() - timedelta(days=1))
    future = Task(course_id=1, title='Essay two', description='x', week=2, max_points=10, due_at=now() + timedelta(days=5))
    db.add_all([past, future])
    db.flush()
    db.add_all([Submission(task_id=past.id, user_id=s['ann'].id, text='a'), Submission(task_id=past.id, user_id=s['ben'].id, text='b', is_late=True)])
    db.commit()
    t = login('teach')
    page = t.get('/teacher/analysis?view=assignments').text
    k = kpis(page)
    assert k['Assignments'] == '2' and k['Late'] == '1' and k['Missing after the deadline'] == '1' and k['Submitted'] == '33%'
    missing = page.split('Missing submissions (deadline passed)')[1]
    assert drill_links(missing) == [str(s['cat'].id)] and 'Essay one' in missing and 'Essay two' not in missing
    assert '<title>Essay one, Missing: 1</title>' in page and '<title>Essay two, Not submitted, not yet due: 3</title>' in page
    rows = csv_rows(t.get('/teacher/analysis.csv?view=assignments'))
    assert any(r[:2] == ['Essay one', 'Week 1'] and r[3:] == ['3', '1', '1', '1', '0', '67%'] for r in rows)
    wk2 = kpis(t.get('/teacher/analysis?view=assignments&week=2').text)          # the week filter
    assert wk2['Assignments'] == '1' and wk2['Missing after the deadline'] == '0'
    alpha = kpis(t.get('/teacher/analysis?view=assignments&team=Alpha').text)    # the team filter
    assert alpha['Missing after the deadline'] == '0' and alpha['Late'] == '1'


def test_quiz_view_excludes_voided_attempts(klass, login):
    db, s = klass
    q = db.query(Quiz).filter_by(key='week-01/graded').one()
    db.add_all([Attempt(quiz_id=q.id, user_id=s['ann'].id, number=1, status='submitted', snapshot=q.content, score=8, max_score=10),
                Attempt(quiz_id=q.id, user_id=s['ben'].id, number=1, status='voided', void_prev_status='submitted',
                        snapshot=q.content, score=10, max_score=10),
                Attempt(quiz_id=q.id, user_id=s['boss'].id, number=1, status='submitted', snapshot=q.content, score=1, max_score=10)])
    db.commit()
    t = login('teach')
    page = t.get(f'/teacher/analysis?view=quizzes&quiz={q.id}').text
    k = kpis(page)
    assert k['Students with a counted attempt'] == '1 of 3' and k['Median score'] == '80%'
    assert k['Results to students'] == 'not released'
    assert '<title>80–89, Students: 1</title>' in page and '<title>90–100, Students: 0</title>' in page
    assert set(drill_links(page.split('Students without a counted attempt')[1])) == {str(s['ben'].id), str(s['cat'].id)}


def test_missing_is_not_zero(klass, login):
    db, s = klass
    t = login('teach')
    page = t.get('/teacher/analysis?view=grades').text
    k = kpis(page)
    assert k['Median overall to date'] == '–' and k['No marks yet'] == '3'
    assert 'No data yet for this chart' in page


def test_filters_persist_reset_and_csv_link(klass, login):
    db, s = klass
    add_everything(db, s)
    t = login('teach')
    page = t.get('/teacher/analysis?view=support&week=2&team=Alpha').text
    assert '<input type="hidden" name="week" value="2">' in page                  # kept when switching view
    assert '<option value="Alpha" selected>' in page
    assert 'href="/teacher/analysis.csv?view=support&amp;week=2&amp;team=Alpha&amp;scope=course"' in page
    assert 'href="/teacher/analysis?view=support&amp;scope=course">Reset filters' in page
    assert kpis(page)['Students who may need help'] == '2 of 2'                    # team Alpha, never logged in
    css = t.get('/static/style.css').text.split('/* analytics 2.2 */')[1]
    assert 'prefers-reduced-motion:no-preference' in css and 'an-grow' in css   # 2.14.0: motion only when allowed


def test_another_course_never_appears(klass, login):
    db, s = klass
    no_synced_templates(db)
    c2 = add_course(db, 'OTHER-1')
    zed = make_user(db, 'zed')
    db.query(CourseMember).filter_by(user_id=zed.id).delete()                       # zed is only in course 2
    db.commit()
    enrol(db, 'zed', c2.id, 'student')
    owner = db.query(User).filter_by(username='teach').one()
    course_objects(db, c2.id, owner.id, db.query(User).filter_by(username='zed').one().id)
    db.add_all([FormTemplate(course_id=c2.id, kind='reflection', title='Other reflection', owner='individual', questions=[]),
                PeerForm(course_id=c2.id, kind='peer', title='Other peer form'),
                Meeting(course_id=c2.id, team='Alpha', title='Other meeting', status='held', attendance={}, minutes={})])
    db.commit()
    t = login('teach')
    page = t.get('/teacher/analysis').text
    for k in ('reflections', 'peer_feedback', 'meetings', 'assignments'):            # their only data is in course 2
        assert f'<option value="{k}"' not in page
    for k, _, _ in analytics.VIEWS:
        r = t.get(f'/teacher/analysis?view={k}').text + t.get(f'/teacher/analysis.csv?view={k}').text
        for word in ('B quiz', 'B task', 'Other reflection', 'Other peer form', 'Other meeting', 'Zed'):
            assert word not in r


def test_peer_and_meetings_numbers(klass, login):
    db, s = klass
    _, _, pf, m = add_everything(db, s)
    db.add(PeerResponse(form_id=pf.id, course_id=1, from_user_id=s['ann'].id, to_user_id=s['ben'].id, to_key=f'u:{s["ben"].id}',
                        team='Alpha', status='submitted'))
    db.add(PeerResponse(form_id=pf.id, course_id=1, from_user_id=s['ben'].id, to_user_id=s['ann'].id, to_key=f'u:{s["ann"].id}',
                        team='Alpha', status='draft'))
    db.add(TeamTask(course_id=1, team='Alpha', title='Write charter', meeting_id=m.id, status='todo'))
    db.commit()
    t = login('teach')
    k = kpis(t.get('/teacher/analysis?view=peer_feedback').text)
    assert k['Expected responses'] == '2' and k['Submitted'] == '1' and k['Completion'] == '50%'
    page = t.get('/teacher/analysis?view=meetings').text
    k = kpis(page)
    assert k['Meetings held'] == '1' and k['Held without submitted minutes'] == '1' and k['Open action items'] == '1'
    assert 'Kick-off' in page.split('Held meetings without submitted minutes')[1]


def test_csv_neutralises_formulas(klass, login):
    """QA 2.2 D10: names are typed by students; a cell starting with = must not run as a spreadsheet formula."""
    db, s = klass
    u = make_user(db, 'evil')
    u.full_name = '=HYPERLINK("http://x.example","click")'
    db.commit()
    csv_text = login('teach').get('/teacher/analysis.csv?view=teams').text
    assert '=HYPERLINK' not in csv_text.replace("'=HYPERLINK", '')
