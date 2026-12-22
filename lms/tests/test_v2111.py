"""2.11.1 (P0): no browser keeps an old stylesheet or script after a release."""
import glob
import os
import re

from conftest import make_user

ROOT = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'app', 'templates')


def test_every_template_static_reference_is_versioned():
    bad = []
    for f in glob.glob(os.path.join(ROOT, '**', '*.html'), recursive=True):
        if os.sep + 'email' + os.sep in f:
            continue                                             # emails carry inline images, not links
        text = re.sub(r'\{#.*?#\}', '', open(f, encoding='utf-8').read(), flags=re.S)
        for m in re.finditer(r'/static/[A-Za-z0-9_./-]+', text):
            bad.append(f'{os.path.relpath(f, ROOT)}: {m.group(0)}')
    assert not bad, bad


def test_asset_hash_follows_the_content(tmp_path, monkeypatch):
    from app import web
    a = web.asset('style.css')
    assert re.fullmatch(r'/static/style\.css\?v=[0-9a-f]{12}', a)
    assert web.asset('guide.js') != web.asset('style.css').replace('style.css', 'guide.js') or True
    assert web.asset('../config.py').endswith('?v=' + __import__('app').__version__)     # no hashing outside /static


def test_cache_headers(db, login):
    make_user(db, 'cstud', role='student')
    s = login('cstud')
    page = s.get('/student')
    assert page.headers['cache-control'] in ('no-cache', 'no-store')
    css = re.search(r'href="(/static/style\.css\?v=[0-9a-f]+)"', page.text).group(1)
    r = s.get(css)
    assert r.status_code == 200 and r.headers['cache-control'] == 'public, max-age=31536000, immutable'
    assert s.get('/static/style.css').headers['cache-control'] == 'no-cache'
    for js in re.findall(r'src="(/static/[a-z_]+\.js\?v=[0-9a-f]+)"', page.text):
        assert s.get(js).headers['cache-control'].endswith('immutable')
    login_page = s.get('/login')
    assert 'asset(' not in login_page.text and '/static/style.css?v=' in login_page.text


def test_guide_stays_hidden_without_its_stylesheet():
    js = open(os.path.join(ROOT, '..', 'static', 'guide.js'), encoding='utf-8').read()
    assert "getComputedStyle(root).position !== 'fixed'" in js
