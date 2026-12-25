"""2.12.9 (Q-8): WCAG 2.2 AA fixes found by the axe-core scan, and the accessibility statement."""
from conftest import make_user


def test_statement_is_public_and_lists_exceptions_and_contact(client):
    r = client.get('/accessibility')
    assert r.status_code == 200
    for text in ('WCAG) 2.2, level AA', 'axe-core 4.14.1', 'Known exceptions', '2.4.11 Focus Not Obscured', '2.5.8 Target Size',
                 '3.3.8 Accessible Authentication', 'Tell us about a barrier', 'NVDA'):
        assert text in r.text, text
    assert 'href="/accessibility"' in client.get('/login').text


def test_frame_names_and_announced_errors(content, login):
    make_user(content, 'stu')
    make_user(content, 'teach', role='faculty')
    s = login('stu')
    page = s.get('/student').text
    assert 'class="tb-brand" href="/courses" aria-label="Orangebd LMS: Home"' in page                 # logo link named on phones
    assert 'aria-label="অ/EN: বাংলায় দেখুন"' in page and '<span aria-hidden="true">অ/EN</span>' in page   # 2.13.0: name contains visible text                                    # name contains visible text
    r = s.post('/messages/new', {'body': ''}, follow_redirects=True)
    assert 'role="alert"' in r.text                                                                  # 3.3.1 errors announced
    assert '<label for="imp_file">' in login('teach').get('/teacher/students').text                  # 1.3.1 / 4.1.2 labelled


def test_focus_and_target_size_rules_are_in_the_stylesheet():
    import os
    css = open(os.path.join(os.path.dirname(__file__), '..', 'app', 'static', 'style.css'), encoding='utf-8').read()
    assert 'scroll-padding-top' in css and 'scroll-padding-bottom' in css                             # 2.4.11
    assert 'button,.btn,.linkbtn,summary,select,input[type=submit]{min-height:24px}' in css           # 2.5.8
