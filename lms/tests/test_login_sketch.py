"""Sign-in backdrop (2.2.1): the pencil sketch of Bangladesh behind /login, /signup, /forgot and /reset.
It is decorative, loads from one external script (the CSP allows no inline code), has no paddy ear, no orange, no
third-party fonts and no network calls, and it is not on any other page."""
import os
import re

import pytest

from conftest import make_user

STATIC = os.path.join(os.path.dirname(__file__), '..', 'app', 'static')
JS = open(os.path.join(STATIC, 'login-sketch.js'), encoding='utf-8').read()


@pytest.mark.parametrize('path', ['/login', '/signup', '/forgot', '/reset'])
def test_sketch_on_sign_in_pages(client, db, path):
    if path == '/reset':
        from app.security import new_token
        path += '?token=' + new_token(db, make_user(db, 'sk_reset'), 'reset', 30)
        db.commit()
    r = client.get(path)
    assert r.status_code == 200
    html = r.text
    assert 'class="has-sketch"' in html
    assert re.search(r'<script src="/static/login-sketch\.js\?v=[0-9a-f]{12}" defer></script>', html)      # 2.11.1: versioned
    assert re.search(r'<canvas id="sketch"[^>]*aria-hidden="true"', html)
    assert not re.search(r'<script(?![^>]*\bsrc=)[^>]*>', html), 'inline script'
    assert '<form method="post"' in html   # the form is still there


def test_sketch_not_on_other_pages(db, login):
    make_user(db, 'sk_teacher', role='teacher')
    html = login('sk_teacher').get('/teacher').text
    assert 'login-sketch.js' not in html and 'has-sketch' not in html


def test_sketch_script_content():
    low = JS.lower()
    for banned in ('paddy', 'ধান', 'fonts.googleapis', 'caveat', 'fetch(', 'xmlhttprequest', 'localstorage', 'sendbeacon'):
        assert banned not in low, banned
    # no orange or rust ink: every rgb triple must be a grey/ash/navy/slate tone (red channel never dominates)
    for r, g, b in re.findall(r"'(\d+),\s*(\d+),\s*(\d+)'", JS):
        r, g, b = int(r), int(g), int(b)
        assert not (r > g + 25 and r > b + 25), (r, g, b)
    assert "prefers-reduced-motion: reduce" in JS and 'visibilitychange' in JS


CSS = open(os.path.join(STATIC, 'style.css'), encoding='utf-8').read()


@pytest.mark.parametrize('path', ['/login', '/signup', '/forgot'])
def test_signin_panel_footer_and_flush_banner(client, path):
    """2.2.2: floating-label fields (same fields), the author credit footer, no empty navigation band, banner flush at the top."""
    html = client.get(path).text
    assert 'Developed by <a href="https://www.linkedin.com/in/jahidul-arafat-791a7490/" target="_blank" rel="noopener">Jahidul Arafat</a>' in html
    assert 'Rockefeller' not in html and 'OpenAI' not in html
    assert '<nav aria-label="Main">' not in html                       # signed out: no empty band under the banner
    for m in re.finditer(r'<div class="fl"><input ([^>]*)><label for="(\w+)">', html):
        assert 'placeholder=" "' in m.group(1) and f'id="{m.group(2)}"' in m.group(1)


def test_signin_css_lower_left_frosted_and_quiet_motion():
    assert '@media (min-width:600px)' in CSS and 'margin:auto 0 16px clamp(16px,4vw,56px)' in CSS          # lower left on wide screens
    assert 'backdrop-filter:blur(14px)' in CSS and '@keyframes signin-in' in CSS
    rm = CSS[CSS.index('@media (prefers-reduced-motion:reduce){body.has-sketch main.narrow'):]
    assert 'animation:none' in rm.split('}}')[0] + '}'
    assert 'body.has-sketch .skip{position:relative' not in CSS        # the skip link no longer pushes the banner down
    start = CSS.index('/* sign-in pages 2.2.1 + 2.2.2')
    nxt = [i for i in (CSS.find('\n/* 2.', start + 10),) if i > 0]
    sign = CSS[start:nxt[0] if nxt else None]                          # only the sign-in section (later sections have callout yellow)
    for r, g, b in re.findall(r'rgba?\((\d+),\s*(\d+),\s*(\d+)', sign):
        r, g, b = int(r), int(g), int(b)
        assert not (r > g + 25 and r > b + 25), (r, g, b)              # no orange or rust


def test_country_view_divisions_random_colours_and_no_capital_label():
    """2.3.1-2.3.2: the map is the whole country (no "Dhaka" label or hub); each division carries its schools, colleges and
    universities (BANBEIS 2025; UGC 2022) and the eight add up to the national totals; random colours avoid the orange band."""
    assert "fillText('Dhaka'" not in JS and 'dhaka' not in JS.split('const BD = ')[1].split(';')[0].lower()
    divs = re.search(r'const DIVS = (\[.*?\]\]);', JS, re.S).group(1)
    rows = re.findall(r"\['(\w+)', (\d+), (\d+), (\d+), (\d+), (\d+) \+ (\d+), (\d+)\]", divs)
    assert [r[0] for r in rows] == ['Chattogram', 'Dhaka', 'Mymensingh', 'Rajshahi', 'Rangpur', 'Sylhet', 'Khulna', 'Barishal']
    col = lambda i: sum(int(r[i]) for r in rows)                  # noqa: E731
    assert (col(1), col(2), col(3), col(4), col(5), col(6), col(7)) == (118607, 19211, 4936, 9296, 7439039, 4587188, 110)
    assert 'Population' not in JS and 'while (h > 12 && h < 52)' in JS


@pytest.mark.parametrize('path', ['/login', '/signup'])
def test_country_card_markup(client, path):
    html = client.get(path).text
    assert 'id="bdcard"' in html and 'Across the country' not in html and 'aria-live="polite"' in html   # 2.13.2 (F21): no eyebrow
    assert 'Bangladesh Education Statistics 2025' in html and 'UGC Annual Report 2022' in html and 'Signing in from Dhaka' not in html
