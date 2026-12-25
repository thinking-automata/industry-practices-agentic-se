"""LMS 2.14.0: one token system (Medium) and a dark theme, picked by Jahidul as "Small + Medium + dark"."""
import os
import re

import pytest

from conftest import Client, make_user
from app import config

ROOT = os.path.join(os.path.dirname(__file__), '..', 'app')
CSS = open(os.path.join(ROOT, 'static', 'style.css'), encoding='utf-8').read()


@pytest.fixture(autouse=True)
def mfa_off(monkeypatch):
    monkeypatch.setattr(config, 'MFA_REQUIRED', False)


def block(start):
    i = CSS.index(start)
    j = CSS.index('{', i + len(start) - 1) if not start.endswith('{') else i + len(start) - 1
    depth, k = 0, j
    while True:
        if CSS[k] == '{':
            depth += 1
        elif CSS[k] == '}':
            depth -= 1
            if depth == 0:
                return CSS[i:k + 1]
        k += 1


LIGHT = block(':root{')
DARK = block(':root[data-theme=dark]{')
SYSTEM = block('@media (prefers-color-scheme:dark){')


def tokens(text):
    return dict(re.findall(r'(--[a-z0-9-]+):([^;}]+)', text))


def resolve(toks, name):
    v = toks[name].strip()
    while v.startswith('var('):
        v = toks[v[4:-1]].strip()
    return v


def lum(hexv):
    h = hexv.lstrip('#')[:6]
    c = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def ratio(a, b):
    la, lb = sorted((lum(a), lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def test_one_neutral_ramp_and_semantic_tokens():
    t = tokens(LIGHT)
    for i in range(1, 13):
        assert f'--n{i}' in t
    for name in ('--bg', '--paper', '--fg', '--muted', '--text-3', '--line', '--accent', '--attn', '--ok', '--warn', '--bad', '--note-bg',
                 '--fs-xs', '--fs-md', '--fs-2xl', '--sp1', '--sp5', '--radius-sm', '--radius', '--radius-lg', '--shadow-pop'):
        assert name in t, name
    assert t['--fs-md'] == '1rem' and t['--radius-lg'] == '8px' and t['--radius-sm'] == '4px'


def test_dark_theme_remaps_the_same_tokens_for_the_choice_and_the_system_setting():
    d, s = tokens(DARK), tokens(SYSTEM)
    assert d == s                                      # [data-theme=dark] and prefers-color-scheme:dark are the same theme
    assert set(d) <= set(tokens(LIGHT))                # no new names in dark: only remapped values
    assert ':root:not([data-theme=light])' in SYSTEM   # an explicit Light choice wins over a dark system setting
    assert 'color-scheme:dark' in DARK and 'color-scheme:light' in LIGHT


def test_no_raw_colour_outside_the_token_blocks():
    rest = CSS.replace(LIGHT, '').replace(DARK, '').replace(SYSTEM, '')
    rest = re.sub(r'/\*.*?\*/', '', rest, flags=re.S)
    rest = re.sub(r'url\("data:[^"]*"\)', '', rest)
    assert re.findall(r'#[0-9a-fA-F]{3,8}\b(?![\w-])', rest) == []
    assert re.findall(r'rgba?\(', rest) == []
    for js in ('charts.js', 'login-sketch.js', 'topbar.js'):
        src = open(os.path.join(ROOT, 'static', js), encoding='utf-8').read()
        assert re.findall(r"'#[0-9a-fA-F]{3,6}'", src) == [], js


@pytest.mark.parametrize('theme', ['light', 'dark'])
def test_text_and_controls_pass_wcag_aa_in_both_themes(theme):
    t = dict(tokens(LIGHT), **(tokens(DARK) if theme == 'dark' else {}))
    c = lambda n: resolve(t, n)
    text_pairs = [('--fg', '--paper'), ('--fg', '--bg'), ('--fg', '--card'), ('--muted', '--paper'), ('--muted', '--card'), ('--muted', '--bg'),
                  ('--muted', '--hover-bg'), ('--text-3', '--paper'), ('--text-3', '--card'), ('--accent', '--paper'), ('--accent', '--card'),
                  ('--accent', '--accent-bg'), ('--on-accent', '--accent'), ('--on-accent', '--accent-ink'), ('--on-accent', '--attn'),
                  ('--on-accent', '--bad'), ('--on-accent', '--warn'), ('--attn', '--paper'), ('--attn', '--attn-bg'), ('--ok', '--paper'),
                  ('--ok', '--ok-bg'), ('--warn', '--paper'), ('--warn', '--warn-bg'), ('--bad', '--paper'), ('--bad', '--bad-bg'),
                  ('--tab-fg', '--paper'), ('--fg', '--note-bg'), ('--accent-ink', '--paper'), ('--paper', '--fg')]
    low = [(a, b, round(ratio(c(a), c(b)), 2)) for a, b in text_pairs if ratio(c(a), c(b)) < 4.5]
    assert low == []
    # non-text: focus ring, status dots and chart series need 3:1 against the paper
    ui = [('--accent', '--paper'), ('--ok-dot', '--paper'), ('--bad-dot', '--paper'), ('--warn-dot', '--warn-bg'), ('--series-2', '--paper')]
    assert [(a, b) for a, b in ui if ratio(c(a), c(b)) < 3] == []


def test_type_scale_and_no_text_under_12px():
    small = []
    for sel, decls in re.findall(r'([^{}]*)\{([^{}]*)\}', CSS):
        for v in re.findall(r'font-size:(\d+(?:\.\d+)?)px', decls):
            if float(v) < 12 and not any(k in sel for k in ('.tb-dot', '.seatkey')):   # tiny badges only
                small.append((sel.strip()[-40:], v))
    assert small == []
    assert 'font:var(--fs-md)/1.6 var(--sans)' in CSS                  # body 16 px
    assert 'h1{font-size:var(--fs-2xl)' in CSS and 'h2{font-size:var(--fs-xl)' in CSS and 'h3{font-size:var(--fs-lg)}' in CSS


def test_bangla_size_line_height_and_no_letter_spacing():
    assert 'html:lang(bn){font-size:105%}' in CSS
    assert 'html:lang(bn) body{line-height:1.7}' in CSS
    assert ':lang(bn) :not(.pw):not(.bigcode):not(code):not(kbd){letter-spacing:0!important;text-transform:none!important}' in CSS


def test_motion_only_when_not_reduced():
    rest = CSS
    while '@media (prefers-reduced-motion:no-preference){' in rest:
        b = rest.index('@media (prefers-reduced-motion:no-preference){')
        depth, k = 0, rest.index('{', b)
        while True:
            depth += {'{': 1, '}': -1}.get(rest[k], 0)
            k += 1
            if depth == 0:
                break
        rest = rest[:b] + rest[k:]
    moving = re.findall(r'(?:animation|transition):(?!none)[^;}]+', rest)
    assert moving == []


def test_theme_script_runs_before_paint_and_the_menu_offers_three_choices(content, login):
    html = Client().get('/login').text
    head = html.split('</head>')[0]
    assert '<meta name="color-scheme" content="light dark">' in head
    m = re.search(r'<script src="/static/theme\.js[^"]*"></script>', head)
    assert m and head.index(m.group(0)) < head.index('style.css')     # applied before the style sheet, not deferred
    js = open(os.path.join(ROOT, 'static', 'theme.js'), encoding='utf-8').read()
    assert "localStorage.getItem('lms-theme')" in js and "setAttribute('data-theme'" in js
    make_user(content, 'stu')
    page = login('stu').get('/account').text
    form = page.split('class="tb-themeform"', 1)[1].split('</div>', 1)[0]
    assert form.count('role="menuitemradio"') == 3
    assert 'data-theme-set="light"' in form and 'data-theme-set="dark"' in form and 'data-theme-set="system"' in form
    top = open(os.path.join(ROOT, 'static', 'topbar.js'), encoding='utf-8').read()
    assert "localStorage.setItem('lms-theme'" in top and "localStorage.removeItem('lms-theme')" in top and "new Event('lms-theme')" in top


def test_theme_labels_in_bangla(content, login):
    make_user(content, 'stu')
    s = login('stu')
    s.post('/ui-language', {'lang': 'bn', 'next': '/account'})
    page = s.get('/account').text
    assert 'lang="bn"' in page
    form = page.split('id="tb-theme-h"', 1)[1].split('</div>', 1)[0]
    assert 'থিম' in form and 'লাইট' in form and 'ডার্ক' in form and 'সিস্টেম' in form


def test_exported_record_stays_light():
    src = open(os.path.join(ROOT, 'templates', 'export', 'record.html'), encoding='utf-8').read()
    assert '<html lang="en" data-theme="light">' in src
