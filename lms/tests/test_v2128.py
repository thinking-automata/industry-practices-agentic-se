"""2.12.8 (Q-10): the optional weekly check-in inside the weekly reflection."""
from sqlalchemy import select

from app import checkins as CK, ctx, policy, settings
from app.models import CheckIn, FormResponse, FormTemplate
from conftest import make_user


def _tpl(db):
    t = FormTemplate(course_id=1, kind='reflection', title='Weekly reflection', owner='individual',
                     questions=[{'id': 'q1', 'type': 'long', 'text': 'What did you learn?'}], weeks=[1])
    db.add(t)
    db.commit()
    return t


def _named(db, on):
    with ctx.using(1):
        settings.put(db, 'checkin', {'enabled': True, 'named': on})
        db.commit()
    policy.clear()


def _v(db):
    db.expire_all()
    r = db.scalar(select(FormResponse).order_by(FormResponse.id.desc()))
    return str(r.version) if r else ''


def test_the_question_is_shown_and_skippable(content, login):
    stu = make_user(content, 'stu')
    t = _tpl(content)
    s = login('stu')
    page = s.get(f'/forms/{t.id}?week=1').text
    assert 'How is the course going for you this week?' in page and 'only the class total' in page
    s.post(f'/forms/{t.id}/save?week=1', {'q_1': 'x', 'q_q1': 'Agents', 'submit': '1', 'checkin_mood': 'none'})   # AC1: skipped
    assert content.scalar(select(CheckIn)) is None
    s.post(f'/forms/{t.id}/save?week=1', {'q_q1': 'Agents', 'submit': '1', 'version': _v(content), 'checkin_mood': '4', 'checkin_comment': 'Busy week'})
    c = content.scalar(select(CheckIn))
    assert (c.mood, c.comment, c.week) == (4, 'Busy week', 1)
    s.post(f'/forms/{t.id}/save?week=1', {'q_q1': 'Agents', 'submit': '1', 'version': _v(content), 'checkin_mood': 'none'})   # taken back
    content.expire_all()
    assert content.scalar(select(CheckIn)) is None


def test_aggregate_hidden_below_three_answers(content, login):
    t = _tpl(content)
    make_user(content, 'teach', role='faculty')
    studs = [make_user(content, f's{i}') for i in range(3)]
    for i, u in enumerate(studs[:2]):
        login(u.username).post(f'/forms/{t.id}/save?week=1', {'q_q1': 'x', 'draft': '1', 'checkin_mood': str(5 - i), 'checkin_comment': f'note {i}'})
    te = login('teach')
    page = te.get(f'/teacher/forms/{t.id}?week=1').text
    assert '2 answers so far' in page and 'note 0' not in page and 'Very good' not in page                  # AC2
    login(studs[2].username).post(f'/forms/{t.id}/save?week=1', {'q_q1': 'x', 'draft': '1', 'checkin_mood': '1'})
    page = te.get(f'/teacher/forms/{t.id}?week=1').text
    assert '3 answers' in page and 'average 3.3 of 5' in page and 'note 0' in page and 'Who answered' not in page   # never a name


def test_very_bad_twice_reaches_needs_you_now_only_when_named(content, login):
    t = FormTemplate(course_id=1, kind='reflection', title='Weekly reflection', owner='individual', questions=[], weeks=[1, 2])
    content.add(t)
    stu = make_user(content, 'stu')
    make_user(content, 'teach', role='faculty')
    content.add_all([CheckIn(course_id=1, user_id=stu.id, week=1, mood=1), CheckIn(course_id=1, user_id=stu.id, week=2, mood=1)])
    content.commit()
    te = login('teach')
    assert 'very bad' not in te.get('/teacher').text                                                         # AC3: not named
    _named(content, True)
    assert 'in the weekly check-in two weeks running' in te.get('/teacher').text
    with ctx.using(1):
        assert [u.id for u, _ in CK.struggling(content, 1)] == [stu.id]
    page = te.get(f'/teacher/forms/{t.id}?week=2').text
    assert 'Stu' in page and 'Who answered' in page                                                          # named view


def test_course_can_turn_it_off(content, login):
    make_user(content, 'stu')
    make_user(content, 'teach', role='faculty')
    t = _tpl(content)
    login('teach').post('/teacher/course/features', {'disc_anonymous': '1', 'reply_days': '2'})              # box left unticked
    assert 'How is the course going' not in login('stu').get(f'/forms/{t.id}?week=1').text
