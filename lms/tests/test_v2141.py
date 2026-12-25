"""LMS 2.14.1: the Bangla student pages use Bangla interface words throughout, and team names are never doubled ("Team Team 02")."""
import re

import pytest

from app import config, i18n
from conftest import make_user

# Latin that stays Latin on purpose in Bangla: product and standard names, file and unit abbreviations, keyboard keys, and the
# English labels of other apps' own menus (Google, Apple, Outlook calendars; WCAG success-criterion names)
ALLOWED = set('''LMS AI WCAG AA A PDF MB px ID QR TA Mac GitHub 2FAS Google Apple Calendar Outlook iPhone Wi-Fi NVDA Windows TalkBack Android axe-core
BANBEIS DPE APSS UGC English Ctrl Cmd K I EN gmail orangebd mbstu https github com lang en bn Gate Microsoft Authenticator 2FAS Aegis
Other calendars From from URL Add calendar Settings Accounts Account Subscribed Subscribe web Choose files Save changed marks
Focus Not Obscured Dragging Movements Target Size Minimum Consistent Help Redundant Entry Accessible Authentication Web Content
Accessibility Guidelines'''.split())
CHOSEN = {'Quiz': 'কুইজ', 'Assignment': 'অ্যাসাইনমেন্ট', 'Team': 'দল', 'Teacher': 'শিক্ষক', 'Student': 'শিক্ষার্থী', 'Feedback': 'মতামত',
          'Submit': 'জমা দিন', 'Overdue': 'সময় পেরিয়েছে', 'Draft': 'খসড়া', 'Reflection': 'রিফ্লেকশন', 'Meeting': 'মিটিং',
          'Material': 'পাঠ উপকরণ', 'Team task': 'দলের কাজ', 'Peer feedback': 'সহপাঠীর মতামত', 'Open tasks': 'কাজ খুলুন',
          'Switch persona': 'পারসোনা বদলান', 'Return to Demo Centre': 'ডেমো সেন্টারে ফিরুন', 'Recent feedback': 'সাম্প্রতিক মতামত',
          'My grades and progress': 'আমার গ্রেড ও অগ্রগতি'}


@pytest.fixture(autouse=True)
def mfa_off(monkeypatch):
    monkeypatch.setattr(config, 'MFA_REQUIRED', False)


def latin_words(text):
    text = re.sub(r'\{[a-z_]+\}', '', text)                       # placeholders: {when}, {team}
    text = re.sub(r'https?://\S+', '', text)
    words = [w for w in re.findall(r"[A-Za-z0-9][A-Za-z0-9'-]*", text) if re.search('[A-Za-z]', w)]
    return [w for w in (x.rstrip('-') for x in words) if len(w) > 1 and w not in ALLOWED]


def test_no_english_interface_words_in_bangla_student_pages():
    cat = i18n.catalogue()
    mixed = {m: cat[m] for m in i18n.extract() if m in cat and latin_words(cat[m])}
    assert mixed == {}, list(mixed.items())[:8]


def test_one_bangla_word_for_each_common_term():
    cat = i18n.catalogue()
    assert {k: cat[k] for k in CHOSEN} == CHOSEN


def test_help_page_is_in_the_bangla_build_check():
    assert 'me/help.html' in i18n.STUDENT_TEMPLATES


@pytest.mark.parametrize('name, label', [('Team 02', 'Team 02'), ('team falcons', 'team falcons'), ('Falcons', 'team Falcons'), ('দল ৩', 'দল ৩')])
def test_team_label_never_doubles(name, label):
    assert i18n.team_label(name) == label


def test_home_shows_the_team_once_in_both_languages(content, login):
    make_user(content, 'stu', team='Team 02')
    s = login('stu')
    html = s.get('/student').text
    assert 'Team 02' in html and '· team Team 02' not in html
    s.post('/account/ui-language', {'lang': 'bn', 'next': '/student'})
    html = s.get('/student').text
    assert '· Team 02' in html and 'দল Team 02' not in html
    assert 'Persona বদলান' not in html and 'সাম্প্রতিক Feedback' not in html


def test_help_page_in_bangla(content, login):
    make_user(content, 'stu')
    s = login('stu')
    s.post('/account/ui-language', {'lang': 'bn', 'next': '/help'})
    html = s.get('/help').text
    assert 'কোথায় কী পাবেন' in html and 'Finding things' not in html and 'পরিচিতি ভ্রমণ' in html


# 2.14.2: the guided tours (every role's steps, the buttons, the step counter and the welcome) in Bangla
def test_tour_texts_are_in_the_bangla_build_check_and_fully_bangla():
    from app import tours
    cat = i18n.catalogue()
    texts = tours.texts()
    assert set(texts) <= set(i18n.extract())
    missing = [t for t in texts if t not in cat]
    assert missing == [], missing[:5]
    mixed = {t: cat[t] for t in texts if latin_words(cat[t])}
    assert mixed == {}, list(mixed.items())[:5]
    for key in ('step', 'paused', 'welcome'):                          # the placeholders tour.js fills in survive translation
        for ph in re.findall(r'\{\w+\}', tours.UI[key]):
            assert ph in cat[tours.UI[key]], key


def test_tour_script_has_no_english_of_its_own():
    import os
    src = open(os.path.join(os.path.dirname(__file__), '..', 'app', 'static', 'tour.js'), encoding='utf-8').read()
    for word in ('Previous', 'Next', 'Finish', 'Skip tour', 'Resume later', 'Explore on my own', 'Start guided tour', "'Step '", 'Welcome to'):
        assert f"'{word}'" not in src and word not in src.split('*/', 1)[1].replace("'step'", ''), word


def test_student_tour_payload_in_bangla(content, login):
    make_user(content, 'stu')
    s = login('stu')
    s.post('/account/ui-language', {'lang': 'bn', 'next': '/student'})
    html = s.get('/student?tour=start').text
    data = html.split('id="tour-data">', 1)[1].split('</script>', 1)[0]
    import json
    t = json.loads(data)
    assert t['ui']['explore'] == 'নিজে ঘুরে দেখব' and t['ui']['step'] == 'ধাপ {n} / {total}'
    assert t['steps'][0]['title'] == 'আপনার হোম' and all(not latin_words(x['title'] + ' ' + x['text']) for x in t['steps'])
