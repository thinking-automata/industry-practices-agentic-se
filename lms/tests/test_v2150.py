"""LMS 2.15.0: the interactive course timeline for students (To do) and teachers (Teacher › Timeline)."""
import json
import os
import re
from datetime import date, timedelta

import pytest

from conftest import make_user
from app import config, coursetl, ctx, timeline as TL
from app.models import CheckIn, Course, Submission, Task, now

ROOT = os.path.join(os.path.dirname(__file__), '..', 'app')


@pytest.fixture(autouse=True)
def mfa_off(monkeypatch):
    monkeypatch.setattr(config, 'MFA_REQUIRED', False)


def _term(db, weeks_ago=3, extra_days=14):
    """Give course 1 a term that started a few weeks ago, with an exam period after the 14 teaching weeks."""
    c = db.get(Course, 1)
    start = (now() - timedelta(days=7 * weeks_ago)).date()
    start -= timedelta(days=start.weekday())
    c.term.start, c.term.end = start, start + timedelta(days=7 * 14 + extra_days - 1)
    db.commit()
    return c, start


def _data(html):
    return json.loads(html.split('id="ctl-data">', 1)[1].split('</script>', 1)[0])


def test_student_builder_matches_the_to_do_items(content):
    c, start = _term(content)
    stu = make_user(content, 'stu')
    t1 = Task(course_id=1, title='Essay one', description='x', max_points=10, due_at=now() + timedelta(days=2))
    t2 = Task(course_id=1, title='Essay two', description='x', max_points=10, due_at=now() - timedelta(days=3))
    content.add_all([t1, t2])
    content.commit()
    content.add(Submission(task_id=t2.id, user_id=stu.id, text='w', submitted_at=now() - timedelta(days=4)))
    content.commit()
    with ctx.using(1):
        d = coursetl.student(content, stu, c)
        rows = TL._course_items(content, stu, c)
    assert d['start'] == start.isoformat() and d['total'] == 7 * 14 + 14
    weeks = [p for p in d['phases'] if p['week']]
    assert len(weeks) == 14 and d['phases'][-1]['week'] == 0                       # 14 weeks, then the exam period
    assert [s['kind'] for s in d['spans']] == ['teach', 'exam'] and d['bands'][0]['from'] == 7 * 14
    assert 21 <= d['today'] < 28                                                  # in the fourth week
    assert {m['url'] for m in d['milestones']} == {i['url'] for i in rows}        # the same items as the To do list
    pts = {p['url']: p for ph in d['phases'] for p in ph['points']}
    for i in rows:                                                                 # ...in the same state (the shared rule)
        st = TL.state(i)
        assert pts[i['url']]['state'] == ('due' if st == 'upcoming' else st), i['url']
    assert pts[f'/student/task/{t1.id}']['state'] == 'due' and pts[f'/student/task/{t2.id}']['state'] == 'done'
    k = (now().astimezone(config_tz()).date() - start).days // 7
    assert any(p['url'] == f'/student/task/{t1.id}' for p in d['phases'][k]['points'] + d['phases'][min(k + 1, 13)]['points'])


def config_tz():
    from app.web import tz
    return tz()


def test_no_term_start_means_no_timeline(content):
    c = content.get(Course, 1)
    c.term.start = None
    content.commit()
    stu = make_user(content, 'stu')
    with ctx.using(1):
        assert coursetl.student(content, stu, c) is None and coursetl.teacher(content, c) is None


def test_one_students_work_never_shows_in_anothers_timeline(content):
    c, _ = _term(content)
    a, b = make_user(content, 'stua'), make_user(content, 'stub')
    t = Task(course_id=1, title='Shared task', description='x', max_points=10, due_at=now() + timedelta(days=1))
    content.add(t)
    content.commit()
    content.add(Submission(task_id=t.id, user_id=b.id, text='b work', submitted_at=now()))
    content.commit()
    with ctx.using(1):
        da, db_ = coursetl.student(content, a, c), coursetl.student(content, b, c)
    state = lambda d: next(p['state'] for ph in d['phases'] for p in ph['points'] if p['url'] == f'/student/task/{t.id}')
    assert state(db_) == 'done' and state(da) == 'due'
    assert 'b work' not in json.dumps(da) and 'stub' not in json.dumps(da)


def test_teacher_builder_counts_and_the_check_in_rule(content):
    c, start = _term(content)
    stus = [make_user(content, f's{i}') for i in range(4)]
    t = Task(course_id=1, title='Report', description='x', max_points=10, due_at=now() + timedelta(days=1))
    content.add(t)
    content.commit()
    content.add_all([Submission(task_id=t.id, user_id=stus[0].id, text='x', submitted_at=now(), is_late=True),
                     Submission(task_id=t.id, user_id=stus[1].id, text='x', submitted_at=now(), prov_grade=7)])
    content.add_all([CheckIn(course_id=1, user_id=stus[0].id, week=1, mood=4), CheckIn(course_id=1, user_id=stus[1].id, week=1, mood=2)])
    content.commit()
    with ctx.using(1):
        d = coursetl.teacher(content, c)
    pt = next(p for ph in d['phases'] for p in ph['points'] if p['url'] == f'/teacher/task/{t.id}')
    assert '2 of 4 submitted' in pt['label'] and '1 late' in pt['label'] and '1 to mark' in pt['label'] and '1 provisional' in pt['label']
    ck = next(p for p in d['phases'][0]['points'] if p['text'] == 'Weekly check-in')
    assert 'fewer than 3' in ck['label'] and 'mood' not in json.dumps(d)            # class totals only, from 3 answers
    assert d['role'] == 'teacher' and any(m['url'] == f'/teacher/task/{t.id}' for m in d['milestones'])


def test_student_page_has_the_timeline_and_keeps_the_list(content, login):
    _term(content)
    make_user(content, 'stu')
    content.add(Task(course_id=1, title='Gate 1', description='x', max_points=10, due_at=now() + timedelta(days=2)))
    content.commit()
    s = login('stu')
    html = s.get('/timeline').text
    assert '<section class="ctl" id="ctl" aria-labelledby="ctl-h" hidden>' in html        # shown by the script only
    assert '<script type="application/json" id="ctl-data">' in html and 'coursetl.js' in html
    assert 'class="ctl-needle" role="slider" tabindex="0"' in html
    assert '<ul class="timeline">' in html and 'Gate 1' in html                            # the list stays (no script, screen readers)
    d = _data(html)
    assert d['role'] == 'student' and d['text']['slider'] == 'Timeline position' and d['months'][0] == 'Jan'
    s.post('/ui-language', {'lang': 'bn', 'next': '/timeline'})
    html = s.get('/timeline').text
    d = _data(html)
    assert d['phases'][0]['chip'] == 'সপ্তাহ 1' and d['months'][11] == 'ডিসে' and d['text']['hint_keys'] == 'আধা সপ্তাহ'
    assert 'নির্দেশকটি টেনে সরান' in html and d['spans'][0]['label'] == 'পাঠদানের সপ্তাহ'


def test_teacher_page_and_links(content, login):
    _term(content)
    make_user(content, 'fac', role='faculty')
    s = login('fac')
    html = s.get('/teacher/timeline').text
    assert _data(html)['role'] == 'teacher' and '<h2>Week by week</h2>' in html
    assert 'href="/teacher/timeline"' in s.get('/teacher').text                         # from the dashboard and the More menu
    make_user(content, 'stu')
    assert login('stu').get('/teacher/timeline').status_code in (303, 403, 404)       # students cannot open it


def test_csp_safe_and_no_words_in_the_script():
    js = open(os.path.join(ROOT, 'static', 'coursetl.js'), encoding='utf-8').read()
    assert 'innerHTML' not in js and 'eval(' not in js
    for word in ('Week', 'Today', 'Drag', 'Exams', 'Teaching'):
        assert f"'{word}" not in js, word
    tpl = open(os.path.join(ROOT, 'templates', '_coursetl.html'), encoding='utf-8').read()
    assert 'style=' not in tpl and re.findall(r'<script(?![^>]*(?:src=|type="application/json"))', tpl) == []


def test_phase_colours_pass_aa_in_both_themes():
    css = open(os.path.join(ROOT, 'static', 'style.css'), encoding='utf-8').read()
    def block(start):
        i = css.index(start)
        return css[i:css.index('}', i)]
    def toks(b):
        return dict(re.findall(r'(--[a-z0-9-]+):(#[0-9A-Fa-f]{6})', b))
    def lum(h):
        c = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
        return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
    def ratio(a, b):
        x, y = sorted((lum(a), lum(b)), reverse=True)
        return (x + 0.05) / (y + 0.05)
    for b in (block(':root{'), block(':root[data-theme=dark]{')):
        t = toks(b)
        low = [(f'--ph{i}', round(ratio(t[f'--ph{i}'], t['--on-phase']), 2)) for i in range(1, 10) if ratio(t[f'--ph{i}'], t['--on-phase']) < 4.5]
        assert low == [] and ratio(t['--ph-exam'], t['--on-phase']) >= 4.5


# ---------------- 2.15.1 ----------------

def test_teacher_card_lists_every_milestone_with_class_totals(content):
    from app.models import FormResponse, FormTemplate, Meeting, PeerForm, PeerResponse
    c, start = _term(content)
    a, b = make_user(content, 'stua', team='Team 01'), make_user(content, 'stub', team='Team 01')
    make_user(content, 'stuc')
    when = now() + timedelta(days=1)
    tpl = FormTemplate(course_id=1, kind='reflection', owner='individual', title='Weekly reflection', due_at=when, active=True, questions=[])
    pf = PeerForm(course_id=1, title='Mid-semester peer feedback', kind='peer', closes_at=when)
    content.add_all([tpl, pf, Meeting(course_id=1, team='Team 01', title='Sprint review', starts_at=when, status='scheduled')])
    content.commit()
    content.add_all([FormResponse(course_id=1, template_id=tpl.id, week=0, owner_key=f'u:{a.id}', status='submitted', answers={}),
                     PeerResponse(form_id=pf.id, course_id=1, from_user_id=a.id, to_key=f'u:{b.id}', status='submitted')])
    content.commit()
    with ctx.using(1):
        d = coursetl.teacher(content, c)
    pts = {p['text']: p['label'] for ph in d['phases'] for p in ph['points']}
    assert pts['Weekly reflection'] == '1 of 3 submitted'
    assert pts['Mid-semester peer feedback'] == '1 of 2 completed'                     # two teammates, one each
    assert pts['Sprint review'] == 'Team 01'                                           # no "Team Team 01"
    names = {m['name'] for m in d['milestones']}
    assert {'Weekly reflection', 'Mid-semester peer feedback', 'Sprint review'} <= names
    assert 'stua' not in json.dumps(d) and 'stub' not in json.dumps(d)                 # class totals only


def test_labels_placed_from_real_boxes_and_readable_over_the_needle():
    js = open(os.path.join(ROOT, 'static', 'coursetl.js'), encoding='utf-8').read()
    assert 'document.fonts.ready' in js and "k.lb.getBoundingClientRect()" in js and 'hmax' in js
    css = open(os.path.join(ROOT, 'static', 'style.css'), encoding='utf-8').read()
    lab = css.split('.ctl-mslabel{', 1)[1].split('}', 1)[0]
    assert 'z-index:6' in lab and 'background:var(--paper)' in lab


def test_meetings_at_the_same_time_are_one_line(content):
    from app.models import Meeting
    c, _ = _term(content)
    when = now() + timedelta(days=1)
    content.add_all([Meeting(course_id=1, team=f'Team 0{i}', title=f'Team 0{i}: Sprint review', starts_at=when, status='scheduled') for i in range(1, 4)])
    content.commit()
    with ctx.using(1):
        d = coursetl.teacher(content, c)
    pts = [p for ph in d['phases'] for p in ph['points'] if 'meeting' in p['text']]
    assert len(pts) == 1 and pts[0]['text'] == '3 team meetings' and pts[0]['label'] == 'Team 01, Team 02, Team 03'
