"""2.11.6 (QW-5): safer discussions. Anonymous to classmates, Endorse, "Same question" (+1), Follow (delivered by QW-4)."""
from app import mailer
from app.models import Notification, Post, Thread, ThreadMark, User
from conftest import make_user
from test_admin import owner


def _setup(db):
    for n in ('ana', 'ben', 'cai'):
        make_user(db, n)
    make_user(db, 'teach', role='faculty')
    return {u.username: u for u in db.query(User)}


def _ask(s, title='Stuck on setup', anon=True):
    r = s.post('/discussions/new', {'title': title, 'body': 'Where is the config?', 'kind': 'question', **({'anonymous': '1'} if anon else {})})
    return int(r.headers['location'].rsplit('/', 1)[1])


def test_anonymous_to_classmates_names_to_staff_and_the_author_can_edit(db, login):
    u = _setup(db)
    a, b, t = login('ana'), login('ben'), login('teach')
    tid = _ask(a)
    first = db.query(Post).filter_by(thread_id=tid).one()
    assert first.anonymous
    for page in (b.get('/discussions').text, b.get(f'/discussions/{tid}').text):                       # AC1: classmates
        assert 'Anonymous classmate' in page and u['ana'].full_name not in page
    for page in (t.get('/discussions').text, t.get(f'/discussions/{tid}').text):                       # staff: name + marker
        assert u['ana'].full_name in page and 'anonymous to students' in page
    own = a.get(f'/discussions/{tid}').text
    assert 'Anonymous classmate</b> (you)' in own and f'?edit={first.id}' in own                       # AC3
    a.post(f'/discussions/{tid}/post/{first.id}/edit', {'body': 'Found it, but why?'})
    db.expire_all()
    assert db.get(Post, first.id).body == 'Found it, but why?' and db.get(Post, first.id).anonymous
    # teachers cannot post anonymously, even if they tick the box
    t.post(f'/discussions/{tid}/reply', {'body': 'See Week 1.', 'anonymous': '1'})
    assert not db.query(Post).filter_by(body='See Week 1.').one().anonymous


def test_admin_viewing_as_a_student_sees_the_anonymised_name(content, login):
    db = content
    owner(db)
    u = _setup(db)
    tid = _ask(login('ana'))
    c = login('owner')
    assert u['ana'].full_name in c.get(f'/discussions/{tid}').text                                     # as admin: the name
    c.post(f'/admin/view-as/{u["ben"].id}')
    page = c.get(f'/discussions/{tid}').text                                                           # AC2
    assert 'Anonymous classmate' in page and u['ana'].full_name not in page
    assert c.post(f'/discussions/{tid}/reply', {'body': 'x'}).status_code == 403                       # still read-only


def test_teacher_turns_anonymity_off_and_old_posts_stay_anonymous(db, login):
    u = _setup(db)
    a, b, t = login('ana'), login('ben'), login('teach')
    tid = _ask(a)
    assert 'Students may post anonymously to classmates' in t.get('/teacher/course').text
    t.post('/teacher/course/features', {k: '1' for k in ('discussions', 'reminders')})                 # box left unticked
    assert 'Post anonymously to classmates' not in b.get('/discussions').text
    tid2 = _ask(b, 'Second one')
    assert not db.query(Post).filter_by(thread_id=tid2).one().anonymous                                # AC4: no new anonymous
    assert 'Anonymous classmate' in b.get(f'/discussions/{tid}').text                                   # old one stays
    assert u['ana'].full_name not in b.get(f'/discussions/{tid}').text


def test_same_question_endorse_and_unanswered_count(db, login):
    _setup(db)
    a, b, c, t = login('ana'), login('ben'), login('cai'), login('teach')
    quiet = _ask(a, 'A quiet one', anon=False)
    busy = _ask(a, 'A popular one', anon=False)
    for s in (b, c):
        s.post(f'/discussions/{busy}/mark', {'kind': 'same', 'back': 'list'})
    assert db.query(ThreadMark).filter_by(thread_id=busy, kind='same').count() == 2
    assert a.post(f'/discussions/{busy}/mark', {'kind': 'same'}).headers['location'].startswith('/discussions/')
    assert db.query(ThreadMark).filter_by(thread_id=busy, kind='same').count() == 2                     # not on your own question
    page = b.get('/discussions').text
    assert page.index('A popular one') < page.index('A quiet one')                                      # sorted by +1
    assert 'samebtn on' in page and '+1 Same question · 2' in page                                      # AC5: one tap, shown
    b.post(f'/discussions/{busy}/mark', {'kind': 'same'})                                               # tap again: taken back
    assert db.query(ThreadMark).filter_by(thread_id=busy, kind='same').count() == 1
    assert '2</b> student questions' in t.get('/teacher').text                                         # AC6 before
    c.post(f'/discussions/{busy}/reply', {'body': 'Try restarting.'})
    reply = db.query(Post).filter_by(body='Try restarting.').one()
    assert b.post(f'/discussions/{busy}/post/{reply.id}/endorse', {'on': '1'}).status_code == 403       # students cannot
    t.post(f'/discussions/{busy}/post/{reply.id}/endorse', {'on': '1'})
    db.expire_all()
    assert db.get(Post, reply.id).endorsed_by and db.get(Thread, busy).answered
    assert 'Endorsed by teacher' in b.get(f'/discussions/{busy}').text
    assert '1</b> student question' in t.get('/teacher').text                                          # AC6 after
    page = b.get('/discussions').text
    assert page.index('A quiet one') < page.index('A popular one')                                      # unanswered first


def test_follow_notifies_by_the_readers_choice_and_never_names_anonymous_writers(db, login):
    u = _setup(db)
    a, b, c = login('ana'), login('ben'), login('cai')
    tid = _ask(a, anon=False)                                                                           # ana follows her own
    b.post(f'/discussions/{tid}/mark', {'kind': 'follow'})
    ben = db.get(User, u['ben'].id)
    ben.email_prefs = {'modes': {'discussions': 'instant'}}
    db.commit()
    mailer.OUTBOX.clear()
    c.post(f'/discussions/{tid}/reply', {'body': 'Me too', 'anonymous': '1'})
    ns = {n.user_id: n for n in db.query(Notification).filter_by(kind='discussion')}
    assert set(ns) == {u['ana'].id, u['ben'].id}                                                        # not the writer
    assert all('Anonymous classmate' in n.text and u['cai'].full_name not in n.text for n in ns.values())
    assert ns[u['ben'].id].channel == 'email' or not u['ben'].email_verified                            # instant for ben
    assert ns[u['ana'].id].channel == 'inapp'                                                           # default: daily digest
    assert db.query(ThreadMark).filter_by(thread_id=tid, user_id=u['cai'].id, kind='follow').count() == 1   # replier follows
