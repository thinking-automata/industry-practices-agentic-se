"""LMS 2.12.15: two-step sign-in (audit item S22, ASVS 5.0 6.3.3). Secrets are generated here; no real account, no real email."""
import re
import time

import pyotp
import pytest
from cryptography.fernet import Fernet

from conftest import PASSWORD, Client, make_user
from app import config, mfa
from app.models import MfaRecoveryCode, User, UserSession


@pytest.fixture(autouse=True)
def mfa_on(monkeypatch):
    monkeypatch.setattr(config, 'AI_KEY_KEK', Fernet.generate_key().decode())
    monkeypatch.setattr(config, 'MFA_REQUIRED', True)


def enrol(db, u):
    """Turn MFA on for u directly; returns (secret, recovery codes). The code used here is from the previous step."""
    secret = mfa.start(u, None)
    codes = mfa.confirm(db, u, pyotp.TOTP(secret).at(time.time() - 30), None)
    db.commit()
    return secret, codes


def code_at(secret, offset_steps=0):
    return pyotp.TOTP(secret).at(time.time() + 30 * offset_steps)


def password_step(c, username):
    c.get('/login')
    r = c.post('/login', {'username': username, 'password': PASSWORD})
    if r.headers.get('location') == '/login/mfa':
        c.get('/login/mfa')                     # as a browser does: the page carries the new session's CSRF token
    return r


def test_faculty_without_mfa_can_only_reach_enrolment_then_enrols(db):
    make_user(db, 'teach', role='faculty')
    c = Client()
    r = password_step(c, 'teach')
    assert r.status_code == 303
    r = c.get('/teacher', follow_redirects=False)
    assert r.status_code == 303 and r.headers['location'] == '/account/mfa'
    page = c.get('/account/mfa').text
    assert 'data:image/svg+xml;base64,' in page and 'Required for your role' in page
    secret = re.search(r'<code class="mono">([A-Z2-7 ]+)</code>', page).group(1).replace(' ', '')
    u = db.query(User).filter_by(username='teach').one()
    r = c.post('/account/mfa/enable', {'password': 'wrong-password', 'code': code_at(secret)})
    assert r.status_code == 400
    r = c.post('/account/mfa/enable', {'password': PASSWORD, 'code': code_at(secret)})
    assert r.status_code == 200 and 'Save these ten recovery codes' in r.text
    assert len(re.findall(r'<li>[a-z2-9]{5}-[a-z2-9]{5}</li>', r.text)) == 10
    db.refresh(u)
    assert u.mfa_enabled and u.mfa_pending is None and db.query(MfaRecoveryCode).filter_by(user_id=u.id).count() == 10
    assert c.get('/teacher', follow_redirects=False).status_code == 200


def test_first_time_teacher_chooses_password_then_enrols(db):
    make_user(db, 'shamim', role='faculty', must_change=True)
    c = Client()
    password_step(c, 'shamim')
    assert 'Step 1 of 2' in c.get('/account/password').text
    r = c.post('/account/password', {'current': PASSWORD, 'new': 'a-new-own-password', 'confirm': 'a-new-own-password'})
    assert r.status_code == 303
    r = c.get(r.headers['location'], follow_redirects=False)
    assert r.status_code == 303 and r.headers['location'] == '/account/mfa'


def test_login_needs_the_second_step_and_half_done_is_not_signed_in(db):
    u = make_user(db, 'teach', role='faculty')
    secret, _ = enrol(db, u)
    c = Client()
    r = password_step(c, 'teach')
    assert r.status_code == 303 and r.headers['location'] == '/login/mfa'
    assert db.query(UserSession).count() == 0                                   # no session row yet
    r = c.get('/teacher', follow_redirects=False)
    assert r.status_code == 303 and r.headers['location'].startswith('/login')  # not signed in
    assert c.post('/login/mfa', {'code': '000000'}).status_code == 401
    r = c.post('/login/mfa', {'code': code_at(secret, 1)})
    assert r.status_code == 303 and db.query(UserSession).count() == 1
    assert c.get('/teacher', follow_redirects=False).status_code == 200


def test_a_used_code_cannot_be_replayed(db):
    u = make_user(db, 'teach', role='faculty')
    secret, _ = enrol(db, u)
    code = code_at(secret, 1)
    a = Client()
    password_step(a, 'teach')
    assert a.post('/login/mfa', {'code': code}).status_code == 303
    b = Client()
    password_step(b, 'teach')
    assert b.post('/login/mfa', {'code': code}).status_code == 401              # same code, second time
    assert b.post('/login/mfa', {'code': code_at(secret, -1)}).status_code == 401   # an older step too


def test_a_recovery_code_works_once(db):
    u = make_user(db, 'teach', role='faculty')
    _, codes = enrol(db, u)
    a = Client()
    password_step(a, 'teach')
    r = a.post('/login/mfa', {'code': codes[0].upper()}, follow_redirects=True)
    assert r.status_code == 200 and '9 left' in r.text
    b = Client()
    password_step(b, 'teach')
    assert b.post('/login/mfa', {'code': codes[0]}).status_code == 401


def test_wrong_codes_slow_down_and_are_audited(db):
    from app.models import AuditLog
    u = make_user(db, 'teach', role='faculty')
    secret, _ = enrol(db, u)
    c = Client()
    password_step(c, 'teach')
    for _ in range(config.LOGIN_MAX_PER_USER - 1):
        assert c.post('/login/mfa', {'code': '123456'}).status_code == 401
    r = c.post('/login/mfa', {'code': '123456'})                              # 2.12.17 (M-1): the 5th ends the half-done sign-in
    assert r.status_code == 303 and r.headers['location'] == '/login'
    password_step(c, 'teach')
    r = c.post('/login/mfa', {'code': code_at(secret, 1)})
    assert r.status_code == 429 and 'seconds' in r.text                         # even the right code waits
    assert db.query(AuditLog).filter_by(action='mfa_failed').count() == config.LOGIN_MAX_PER_USER
    assert db.query(AuditLog).filter_by(action='mfa_throttled').count() == 1


def test_admins_and_faculty_cannot_turn_it_off_others_can(db):
    t = make_user(db, 'teach', role='faculty')
    s = make_user(db, 'stu')
    assert mfa.required(t) and not mfa.required(s)
    ts, _ = enrol(db, t)
    ss, scodes = enrol(db, s)
    tc = Client()
    password_step(tc, 'teach')
    tc.post('/login/mfa', {'code': code_at(ts, 1)})
    tc.get('/account/mfa')
    assert tc.post('/account/mfa/disable', {'password': PASSWORD, 'code': code_at(ts, 0)}).status_code == 403
    sc = Client()
    password_step(sc, 'stu')
    sc.post('/login/mfa', {'code': scodes[0]})                                 # a recovery code, so the current step stays unused
    sc.get('/account/mfa')
    sc.post('/account/mfa/disable', {'password': PASSWORD, 'code': code_at(ss, 0)})
    db.refresh(s)
    assert not s.mfa_enabled


def test_student_without_mfa_is_not_forced(db):
    make_user(db, 'stu')
    c = Client()
    password_step(c, 'stu')
    assert c.get('/student', follow_redirects=False).status_code == 200


def test_admin_reset_needs_reauth_typed_and_fresh_code(db):
    boss = make_user(db, 'boss', role='admin')
    t = make_user(db, 'teach', role='faculty')
    bs, bcodes = enrol(db, boss)
    enrol(db, t)
    sv = t.session_version
    c = Client()
    password_step(c, 'boss')
    c.post('/login/mfa', {'code': bcodes[0]})
    c.get(f'/admin/people/{t.id}')
    c.post(f'/admin/people/{t.id}/mfa-reset', {'password': PASSWORD, 'typed': 'RESET MFA teach', 'code': '000000'})
    db.refresh(t)
    assert t.mfa_enabled                                                        # a wrong code: nothing reset
    c.get(f'/admin/people/{t.id}')
    c.post(f'/admin/people/{t.id}/mfa-reset', {'password': PASSWORD, 'typed': 'RESET MFA teach', 'code': code_at(bs, 0)})
    db.refresh(t)
    assert not t.mfa_enabled and t.session_version == sv + 1
    assert db.query(MfaRecoveryCode).filter_by(user_id=t.id).count() == 0


def test_dangerous_actions_need_a_fresh_code(db):
    from app.security import check_danger
    boss = make_user(db, 'boss', role='admin')
    bs, _ = enrol(db, boss)
    assert 'authenticator' in check_danger(boss, PASSWORD, 'X', 'X', '')
    assert check_danger(boss, PASSWORD, 'X', 'X', code_at(bs, 1)) is None


def test_break_glass_cli_reset(db, capsys):
    from app import cli
    boss = make_user(db, 'boss', role='admin')
    enrol(db, boss)
    assert cli.main(['mfa-reset', '--username', 'boss']) == 0
    db.expire_all()
    assert not db.get(User, boss.id).mfa_enabled
    assert 'removed' in capsys.readouterr().out


def test_secret_is_bound_to_the_account_and_demo_personas_are_exempt(db):
    a, b = make_user(db, 'teach', role='faculty'), make_user(db, 'other', role='faculty')
    blob = mfa.seal('JBSWY3DPEHPK3PXP', a.id)
    assert mfa.open_(blob, a.id) == 'JBSWY3DPEHPK3PXP'
    with pytest.raises(mfa.MfaUnavailable):
        mfa.open_(blob, b.id)

    class Persona:
        demo_env_id, roles = 7, ['faculty']
    assert not mfa.required(Persona())


def test_qr_is_drawn_locally():
    uri = mfa.qr_data_uri('otpauth://totp/Orangebd%20LMS:teach?secret=JBSWY3DPEHPK3PXP&issuer=Orangebd%20LMS')
    assert uri.startswith('data:image/svg+xml;base64,') and 'http' not in uri.split(',', 1)[0]
