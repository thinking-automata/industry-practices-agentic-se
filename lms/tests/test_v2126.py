"""2.12.6 (Q-5): Bangla UI, phase 1 (student pages). This file is the build check: it fails when a student page has visible
English text outside _(), when a text has no Bangla entry, or when rendering a student page in Bangla falls back to English."""
import html
import os
import re
from datetime import timedelta

import pytest
from sqlalchemy import select

from app import i18n
from app.models import Task, User, now
from conftest import make_user

ROOT = os.path.join(os.path.dirname(__file__), '..', 'app')
JINJA = re.compile(r'\{#.*?#\}|\{%-?\s*block (?:mainclass|bodyclass)\s*-?%\}.*?\{%-?\s*endblock\s*-?%\}|<script\b.*?</script>|<style\b.*?</style>|\{%.*?%\}|\{\{.*?\}\}', re.S)
ATTR = re.compile(r'\b(placeholder|aria-label|title|alt)="([^"]*)"')
OK_WORDS = {'English', 'LMS'}          # shown in Latin letters in both languages on purpose (the language button's own name)


@pytest.mark.parametrize('rel', i18n.STUDENT_TEMPLATES)
def test_every_visible_text_is_wrapped(rel):
    src = open(os.path.join(ROOT, 'templates', rel), encoding='utf-8').read()
    body = JINJA.sub('\x00', src)
    bad = [v for _, v in ATTR.findall(body) if re.search(r'[A-Za-z]{2}', v.replace('\x00', ''))]
    text = re.sub(r'<[^>]*>', '\x00', body)
    for t in text.split('\x00'):
        t = html.unescape(t).strip()
        if re.search(r'[A-Za-z]{2}', t) and t not in OK_WORDS:
            bad.append(t)
    assert bad == [], f'{rel}: text not inside _(): {bad[:8]}'


def test_every_text_has_a_bangla_entry():
    cat = i18n.catalogue()
    missing = [m for m in i18n.extract() if m not in cat]
    assert missing == [], f'missing Bangla for: {missing[:10]}'
    assert all(v.strip() for v in cat.values())


def test_student_pages_render_fully_in_bangla(content, login):
    stu = make_user(content, 'stu')
    make_user(content, 'teach', role='faculty')
    t = Task(course_id=1, title='Gate 1', description='x', max_points=10, due_at=now() + timedelta(days=2))
    content.add(t)
    content.commit()
    s = login('stu')
    assert '<html lang="en">' in s.get('/student').text                                                # English until chosen
    s.post('/account/ui-language', {'lang': 'bn', 'next': '/student/tasks'})
    content.expire_all()
    assert content.get(User, stu.id).ui_lang == 'bn'
    i18n.MISSING.clear()
    pages = ['/student', '/student/week/1', '/student/tasks', f'/student/task/{t.id}', '/student/feedback', '/student/progress',
             '/student/course', '/student/announcements', '/student/team', '/messages', '/messages/new', '/office-hours', '/attendance', '/account']
    for p in pages:
        r = s.get(p)
        assert r.status_code == 200, p
        assert '<html lang="bn">' in r.text, p                                                         # AC3: screen readers
    assert 'আপনার করণীয়' in s.get('/student/week/1').text and 'করণীয়' in s.get('/student').text
    assert i18n.MISSING == set(), sorted(i18n.MISSING)[:10]                                            # AC1


def test_switching_language_keeps_the_current_page(content, login):
    make_user(content, 'stu')
    s = login('stu')
    r = s.post('/account/ui-language', {'lang': 'bn', 'next': '/student/progress?view=grades'})
    assert r.status_code == 303 and r.headers['location'] == '/student/progress?view=grades'          # AC4
    assert s.post('/account/ui-language', {'lang': 'bn', 'next': '//evil.example/x'}).headers['location'] == '/'
    assert s.post('/account/ui-language', {'lang': 'fr', 'next': '/student'}).status_code == 400
    r = s.post('/account/ui-language', {'lang': 'en', 'next': '/student'})
    assert '<html lang="en">' in s.get('/student').text


def test_flash_and_dates_in_bangla(content, login):
    make_user(content, 'stu')
    s = login('stu')
    s.post('/account/ui-language', {'lang': 'bn', 'next': '/messages'})
    r = s.post('/messages/new', {'body': 'প্রশ্ন'}, follow_redirects=True)
    assert 'শিক্ষকদের কাছে পাঠানো হয়েছে' in r.text   # 2.14.1: Bangla words throughout
    assert re.search(r'\d{2} (জানু|ফেব্রু|মার্চ|এপ্রিল|মে|জুন|জুলাই|আগস্ট|সেপ্টে|অক্টো|নভে|ডিসে) \d{4}', r.text)


def test_bangla_font_weight_is_small():
    """AC2: the Bangla web font adds at most 40 KB (a subset, loaded only on pages that show Bangla, cached by its hash)."""
    d = os.path.join(ROOT, 'static', 'fonts')
    sizes = [os.path.getsize(os.path.join(d, f)) for f in os.listdir(d) if f.startswith('noto-sans-bengali') and f.endswith('.woff2')]
    assert sizes and max(sizes) <= 40 * 1024
