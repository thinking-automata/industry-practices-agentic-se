"""2.8.0: bilingual branded emails, Admin › Notify (preview, test to myself, confirm, one email per person, honest status,
preferences, rate limit), sign out everywhere."""
import pytest
from sqlalchemy import select

from conftest import make_user
from app import config, ctx, mailer, notify as N
from app.models import Course, CourseMember, Notice, NoticeRecipient, User


@pytest.fixture
def outbox():
    mailer.OUTBOX.clear()
    yield mailer.OUTBOX


SAMPLES = {
    'verify': ({'name': 'Rahim', 'link': 'https://x/verify', 'hours': 24, 'pending': True}, False),
    'reset': ({'name': 'Rahim', 'username': 'rahim', 'link': 'https://x/reset', 'minutes': 60}, False),
    'invite': ({'name': 'Rahim', 'username': 'rahim', 'link': 'https://x', 'roles': 'student'}, False),
    'test': ({'who': 'Admin'}, False),
    'team_invite': ({'name': 'Rahim', 'inviter': 'Karim Ali', 'team': 'Team 3', 'course': 'CSE-AgenticSE', 'members': 3, 'capacity': 5,
                     'path': '/invite/1', 'expires': 'Fri 23 Jan 2027, 23:59', 'deadline': None, 'message': 'Join us'}, True),
    'reminder': ({'title': 'Reminder', 'text': 'Gate 1 is due Friday.', 'path': '/student', 'course': 'CSE-AgenticSE'}, True),
    'announcement': ({'title': 'Lab room', 'body': 'Room 301.', 'author': 'Shamim', 'when': 'today'}, True),
    'results': ({'name': 'Rahim', 'title': 'Week 1 quiz', 'score': '8/10', 'percent': 80, 'summary': 'Good', 'full': False, 'items': [], 'link': 'https://x'}, True),
    'digest': ({'name': 'Shamim', 'day': 'Mon 4 Jan', 'week': 2, 'summary': None, 'summary_source': '', 'headline': [('Submissions', 3)],
                'pending': [], 'at_risk': [], 'quizzes': []}, True),
    'notice': ({'category': 'deadline', 'category_label': 'Deadline reminder', 'title': 'Gate 1', 'body': 'Due Friday 23:59.', 'link': None,
                'link_label': None, 'essential': False, 'name': 'Rahim', 'sender': 'Admin', 'when': 'now'}, True),
}


@pytest.mark.parametrize('name', sorted(SAMPLES))
def test_every_email_is_branded_bilingual_and_has_plain_text(db, name):
    c = db.scalar(select(Course).where(Course.code == 'CSE-AgenticSE'))
    data, course = SAMPLES[name]
    with ctx.using(c.id):
        msg = mailer.build('rahim@example.org', 'Subject', name, **data)
    html = msg.get_body(('html',)).get_content()
    text = msg.get_body(('plain',)).get_content()
    assert 'Developed by Jahidul Arafat · Orangebd LMS' in html and 'Developed by Jahidul Arafat' in text
    assert "Noto Sans Bengali" in html and 'name="viewport"' in html and 'max-width:620px' in html
    assert any('ঀ' <= ch <= '৿' for ch in html), 'Bangla text expected'
    imgs = [p.get_filename() for p in msg.walk() if p.get_content_maintype() == 'image']
    if course:                                          # course emails: the band with code and title, and the MBSTU logo
        assert 'CSE-AgenticSE' in html and 'Industry Practices in Agentic Software Engineering' in html and 'mbstu-logo.png' in imgs
    else:
        assert 'mbstu-logo.png' not in imgs and 'Industry Practices in Agentic Software Engineering' not in html
    assert 'orangebd-logo.png' in imgs


def _people(db):
    c = db.scalar(select(Course).where(Course.code == 'CSE-AgenticSE'))
    out = []
    for i, prefs in enumerate([None, {'announcement': False}, None]):
        u = make_user(db, f'nstud{i}', role='student')
        u = db.scalar(select(User).where(User.username == f'nstud{i}'))
        u.email_prefs = prefs
        m = db.scalar(select(CourseMember).where(CourseMember.user_id == u.id, CourseMember.course_id == c.id))
        if m is None:
            m = CourseMember(course_id=c.id, user_id=u.id, role='student')
            db.add(m)
        m.team = 'Team 9' if i < 2 else None
        out.append(u)
    db.commit()
    return c, out


def test_notify_review_test_confirm_send_and_status(db, login, outbox):
    c, studs = _people(db)
    make_user(db, 'boss', role='admin')
    a = login('boss')
    a.get('/admin/notify')
    r = a.post('/admin/notify', {'category': 'announcement', 'title': 'Lab moved', 'body': 'Lab is in Room 301.', 'mode': 'team',
                                 'course_id': str(c.id), 'team': 'Team 9', 'link': '/student'}, follow_redirects=False)
    nid = int(r.headers['location'].rsplit('/', 1)[1])
    page = a.get(f'/admin/notify/{nid}').text
    assert '<b>2</b> recipients' in page and 'Send a test to myself' in page and 'Type <b>2</b>' in page
    pv = a.get(f'/admin/notify/{nid}/preview')
    assert pv.headers['x-frame-options'] == 'SAMEORIGIN' and "default-src 'none'" in pv.headers['content-security-policy']
    assert 'Lab is in Room 301.' in pv.text and 'CSE-AgenticSE' in pv.text
    a.post(f'/admin/notify/{nid}/test')
    assert [m['To'] for m in outbox] == ['boss@example.edu'] and outbox[-1]['Subject'].startswith('[Test]')
    outbox.clear()
    assert 'Type 2 to confirm' in a.post(f'/admin/notify/{nid}/send', {'confirm': '3'}, follow_redirects=True).text
    assert not outbox
    a.post(f'/admin/notify/{nid}/send', {'confirm': '2'})
    rows = {r.user_id: r for r in db.scalars(select(NoticeRecipient).where(NoticeRecipient.notice_id == nid))}
    assert rows[studs[0].id].status == 'sent' and rows[studs[1].id].status == 'skipped' and 'turned this category off' in rows[studs[1].id].error
    assert [m['To'] for m in outbox] == [studs[0].email] and 'Cc' not in outbox[0] and 'Bcc' not in outbox[0]   # one email per person
    st = a.get(f'/admin/notify/{nid}').text
    assert '1</b> sent' in st and '1</b> skipped' in st
    assert 'already sent' in a.post(f'/admin/notify/{nid}/send', {'confirm': '2'}, follow_redirects=True).text


def test_account_and_urgent_always_go_and_the_rate_limit(db, login, outbox, monkeypatch):
    c, studs = _people(db)
    studs[1].email_prefs = {'announcement': False, 'policy': False, 'deadline': False, 'event': False}
    db.commit()
    make_user(db, 'boss', role='admin')
    a = login('boss')
    a.get('/admin/notify')
    r = a.post('/admin/notify', {'category': 'urgent', 'title': 'Server down', 'body': 'Back at 14:00.', 'mode': 'people',
                                 'people': f'{studs[1].username}'}, follow_redirects=False)
    nid = int(r.headers['location'].rsplit('/', 1)[1])
    a.post(f'/admin/notify/{nid}/send', {'confirm': '1'})
    assert outbox and outbox[-1]['To'] == studs[1].email
    monkeypatch.setattr(N, 'MAX_SENDS_PER_HOUR', 1)
    r = a.post('/admin/notify', {'category': 'urgent', 'title': 'Again', 'body': 'x', 'mode': 'people', 'people': studs[0].username},
               follow_redirects=False)
    nid2 = int(r.headers['location'].rsplit('/', 1)[1])
    assert 'notices an hour' in a.post(f'/admin/notify/{nid2}/send', {'confirm': '1'}, follow_redirects=True).text


def test_preferences_page_and_only_admins_notify(db, login):
    _, studs = _people(db)
    s = login(studs[0].username)
    assert s.get('/admin/notify').status_code == 403
    page = s.get('/account/email').text                                       # 2.11.4: My notifications (instant/daily/off)
    assert 'Urgent' in page and 'always' in page and 'Daily digest' in page
    s.post('/account/email', {'announcements': 'off', 'feedback': 'instant'})
    db.expire_all()
    u = db.get(User, studs[0].id)
    from app import notify as N
    assert u.email_prefs['modes']['announcements'] == 'off' and not N.wants(u, 'announcement') and N.wants(u, 'urgent')


def test_sign_out_everywhere_and_owner_protection(db, login, monkeypatch):
    make_user(db, 'boss', role='admin')
    make_user(db, 'victim', role='student')
    make_user(db, 'owner', role='admin')
    v = db.scalar(select(User).where(User.username == 'victim'))
    o = db.scalar(select(User).where(User.username == 'owner'))
    monkeypatch.setattr(config, 'OWNER_ADMIN_EMAIL', o.email.lower())
    sv = v.session_version
    b = login('victim')
    assert b.get('/student').status_code in (200, 303)
    a = login('boss')
    a.get(f'/admin/people/{v.id}')
    r = a.post(f'/admin/people/{v.id}/signout', follow_redirects=True)
    assert 'signed out everywhere' in r.text
    db.expire_all()
    assert db.get(User, v.id).session_version == sv + 1
    assert b.get('/student', follow_redirects=False).status_code in (302, 303, 401)        # the old session is gone
    assert 'Only the owner' in a.post(f'/admin/people/{o.id}/signout', follow_redirects=True).text


def test_bangla_draft_keeps_numbers_and_links():
    from app.assist import schemas
    facts = {'title': 'Gate 1', 'body': 'Due Friday 23:59. See https://x.example/a'}
    ok, _ = schemas.validate('notice_bn', {'title': 'Gate 1', 'body': 'Gate 1-এর Deadline Friday 23:59। দেখুন https://x.example/a'}, facts)
    assert ok and 'Deadline' in ok['body']
    bad, why = schemas.validate('notice_bn', {'title': 'Gate 1', 'body': 'Deadline Friday 22:00 https://evil.example'}, facts)
    assert bad is None and why
