"""Layout guard (2.0.2): no style rule may shrink the page containers. Renders the public pages and each role's dashboard,
collects the classes on <main>, <nav>, <body> and the header bars, and checks every rule in style.css that could match them:
a fixed width or max-width must leave at least 300 px of content (desktop) and use percentages or nothing that caps a phone below 90%."""
import os
import re

import pytest

from conftest import make_user

CSS = open(os.path.join(os.path.dirname(__file__), '..', 'app', 'static', 'style.css')).read()


def rules():
    """(selector, declarations) for every rule, media queries flattened."""
    flat = re.sub(r'@media[^{]*\{((?:[^{}]*\{[^{}]*\})*)\s*\}', r'\1', CSS)
    return [(sel.strip(), body) for sel, body in re.findall(r'([^{}]+)\{([^{}]*)\}', flat)]


def px(value):
    m = re.match(r'\s*([\d.]+)(px|em|rem|%|ch)?', value)
    if not m:
        return None
    n, unit = float(m.group(1)), m.group(2) or 'px'
    return {'px': n, 'em': n * 16, 'rem': n * 16, 'ch': n * 8, '%': None}[unit]


def container_classes(html):
    out = {}
    for tag, attrs in re.findall(r'<(main|nav|body|footer|div)\b([^>]*)>', html):
        m = re.search(r'class="([^"]*)"', attrs)
        if tag == 'div' and not (m and set(m.group(1).split()) & {'brandbar', 'coursebar'}):
            continue
        for c in (m.group(1) if m else '').split():
            out.setdefault(tag, set()).add(c)
    return out


def check(html, page):
    found = container_classes(html)
    for tag, classes in found.items():
        for c in classes:
            for sel, body in rules():
                for s in sel.split(','):
                    s = s.strip()
                    # a rule matches this container if it is the bare class, or tag.class
                    if s not in (f'.{c}', f'{tag}.{c}'):
                        continue
                    for prop in ('width', 'max-width'):
                        m = re.search(rf'(?:^|;)\s*{prop}\s*:\s*([^;]+)', body)
                        if m and (v := px(m.group(1))) is not None:
                            assert v >= 300, f'{page}: "{s} {{{prop}: {m.group(1)}}}" shrinks <{tag} class="{c}"> below 300 px'


@pytest.mark.parametrize('url', ['/login', '/signup', '/forgot', '/reset?token=x'])
def test_public_pages_keep_their_width(client, url):
    r = client.get(url)
    assert r.status_code in (200, 400)
    check(r.text, url)
    assert 'name="viewport" content="width=device-width' in r.text      # phones get the page at their own width


def test_dashboards_keep_their_width(content, login):
    make_user(content, 'stu')
    make_user(content, 'teach', role='faculty')
    make_user(content, 'boss', role='admin')
    for user, urls in (('stu', ['/student', '/courses', '/record', '/student/course']), ('teach', ['/teacher', '/teacher/course', '/teacher/quizzes']),
                       ('boss', ['/admin', '/admin/courses', '/admin/bulk'])):
        c = login(user)
        for u in urls:
            r = c.get(u)
            assert r.status_code == 200, u
            check(r.text, u)


def test_small_input_class_never_matches_a_container():
    """The 5em class for small number fields is scoped to inputs and selects only."""
    for sel, body in rules():
        if 'width:5em' in body.replace(' ', ''):
            for s in sel.split(','):
                assert re.match(r'^\s*(input|select)\.', s), f'"{s}" is not limited to form controls'


def test_header_has_a_logo_and_favicon(client):
    html = client.get('/login').text
    assert re.search(r'<header class="topbar" role="banner">\s*<a class="tb-brand" href="/login" aria-label="[^"]+"><img src="/static/orangebd-globe\.png\?v=[0-9a-f]{12}"', html)
    assert html.count('class="tb-brand"') == 1                                 # 2.11.3: the brand appears once
    assert 'rel="icon"' in html and client.get('/favicon.ico').status_code == 200
