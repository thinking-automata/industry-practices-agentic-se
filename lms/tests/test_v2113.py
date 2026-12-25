"""2.11.3: one compact top bar + one row of tabs for every role, a phone bottom bar (QW-7), and callouts."""
import re

from conftest import make_user


def _bar(html):
    return html.split('<header class="topbar"', 1)[1].split('</header>', 1)[0]


def test_one_bar_brand_once_no_orange_for_every_role(db, login, client):
    make_user(db, 'hs', role='student')
    make_user(db, 'ht', role='faculty')
    make_user(db, 'ha', role='admin', roles=['admin', 'faculty', 'student'])
    for name in ('hs', 'ht', 'ha'):
        c = login(name)
        for url in ('/student', '/teacher', '/admin') if name == 'ha' else (('/student',) if name == 'hs' else ('/teacher',)):
            page = c.get(url).text
            bar = _bar(page)
            assert page.count('class="tb-brand"') == 1 and 'brandbar' not in page and 'coursebar' not in page, (name, url)
            assert 'id="searchbtn"' in bar and 'data-guide-open' in bar and 'class="tb-avatar"' in bar and 'data-tour="bell"' in bar
            assert not re.search(r'orange|#[Ee]8[0-9A-Fa-f]{4}|#F5A', bar.replace('Orangebd', '').replace('orangebd', ''))
            nav = page.split('<nav class="maintabs"', 1)[1].split('</nav>', 1)[0]
            direct = re.findall(r'^\s*<a href|</a><a href', nav.split('<details', 1)[0])
            assert len(re.findall(r'<a href', nav.split('<details', 1)[0])) <= 7, (name, url)    # the row never wraps
            assert 'class="bottombar"' in page and len(re.findall(r'<a href', page.split('class="bottombar"', 1)[1].split('<details', 1)[0])) == 4
    s = login('hs').get('/student').text
    tabs = re.findall(r'>([^<]+)</a>', s.split('<nav class="maintabs"', 1)[1].split('<details', 1)[0])
    assert tabs[:2] == ['Home', 'To do'] and len(tabs) <= 6   # 2.13.0 (F2): To do is a main tab
    assert True and 'Create' not in _bar(s)
    t = login('ht').get('/teacher').text
    assert 'Create' in _bar(t) and 'CSE-AgenticSE' in _bar(t) and 'All courses' in _bar(t)          # course switcher + Create


def test_signed_out_minimal_bar(client):
    page = client.get('/login').text
    bar = _bar(page)
    assert 'tb-brand' in bar and 'id="tb-lang"' in bar and 'searchbtn' not in bar and 'tb-avatar' not in bar
    assert 'maintabs' not in page and 'bottombar' not in page


def test_callout_macro_and_markdown(db, login):
    from app.callouts import transform
    import markdown
    html = transform(markdown.markdown('> [!NOTE]\n>\n> - first\n> - second\n\n> [!TIP]\n> Use `kubectl`.'))
    assert html.count('class="callout co-note"') == 1 and html.count('class="callout co-tip"') == 1
    assert 'aria-hidden="true"' in html and '<span class="sr-only">Note: </span>' in html and '<li>first</li>' in html
    make_user(db, 'cs', role='student')
    page = login('cs').get('/student').text
    assert page.count('class="callout') <= 2                                          # at most 1–2 per screen
