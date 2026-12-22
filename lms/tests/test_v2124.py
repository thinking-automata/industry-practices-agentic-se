"""2.12.4 (Q-2): structured rubrics with CO tags: templates, click-to-score, students see the scored rubric after release,
changing a rubric after marking warns and keeps old scores, the old text rubric converts."""
from datetime import timedelta

from sqlalchemy import select

from app import rubrics as RB
from app.assist import grading
from app.models import Submission, Task, now
from conftest import make_user


def _setup(content, login, rubric=None):
    stu = make_user(content, 'stu')
    make_user(content, 'teach', role='faculty')
    t = Task(course_id=1, title='Gate 1', description='x', max_points=20, due_at=now() + timedelta(days=2),
             rubric=rubric or '- States the problem (4)\n- Names the users (3)\n- Evidence (3)')
    content.add(t)
    content.commit()
    s = login('stu')
    s.post(f'/student/task/{t.id}', {'text': 'My problem statement'})
    sub = content.scalar(select(Submission).where(Submission.task_id == t.id))
    return stu, t, s, login('teach'), sub


def _form_from(rub):
    f = {}
    for i, c in enumerate(rub['criteria'], 1):
        f[f'c{i}_name'] = c['name']
        f[f'c{i}_cos'] = ', '.join(c['cos'])
        for j, lv in enumerate(c['levels'], 1):
            f[f'c{i}_l{j}_points'], f[f'c{i}_l{j}_label'], f[f'c{i}_l{j}_desc'] = str(lv['points']), lv['label'], lv['desc']
    return f


def test_template_save_with_co_tags_and_click_to_score(content, login):
    stu, t, s, te, sub = _setup(content, login)
    page = te.get(f'/teacher/task/{t.id}/rubric?start=report').text
    assert 'Problem and purpose' in page and 'Starter template' in page
    rub = RB.starter('report')
    form = _form_from(rub)
    form['c1_cos'] = 'CO1, co3'
    te.post(f'/teacher/task/{t.id}/rubric', form)
    content.expire_all()
    t = content.get(Task, t.id)
    assert len(t.rubric_data['criteria']) == 4 and t.rubric_data['criteria'][0]['cos'] == ['CO1', 'CO3']
    assert RB.max_raw(t.rubric_data) == 10
    assert 'rublevel' in te.get(f'/teacher/submission/{sub.id}').text                                       # radio levels
    picks = {f'pick_c{i}': '1' for i in range(1, 5)}                                                         # "Good" everywhere
    te.post(f'/teacher/submission/{sub.id}/grade', {**picks, 'grade': '', 'feedback': 'Solid.'})
    content.expire_all()
    sub = content.get(Submission, sub.id)
    assert sub.rubric_marks['raw'] == 3 + 2 + 1.5 + 0.5 and sub.grade == 14.0                               # 7 / 10 of 20 marks
    page = s.get(f'/student/task/{t.id}').text
    assert 'Your scored rubric' in page and 'Good' in page and '7 / 10' in page                              # AC2 after release


def test_scores_hidden_until_released_and_partial_picks_do_not_grade(content, login):
    stu, t, s, te, sub = _setup(content, login)
    t.rubric_data = RB.starter('project')
    content.commit()
    te.post(f'/teacher/submission/{sub.id}/grade', {'pick_c1': '0', 'grade': '', 'feedback': ''})        # one criterion only
    content.expire_all()
    sub = content.get(Submission, sub.id)
    assert sub.grade is None and sub.rubric_marks['picks'] == {'c1': 0}
    assert 'Your scored rubric' not in s.get(f'/student/task/{t.id}').text                                    # not released
    assert 'Works as specified' in s.get(f'/student/task/{t.id}').text                                       # the rubric itself is shown


def test_changing_the_rubric_after_marking_warns_and_keeps_old_scores(content, login):
    stu, t, s, te, sub = _setup(content, login)
    t.rubric_data = RB.starter('report')
    content.commit()
    te.post(f'/teacher/submission/{sub.id}/grade', {**{f'pick_c{i}': '0' for i in range(1, 5)}, 'grade': '', 'feedback': ''})
    assert 'were already marked' in te.get(f'/teacher/task/{t.id}/rubric').text                              # warns before saving
    form = _form_from(RB.starter('report'))
    form['c1_l1_points'] = '8'                                                                               # change the rubric
    r = te.post(f'/teacher/task/{t.id}/rubric', form, follow_redirects=True)
    assert 'marked with the earlier version' in r.text                                                       # AC3: warns
    content.expire_all()
    sub = content.get(Submission, sub.id)
    assert sub.grade == 20.0 and sub.rubric_marks['rubric']['criteria'][0]['levels'][0]['points'] == 4      # old scores kept
    assert 'earlier version of the rubric' in te.get(f'/teacher/submission/{sub.id}').text


def test_text_rubric_is_read_only_and_converts(content, login):
    stu, t, s, te, sub = _setup(content, login, rubric='| Criterion | Points | Descriptor |\n|---|---|---|\n| Clarity | 5 | Easy to follow (CO2) |\n| Evidence | 5 | Sources cited |')
    page = te.get(f'/teacher/task/{t.id}/rubric?convert=1').text
    assert 'Converted from the text rubric' in page and 'value="Clarity"' in page and 'value="CO2"' in page    # AC4
    rub = RB.from_text(t.rubric)
    assert [c['name'] for c in rub['criteria']] == ['Clarity', 'Evidence'] and [lv['points'] for lv in rub['criteria'][0]['levels']] == [5, 2.5, 0]
    content.expire_all()
    assert content.get(Task, t.id).rubric_data is None                                                       # nothing saved yet
    assert 'The text rubric (read-only)' in page


def test_editor_validation_and_ai_reads_the_structure(content, login):
    stu, t, s, te, sub = _setup(content, login)
    r = te.post(f'/teacher/task/{t.id}/rubric', {'c1_name': 'Only one level', 'c1_l1_points': '3', 'c1_l1_label': 'Full'}, follow_redirects=True)
    assert 'needs 2 to 5 levels' in r.text
    content.expire_all()
    t = content.get(Task, t.id)
    assert t.rubric_data is None
    t.rubric_data = RB.starter('presentation')
    content.commit()
    crit = grading.criteria(t)
    assert [c['name'] for c in crit] == ['Content', 'Demo', 'Delivery and time', 'Questions'] and crit[0]['max'] == 4
    make_user(content, 'helper', role='ta')
    assert login('helper').post(f'/teacher/task/{t.id}/rubric', _form_from(RB.starter('report'))).status_code == 403
