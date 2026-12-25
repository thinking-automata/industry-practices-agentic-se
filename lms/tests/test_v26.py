"""LMS 2.6: Admin > Architecture and Admin > Live system grid. Admin-only; no secrets; only this LMS's containers; reduced
motion; the host collector never names other services and no container gets the Docker socket."""
import json
import os
import re

import pytest

from conftest import make_user
from app import config, telemetry

DEPLOY = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'deploy')
URLS = ['/admin/architecture', '/admin/system/grid', '/admin/system/grid.json', '/admin/system/grid/worker.json']


def test_admin_only(db, login):
    make_user(db, 'stud')
    make_user(db, 'teach', role='faculty')
    for who in ('stud', 'teach'):
        c = login(who)
        for u in URLS:
            assert c.get(u).status_code == 403, (who, u)
    make_user(db, 'boss', role='admin')
    a = login('boss')
    for u in URLS:
        assert a.get(u).status_code == 200, u
    assert a.get('/admin/system/grid/onechat.json').status_code == 404


def _no_secrets(text):
    assert config.SECRET_KEY not in text
    for bad in ('POSTGRES_PASSWORD=', 'SMTP_PASSWORD', 'AI_KEY_KEK=', 'sk-or-', 'docker.sock'):
        assert bad not in text, bad
    assert not re.search(r'[\w.+-]+@[\w-]+\.[\w.]+', text.replace('@example.edu', '')), 'an e-mail address leaked'


def test_architecture_page_from_the_code(db, login):
    make_user(db, 'boss', role='admin')
    a = login('boss')
    first = a.get('/admin/architecture').text
    from app import __version__
    assert f'Generated from version <b>{__version__}</b>' in first and 'High-level design' in first and 'svg class="hld"' in first
    assert 'id="01-auth-roles"' not in first and 'svg class="dg"' in first          # 2.6.3: one part at a time, chosen in the drop-down
    ids = re.findall(r'<option value="([0-9]{2}-[a-z-]+)"', first)
    assert len(ids) == 13 and 'value="facts"' in first and '/static/arch.js' in first
    page = ''.join(a.get(f'/admin/architecture?s={i}').text for i in ids) + a.get('/admin/architecture?s=facts').text
    for t in ('LLD: authentication', 'LLD: quizzes', 'LLD: teams', 'LLD: the LMS assistant', 'LLD: the demonstration', 'LLD: release',
              'LLD: the AI orchestrator', 'Why the AI never costs money', 'Circuit breaker', 'value="11-ai-orchestrator"'):
        assert t in page, t
    assert 'ai_model_health' in page and 'assist' in page                     # tables and route modules read from the code
    one = a.get('/admin/architecture?s=07-assistant&view=sequence').text.split('<section', 1)[1]
    assert one.count('<svg class="dg"') == 1 and 'Sequence diagram' in one and 'Data diagram' not in one
    assert a.get('/admin/architecture?s=nope&view=bad').status_code == 200   # unknown choices fall back to the first part
    assert '<style>' not in page.split('svg class="hld"')[1].split('</svg>')[0]  # CSP: styles come from style.css
    _no_secrets(page)


def test_grid_only_this_lms_and_no_secrets(db, login, tmp_path, monkeypatch):
    status = {'at': '2026-12-18T10:00:00+00:00', 'nginx': 'active',
              'host': {'load1': 1.2, 'cpus': 6, 'mem_pct': 81.0, 'disk_pct': 94.0},
              'containers': [{'name': 'agentic-se-app-1', 'state': 'running (healthy)', 'cpu_pct': 3.5, 'mem_pct': 40.0, 'mem': '150MiB / 384MiB',
                              'started': '2026-12-18T09:00:00.000000'},
                             {'name': 'onechat-api-1', 'state': 'running', 'cpu_pct': 50.0, 'mem_pct': 90.0, 'mem': 'x'},
                             {'name': 'agentic-se-llm-1', 'state': 'exited', 'cpu_pct': 0, 'mem_pct': 0, 'mem': ''}]}
    f = tmp_path / 'status.json'
    f.write_text(json.dumps(status))
    monkeypatch.setattr(config, 'HOST_STATUS_FILE', str(f))
    make_user(db, 'boss', role='admin')
    a = login('boss')
    r = a.get('/admin/system/grid.json')
    body = r.text
    assert 'onechat' not in body.lower() and r.headers['cache-control'] == 'no-store'
    d = r.json()
    nodes = {n['id']: n for n in d['nodes']}
    assert set(nodes) == {'nginx', 'app', 'worker', 'db', 'redis', 'llm', 'embed', 'mail', 'ai', 'backup', 'host'}
    assert nodes['app']['cpu'] == 3.5 and nodes['app']['status'] in ('healthy', 'degraded')
    assert nodes['llm']['status'] == 'down' and nodes['nginx']['status'] == 'healthy'
    assert nodes['host']['status'] == 'healthy' and 'load 1.2/6 · RAM 81% · disk 94%' in nodes['host']['activity']
    assert all(0 <= e['flow'] <= 1 for e in d['edges'])
    page = a.get('/admin/system/grid').text
    assert 'id="gridtable"' in page and 'grid.js' in page and 'onechat' not in page.lower()
    _no_secrets(body + page)
    for nid in ('worker', 'mail', 'ai', 'backup', 'app', 'db'):
        _no_secrets(a.get(f'/admin/system/grid/{nid}.json').text)


def test_request_counter_never_breaks_a_page(monkeypatch):
    monkeypatch.setattr(config, 'REDIS_URL', 'redis://127.0.0.1:1/0')
    telemetry._r = None
    telemetry.count_request(200)
    telemetry.count_request(500)                                                 # no Redis: silently nothing


def test_reduced_motion_and_collector_rules():
    css = open(os.path.join(os.path.dirname(os.path.dirname(__file__)), 'app', 'static', 'style.css')).read()
    assert '@media (prefers-reduced-motion:no-preference){svg.grid .pulse:not(.idle){animation:gridflow 1.6s linear infinite}}' in css   # 2.14.0: motion only when allowed
    js = open(os.path.join(os.path.dirname(os.path.dirname(__file__)), 'app', 'static', 'grid.js')).read()
    assert 'prefers-reduced-motion' in js
    sh = open(os.path.join(DEPLOY, 'status.sh')).read()
    assert 'docker compose ps -q' in sh and 'docker.sock' not in sh
    import sys
    sys.path.insert(0, DEPLOY)
    import status_collect as sc
    stats = [json.dumps({'Name': 'agentic-se-app-1', 'CPUPerc': '2.50%', 'MemUsage': '120MiB / 384MiB'}),
             json.dumps({'Name': 'onechat-api-1', 'CPUPerc': '80%', 'MemUsage': '1GiB / 2GiB'})]
    inspect = [json.dumps({'Name': '/agentic-se-app-1', 'State': {'Status': 'running', 'Health': {'Status': 'healthy'}, 'StartedAt': '2026-12-18T09:00:00.123456789Z'}}),
               json.dumps({'Name': '/onechat-api-1', 'State': {'Status': 'running'}})]
    out = sc.containers(stats, inspect)
    assert [c['name'] for c in out] == ['agentic-se-app-1'] and out[0]['cpu_pct'] == 2.5 and out[0]['mem_pct'] == 31.2
    near = [json.dumps({'Name': '/' + n, 'State': {'Status': 'running'}}) for n in ('agentic-se-portal', 'agentic-se-lms-local-app-1', 'agentic-se-db-1')]
    assert [c['name'] for c in sc.containers([], near)] == ['agentic-se-db-1']             # exact service names only
    assert sc.size('512kB') == 512000
    assert out[0]['started'].endswith('Z')
    compose = open(os.path.join(DEPLOY, 'docker-compose.yml')).read()
    assert 'docker.sock' not in compose


def test_grid_polling_is_not_counted_and_errors_are(monkeypatch):
    seen = []

    class R:
        def pipeline(self, transaction=False):
            return self
        def incr(self, k):
            seen.append(k)
        def expire(self, *a):
            pass
        def execute(self):
            pass
    monkeypatch.setattr(telemetry, '_redis', lambda: R())
    telemetry.count_request(200, '/admin/system/grid.json')
    telemetry.count_request(200, '/static/grid.js')
    assert seen == []
    telemetry.count_request(500, '/student')
    assert len(seen) == 2 and seen[1].startswith('lms:err:')


def test_architecture_code_blocks_keep_their_lines(db, login):
    """Every fenced block (lifecycle tree, scoring formula, breaker diagram) renders as <pre> with its line breaks."""
    import os as _os
    import re as _re
    make_user(db, 'boss', role='admin')
    a = login('boss')
    first = a.get('/admin/architecture').text
    page = ''.join(a.get(f'/admin/architecture?s={i}&view=notes').text for i in _re.findall(r'<option value="([0-9]{2}-[a-z-]+)"', first))
    arch = _os.path.join(_os.path.dirname(_os.path.dirname(__file__)), 'app', 'architecture')
    fences = sum(open(_os.path.join(arch, f)).read().count('```') // 2 for f in _os.listdir(arch) if f.endswith('.md'))
    pres = _re.findall(r'<pre><code[^>]*>(.*?)</code></pre>', page, _re.S)
    assert fences >= 3 and len(pres) == fences
    tree = next(p for p in pres if 'gateway.ready' in p)
    assert tree.count('\n') >= 14 and '├─ gateway.course_policy' in tree
    assert '```' not in page
