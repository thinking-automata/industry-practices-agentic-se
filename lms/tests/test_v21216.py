"""LMS 2.12.16: the weekly dependency check. Mail goes only to the in-memory outbox; the owner address is a test address."""
import json
import os

import pytest

from conftest import make_user
from app import config, depcheck, mailer

HERE = os.path.dirname(__file__)


def result(vulns):
    """A pip-audit JSON result inside the host wrapper. vulns: [(package, version, id, [fix versions])]."""
    deps = {}
    for name, version, vid, fixes in vulns:
        deps.setdefault((name, version), []).append({'id': vid, 'fix_versions': fixes, 'aliases': ['CVE-' + vid], 'description': ''})
    return {'checked_at': '2026-12-28T03:15+06:00', 'version': '2.12.16-rc.1',
            'result': {'dependencies': [{'name': n, 'version': v, 'vulns': vs} for (n, v), vs in deps.items()]
                       + [{'name': 'fastapi', 'version': '0.168.4', 'vulns': []}], 'fixes': []}}


@pytest.fixture(autouse=True)
def owner(monkeypatch):
    monkeypatch.setattr(config, 'OWNER_ADMIN_EMAIL', 'owner@example.edu')
    mailer.OUTBOX.clear()


def test_first_result_is_a_silent_baseline_then_only_changes_mail(db):
    pillow = ('pillow', '13.0.0', 'GHSA-rr9w-vmjp-9cg9', [])
    assert depcheck.notify(db, result([pillow])) == 'baseline' and mailer.OUTBOX == []
    assert depcheck.notify(db, result([pillow])) == 'no change' and mailer.OUTBOX == []
    # Pillow ships a fix: one email
    assert depcheck.notify(db, result([('pillow', '13.0.0', 'GHSA-rr9w-vmjp-9cg9', ['13.0.1'])])) == 'notified'
    assert len(mailer.OUTBOX) == 1 and mailer.OUTBOX[0]['To'] == 'owner@example.edu'
    body = mailer.OUTBOX[0].get_body(('plain',)).get_content()
    assert 'Fix released: pillow 13.0.0 GHSA-rr9w-vmjp-9cg9: upgrade to 13.0.1' in body
    # the same again: nothing
    assert depcheck.notify(db, result([('pillow', '13.0.0', 'GHSA-rr9w-vmjp-9cg9', ['13.0.1'])])) == 'no change'
    # a new vulnerability in another package: one more email
    assert depcheck.notify(db, result([('pillow', '13.0.0', 'GHSA-rr9w-vmjp-9cg9', ['13.0.1']), ('jinja2', '3.1.6', 'PYSEC-2027-1', [])])) == 'notified'
    assert len(mailer.OUTBOX) == 2 and 'New: jinja2 3.1.6 PYSEC-2027-1 (no fix yet)' in mailer.OUTBOX[1].get_body(('plain',)).get_content()


def test_a_failed_check_sends_nothing_and_keeps_the_baseline(db):
    depcheck.notify(db, result([]))
    assert depcheck.notify(db, {'checked_at': 'x', 'version': 'v', 'error': 'pip-audit gave no usable result'}) == 'no result'
    assert mailer.OUTBOX == []
    assert depcheck.notify(db, result([])) == 'no change'                 # 2.12.17: a good result resets the error count


def test_admin_system_page_shows_the_result(db, login, tmp_path, monkeypatch):
    f = tmp_path / 'depcheck.json'
    data = result([('pillow', '13.0.0', 'GHSA-rr9w-vmjp-9cg9', [])])
    data['result']['dependencies'][0]['vulns'][0]['aliases'] = ['CVE-2026-137940']     # the advisory checked by hand (S9)
    f.write_text(json.dumps(data))
    monkeypatch.setenv('DEPCHECK_FILE', str(f))
    make_user(db, 'boss', role='admin')
    page = login('boss').get('/admin/system').text
    assert 'Dependency check' in page and 'GHSA-rr9w-vmjp-9cg9' in page and 'no fix yet' in page and 'Not reachable' in page
    f.write_text(json.dumps(result([('pillow', '13.0.0', 'GHSA-rr9w-vmjp-9cg9', ['13.0.1'])])))
    page = login('boss').get('/admin/system').text
    assert '<b>13.0.1</b>: upgrade' in page


def test_host_script_and_cron():
    sh = open(os.path.join(HERE, '..', 'deploy', 'depcheck.sh')).read()
    assert '-r /srv/requirements.lock --require-hashes --disable-pip -f json' in sh and 'app.cli depcheck-notify' in sh
    cron = open(os.path.join(HERE, '..', 'deploy', 'cron.d-agentic-se')).read()
    assert '15 3 * * 1 root /opt/agentic-se/depcheck.sh' in cron
