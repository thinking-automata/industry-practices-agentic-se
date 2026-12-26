"""2.16.2: fixes from the rehearsal of the new-teacher journey.

1 a new course starts with a neutral weighting; 2 its emails and its sign-up pages carry the course's own name; 3 the N8 box says
only what the teacher does; 4 plain wording for a quiz without questions; 5 the peer review flash in the normal date format;
6 Materials keep the way back to the guided setup; 7 the CO-PO matrix label stays with its table; 8 View the course plan in the
browser; 9 long links in demo emails wrap.
"""
import io
from datetime import timedelta

from conftest import Client, make_user
from app import mailer
from app.demo import guide as G, newcourse as NC
from app.models import Course, DemoMail, Term, now


def _new_course(db):
    from app import courses
    t = Term(name='Spring 2099')
    db.add(t)
    db.flush()
    c = courses.new_course(db, code='NEW-101', title='Brand New Course', term_id=t.id, status='active')
    db.commit()
    return c


def test_new_course_starts_with_a_neutral_weighting(db, login):
    c = _new_course(db)
    keys = [w['key'] for w in c.settings['weights']]
    assert keys == ['assignments', 'midterm', 'final', 'quizzes'] and sum(w['weight'] for w in c.settings['weights']) == 100
    assert 'gate1' not in keys
    NC.build(db)
    db.commit()
    assert [w['key'] for w in NC.course(db, NC.env(db)).settings['weights']][0] == 'assignments'


def test_course_emails_and_signup_pages_use_the_course_name(db, login):
    NC.build(db)
    db.commit()
    c = NC.course(db, NC.env(db))
    assert mailer.course_sender(c.id) == 'Software Project Management (Orangebd LMS)'
    assert mailer.course_sender(1) is None                                 # the default sign-up course keeps the site sender
    anon = Client()
    anon.get(f'/signup?code={c.join_code}')
    r = anon.post('/signup', {'email': NC.email_of(NC.LATE[1]), 'full_name': NC.LATE[1], 'password': 'Late-student-pass-9',
                              'confirm': 'Late-student-pass-9', 'join_code': c.join_code})
    assert 'Software Project Management' in r.text.split('<footer')[1] and 'Industry Practices' not in r.text.split('<footer')[1]
    m = db.query(DemoMail).filter(DemoMail.to_addr == NC.email_of(NC.LATE[1])).one()
    assert m.from_name == 'Software Project Management (Orangebd LMS)'


def test_n8_box_is_about_the_teacher_and_the_centre_has_the_restore_note(db, login):
    assert 'snapshot' not in G.step('newcourse', 8)[3].lower()
    NC.build(db)
    db.commit()
    make_user(db, 'boss', role='admin')
    page = login('boss').get('/admin/demo').text
    assert 'Before way 2 (N8), restore the snapshot' in page


def test_quiz_without_questions_says_so_plainly(db, login):
    make_user(db, 'teach', role='faculty')
    t = login('teach')
    t.get('/teacher/author/new')
    r = t.post('/teacher/author/new', {'title': 'Empty', 'week': '1', 'kind': 'graded'})
    page = t.get(r.headers['location']).text
    assert 'Add at least one question before unlocking.' in page and 'non-empty list' not in page


def test_peer_review_flash_uses_the_normal_date_format(db, login):
    make_user(db, 'teach', role='faculty')
    t = login('teach')
    t.get('/teacher/feedback-forms')
    r = t.post('/teacher/feedback-forms', {'title': 'PR', 'kind': 'peer', 'dimensions': 'Contribution', 'scale': '5', 'opens_at': '2027-02-01T09:00'},
               follow_redirects=True)
    assert '2027-02-01T09:00' not in r.text and 'Feb 2027' in r.text


def test_materials_keep_the_way_back_to_the_guide(db, login):
    make_user(db, 'teach', role='faculty')
    t = login('teach')
    t.get('/teacher/materials?next=/teacher/course/guided%3Fstep%3D10')
    r = t.post('/teacher/materials', {'week': '1', 'title': 'PMI', 'source': 'link', 'url': 'https://www.pmi.org/', 'next': '/teacher/course/guided?step=10'})
    assert r.headers['location'].startswith('/teacher/materials?next=') and '← Guided course setup' in t.get(r.headers['location']).text
    r = t.post('/teacher/materials/note', {'week': '1', 'note': 'Hi', 'next': '/teacher/course/guided?step=10'})
    assert r.headers['location'].startswith('/teacher/materials?next=')


def test_course_plan_view_opens_inline(db, login):
    make_user(db, 'teach', role='faculty')
    t = login('teach')
    assert t.get('/teacher/course/plan.pdf?view=1').headers['content-disposition'].startswith('inline')
    assert t.get('/teacher/course/plan.pdf').headers['content-disposition'].startswith('attachment')
    assert '/teacher/course/plan.pdf?view=1' in t.get('/teacher/course/guided?step=11').text


def test_course_plan_builds_with_many_outcomes(db, login):
    """Many COs: the PDF builds (the label-and-matrix page break was checked by rendering the pages)."""
    from app import copo, courseplan, ctx
    make_user(db, 'teach', role='faculty')
    c = db.get(Course, 1)
    st = {'cos': [{'code': f'CO{i}', 'text': 'Outcome text that is long enough to wrap onto a second line ' * 2, 'assessed': ''}
                  for i in range(1, 11)], 'pos': [{'code': 'PO1', 'text': 'K'}], 'map': {f'CO{i}': {'PO1': 2} for i in range(1, 11)}}
    with ctx.using(1):
        copo.save(db, c, st)
        db.commit()
        data = courseplan.build(db, 1)
    assert data[:4] == b'%PDF' and len(data) > 10000


def test_long_links_wrap_in_demo_mail():
    assert 'breakall' in open('app/templates/demo/mail.html').read()
