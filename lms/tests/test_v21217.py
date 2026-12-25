"""LMS 2.12.17: fixes from the re-audit of two-step sign-in and the dependency check (security-audit-2026-12-25-mfa.md).
Secrets are generated here; mail goes only to the in-memory outbox, to example.edu test addresses."""
import json
import os
import re
import threading
import time
from datetime import timedelta

import pyotp
import pytest
from cryptography.fernet import Fernet

from conftest import PASSWORD, Client, make_user
from app import config, depcheck, mailer, mfa
from app.db import SessionLocal
from app.models import AuditLog, MfaRecoveryCode, User, now

HERE = os.path.dirname(__file__)


@pytest.fixture(autouse=True)
def mfa_on(monkeypatch):
    monkeypatch.setattr(config, 'AI_KEY_KEK', Fernet.generate_key().decode())
    monkeypatch.setattr(config, 'MFA_REQUIRED', True)
    monkeypatch.setattr(config, 'OWNER_ADMIN_EMAIL', 'owner@example.edu')
    mailer.OUTBOX.clear()


def enrol(db, u):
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
        c.get('/login/mfa')
    return r


def sent_to(addr):
    return [m for m in mailer.OUTBOX if m['To'] == addr]


# ---------------- M-1: a hard limit ----------------

def test_every_fifth_wrong_code_needs_the_password_and_twenty_lock(db):
    u = make_user(db, 'teach', role='faculty')
    secret, _ = enrol(db, u)
    outcomes = []
    for _ in range(config.MFA_FAILS_LOCK):
        outcomes.append(mfa.check(db, u, '000000')[1])
        db.commit()
    assert outcomes.count('relogin') == config.MFA_FAILS_LOCK // config.MFA_FAILS_RELOGIN - 1
    assert outcomes[config.MFA_FAILS_RELOGIN - 1] == 'relogin' and outcomes[-1] == 'just_locked'
    assert mfa.check(db, u, code_at(secret)) == (None, 'locked')            # even the right code
    db.commit()
    u.mfa_locked_until = now() - timedelta(seconds=1)                         # 24 hours later
    db.commit()
    assert mfa.check(db, u, code_at(secret))[1] == 'ok'
    db.commit()
    db.refresh(u)
    assert u.mfa_failures == 0 and u.mfa_locked_until is None


def test_lock_over_http_emails_the_person_and_the_owner(db, monkeypatch):
    u = make_user(db, 'teach', role='faculty')
    secret, _ = enrol(db, u)
    u.mfa_failures = config.MFA_FAILS_LOCK - 1
    db.commit()
    c = Client()
    password_step(c, 'teach')
    r = c.post('/login/mfa', {'code': '000000'})
    assert r.status_code == 423 and 'locked' in r.text
    assert len(sent_to('teach@example.edu')) == 1 and len(sent_to('owner@example.edu')) == 1
    assert 'locked after 20 wrong codes' in sent_to('owner@example.edu')[0]['Subject']
    assert db.query(AuditLog).filter_by(action='mfa_locked').count() == 1
    # the password again, then the right code: still locked
    password_step(c, 'teach')
    r = c.post('/login/mfa', {'code': code_at(secret)})
    assert r.status_code == 423
    # an admin unlocks it
    monkeypatch.setattr(config, 'MFA_REQUIRED', False)
    boss = make_user(db, 'boss', role='admin')
    db.commit()
    a = Client()
    a.login('boss')
    a.get(f'/admin/people/{u.id}')
    a.post(f'/admin/people/{u.id}/unlock')
    db.refresh(u)
    assert u.mfa_locked_until is None and u.mfa_failures == 0 and boss


def test_parallel_guesses_are_counted_one_at_a_time(db):
    u = make_user(db, 'teach', role='faculty')
    enrol(db, u)
    uid = u.id

    def guess():
        s = SessionLocal()
        try:
            mfa.check(s, s.get(User, uid), '000000')
            s.commit()
        finally:
            s.close()

    ts = [threading.Thread(target=guess) for _ in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    db.expire_all()
    assert db.get(User, uid).mfa_failures == 8                                 # no lost updates


# ---------------- L-1: single use is atomic ----------------

def test_the_same_code_twice_at_once_wins_once(db):
    u = make_user(db, 'teach', role='faculty')
    secret, codes = enrol(db, u)
    uid, code, results = u.id, code_at(secret, 1), []

    def use(c):
        s = SessionLocal()
        try:
            results.append(mfa.second_factor_ok(s, s.get(User, uid), c))
            s.commit()
        finally:
            s.close()

    for c in (code, codes[3]):
        results.clear()
        ts = [threading.Thread(target=use, args=(c,)) for _ in range(6)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        assert sum(1 for r in results if r) == 1, results


# ---------------- M-2: the setup secret ----------------

def test_setup_secret_belongs_to_one_session_and_dies_with_a_password_change(db):
    make_user(db, 'teach', role='faculty')
    db.commit()
    a, b = Client(), Client()
    password_step(a, 'teach')
    password_step(b, 'teach')
    grab = lambda c: re.search(r'<code class="mono">([A-Z2-7 ]+)</code>', c.get('/account/mfa').text).group(1).replace(' ', '')
    s1 = grab(a)
    assert grab(a) == s1                                                        # the same session sees the same secret
    s2 = grab(b)
    assert s2 != s1                                                             # another session gets its own
    r = b.post('/account/mfa/enable', {'password': PASSWORD, 'code': code_at(s1)})
    assert r.status_code == 400                                                 # the first session's secret is useless here
    u = db.query(User).filter_by(username='teach').one()
    db.refresh(u)
    assert u.mfa_pending is not None
    r = b.post('/account/password', {'current': PASSWORD, 'new': 'another-own-password', 'confirm': 'another-own-password'})
    assert r.status_code == 303
    db.refresh(u)
    assert u.mfa_pending is None
    assert len(sent_to('teach@example.edu')) == 1                               # M-5: told about the password change


def test_any_session_version_change_drops_the_pending_secret(db):
    u = make_user(db, 'teach', role='faculty')
    mfa.start(u, 'sid')
    db.commit()
    u.session_version += 1
    db.commit()
    db.refresh(u)
    assert u.mfa_pending is None


# ---------------- M-3, L-4: keys ----------------

def test_unreadable_secret_still_allows_a_recovery_code(db, monkeypatch):
    u = make_user(db, 'teach', role='faculty')
    secret, codes = enrol(db, u)
    old = config.AI_KEY_KEK
    monkeypatch.setattr(config, 'AI_KEY_KEK', Fernet.generate_key().decode() + ',' + old)   # rotated: old key still listed
    assert mfa.second_factor_ok(db, u, code_at(secret, 1)) == 'totp'
    db.commit()
    monkeypatch.setattr(config, 'AI_KEY_KEK', Fernet.generate_key().decode())                # lost: a different key
    assert mfa.second_factor_ok(db, u, code_at(secret, 1)) is None                          # no 500
    monkeypatch.setattr(config, 'AI_KEY_KEK', old)
    assert mfa.second_factor_ok(db, u, codes[0]) == 'recovery'
    assert db.query(AuditLog).filter_by(action='mfa_secret_unreadable').count() == 1


def test_recovery_codes_work_without_the_secret(db, monkeypatch):
    u = make_user(db, 'teach', role='faculty')
    _, codes = enrol(db, u)
    u.mfa_secret = b'not-a-fernet-token'
    db.commit()
    assert mfa.second_factor_ok(db, u, codes[1]) == 'recovery'


def test_startup_refuses_without_a_key_when_mfa_is_required(monkeypatch):
    from app.main import _check_mfa_vault
    monkeypatch.setattr(config, 'AI_KEY_KEK', '')
    with pytest.raises(RuntimeError, match='AI_KEY_KEK'):
        _check_mfa_vault()
    monkeypatch.setattr(config, 'AI_KEY_KEK', 'not-a-key')
    with pytest.raises(RuntimeError):
        _check_mfa_vault()
    monkeypatch.setattr(config, 'MFA_REQUIRED', False)
    _check_mfa_vault()


def test_totp_secrets_use_a_derived_key_and_old_ones_still_open(db):
    u = make_user(db, 'teach', role='faculty')
    raw = Fernet(config.AI_KEY_KEK.encode())
    blob = mfa.seal('JBSWY3DPEHPK3PXP', u.id)
    with pytest.raises(Exception):
        raw.decrypt(blob)                                                       # not the AI vault's key
    legacy = raw.encrypt(f'mfa:{u.id}:JBSWY3DPEHPK3PXP'.encode())                # sealed by 2.12.15/16
    assert mfa.open_(legacy, u.id) == 'JBSWY3DPEHPK3PXP'


def test_rotate_keys_cli(db, monkeypatch, capsys):
    from app import cli
    u = make_user(db, 'teach', role='faculty')
    secret, _ = enrol(db, u)
    old, new = config.AI_KEY_KEK, Fernet.generate_key().decode()
    monkeypatch.setattr(config, 'AI_KEY_KEK', f'{new},{old}')
    assert cli.main(['rotate-keys']) == 0
    assert 'two-step secrets: 1' in capsys.readouterr().out
    monkeypatch.setattr(config, 'AI_KEY_KEK', new)                              # the old key removed
    db.expire_all()
    assert mfa.open_(db.get(User, u.id).mfa_secret, u.id) == secret


# ---------------- L-2: recovery-code hashes ----------------

def test_recovery_codes_are_hmac_and_old_hashes_still_work(db):
    u = make_user(db, 'teach', role='faculty')
    _, codes = enrol(db, u)
    stored = {r.code_hash for r in db.query(MfaRecoveryCode).filter_by(user_id=u.id)}
    assert mfa._legacy_hash(codes[0]) not in stored and mfa._hash(codes[0]) in stored
    db.add(MfaRecoveryCode(user_id=u.id, code_hash=mfa._legacy_hash('abcde-fghjk'), created_at=now()))
    db.commit()
    assert mfa.use_recovery_code(db, u, 'abcde-fghjk') and not mfa.use_recovery_code(db, u, 'abcde-fghjk')


# ---------------- L-3: yes/no values ----------------

def test_unknown_boolean_values_stop_the_app(monkeypatch):
    monkeypatch.setenv('X_FLAG', 'ture')
    with pytest.raises(RuntimeError, match='X_FLAG'):
        config._bool('X_FLAG', True)
    for v, want in (('0', False), ('off', False), ('Yes', True), ('', True)):
        monkeypatch.setenv('X_FLAG', v)
        assert config._bool('X_FLAG', True) is want


# ---------------- M-5: admin actions ----------------

def test_only_the_owner_resets_the_owners_mfa_and_people_are_told(db):
    owner = make_user(db, 'owner', role='admin')
    owner.email = 'owner@example.edu'
    other = make_user(db, 'boss', role='admin')
    t = make_user(db, 'teach', role='faculty')
    enrol(db, owner)
    bs, _ = enrol(db, other)
    enrol(db, t)
    c = Client()
    password_step(c, 'boss')
    c.post('/login/mfa', {'code': code_at(bs, 0)})
    c.get(f'/admin/people/{owner.id}')
    c.post(f'/admin/people/{owner.id}/mfa-reset', {'password': PASSWORD, 'typed': 'RESET MFA owner', 'code': code_at(bs, 1)})
    db.refresh(owner)
    assert owner.mfa_enabled                                                    # refused
    c.get(f'/admin/people/{t.id}')
    c.post(f'/admin/people/{t.id}/mfa-reset', {'password': PASSWORD, 'typed': 'RESET MFA teach', 'code': code_at(bs, 1)})
    db.refresh(t)
    assert not t.mfa_enabled
    assert any('reset by an administrator' in m['Subject'] for m in sent_to('teach@example.edu'))


def test_staff_password_reset_needs_the_admins_step_up(db):
    boss = make_user(db, 'boss', role='admin')
    t = make_user(db, 'teach', role='faculty')
    s = make_user(db, 'stu')
    bs, _ = enrol(db, boss)
    old = t.password_hash
    c = Client()
    password_step(c, 'boss')
    c.post('/login/mfa', {'code': code_at(bs, 0)})
    c.get(f'/admin/people/{t.id}')
    assert 'RESET teach' in c.get(f'/admin/people/{t.id}').text
    c.post(f'/admin/people/{t.id}/reset', {'mode': 'otp'})
    db.refresh(t)
    assert t.password_hash == old                                               # no password, no code: refused
    r = c.post(f'/admin/people/{t.id}/reset', {'mode': 'otp', 'password': PASSWORD, 'typed': 'RESET teach', 'code': code_at(bs, 1)})
    db.refresh(t)
    assert r.status_code == 200 and t.password_hash != old
    assert any('reset by an administrator' in m['Subject'] for m in sent_to('teach@example.edu'))
    c.get(f'/admin/people/{s.id}')
    r = c.post(f'/admin/people/{s.id}/reset', {'mode': 'otp'})                  # a student: as before
    assert r.status_code == 200 and 'Password reset' in r.text


def test_turning_mfa_on_and_off_emails_the_person(db):
    s = make_user(db, 'stu')
    db.commit()
    c = Client()
    password_step(c, 'stu')
    page = c.get('/account/mfa').text
    secret = re.search(r'<code class="mono">([A-Z2-7 ]+)</code>', page).group(1).replace(' ', '')
    assert c.post('/account/mfa/enable', {'password': PASSWORD, 'code': code_at(secret)}).status_code == 200
    c.get('/account/mfa')
    c.post('/account/mfa/disable', {'password': PASSWORD, 'code': code_at(secret, 1)})
    subjects = [m['Subject'] for m in sent_to('stu@example.edu')]
    assert any('turned on' in x for x in subjects) and any('turned off' in x for x in subjects) and s


# ---------------- L-5, I-1, M-4, L-6: the dependency check ----------------

def dep_result(vulns, skipped=()):
    deps = [{'name': n, 'version': v, 'vulns': [{'id': i, 'aliases': al, 'fix_versions': fx}]} for n, v, i, al, fx in vulns]
    deps += [{'name': n, 'skip_reason': 'not on PyPI'} for n in skipped] + [{'name': 'fastapi', 'version': '0.168.4', 'vulns': []}]
    return {'checked_at': '2027-01-04T03:15+06:00', 'version': '2.12.17-rc.1', 'image': 'sha256:' + 'a' * 64, 'result': {'dependencies': deps}}


def test_two_failed_checks_in_a_row_email_once(db):
    depcheck.notify(db, dep_result([]))
    bad = {'checked_at': 'x', 'version': 'v', 'error': 'pip-audit gave no usable result'}
    assert depcheck.notify(db, bad) == 'no result'
    assert depcheck.notify(db, bad) == 'error notified' and len(mailer.OUTBOX) == 1
    assert 'failed 2 times' in mailer.OUTBOX[0]['Subject']
    assert depcheck.notify(db, bad) == 'no result' and len(mailer.OUTBOX) == 1
    assert depcheck.notify(db, None) == 'no result'


def test_state_is_not_saved_when_the_email_cannot_be_queued(db):
    depcheck.notify(db, dep_result([]))

    def broken(*a, **k):
        raise ConnectionError('redis down')
    new = dep_result([('jinja2', '3.1.6', 'PYSEC-2027-1', [], [])])
    with pytest.raises(ConnectionError):
        depcheck.notify(db, new, send=broken)
    assert depcheck.notify(db, new) == 'notified'                               # tried again next time


def test_pillow_note_only_for_its_advisory_and_skipped_packages_are_shown(db, login, tmp_path, monkeypatch):
    f = tmp_path / 'depcheck.json'
    monkeypatch.setenv('DEPCHECK_FILE', str(f))
    make_user(db, 'boss', role='admin')
    monkeypatch.setattr(config, 'MFA_REQUIRED', False)
    f.write_text(json.dumps(dep_result([('jinja2', '3.1.6', 'PYSEC-2027-1', [], [])], skipped=['localpkg'])))
    page = login('boss').get('/admin/system').text
    assert 'PYSEC-2027-1' in page and 'Not reachable from the LMS' not in page and 'localpkg' in page and 'Not checked' in page
    f.write_text(json.dumps(dep_result([('pillow', '13.0.0', 'GHSA-rr9w-vmjp-9cg9', ['CVE-2026-137940'], [])])))
    page = login('boss').get('/admin/system').text
    assert 'Not reachable from the LMS' in page


def test_host_script_pins_pip_audit_and_audits_the_running_image():
    sh = open(os.path.join(HERE, '..', 'deploy', 'depcheck.sh')).read()
    assert '--require-hashes -r /tmp/pip-audit.lock' in sh and '--pull=never' in sh and "docker inspect -f '{{.Image}}'" in sh
    assert 'chmod 640' in sh and '2> "$TMPD/audit.err"' in sh and '2>/dev/null' not in sh
    lock = open(os.path.join(HERE, '..', 'deploy', 'pip-audit.lock')).read()
    pins = re.findall(r'^([a-z0-9._-]+)==\S+ \\$', lock, re.M)
    assert 'pip-audit' in pins and len(pins) == lock.count('==')
    for block in re.split(r'\n(?=[a-z0-9._-]+==)', lock.split('\n', 2)[2]):
        assert '--hash=sha256:' in block, block[:60]
