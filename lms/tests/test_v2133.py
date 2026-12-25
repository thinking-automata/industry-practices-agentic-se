"""LMS 2.13.3: the sign-in page fully in Bangla (labels, button, heading and the statistics card), in plain Bangla UI words."""
import html
import os
import re

from conftest import Client

ROOT = os.path.join(os.path.dirname(__file__), '..', 'app')
ENGLISH = ['Log in', 'Email or username', 'Password', 'Sign up', 'Forgot', 'Eight divisions', 'Whole country', 'Choose a division',
           'courses for students', 'Developed by', 'Teacher-দের', 'Course।', 'Password ভুলে', 'Sign up করুন']


def _visible(page):
    page = re.sub(r'<script\b.*?</script>|<style\b.*?</style>', ' ', page, flags=re.S)
    attrs = ' '.join(re.findall(r'\b(?:aria-label|placeholder|title|alt)="([^"]*)"', page))
    return html.unescape(re.sub(r'<[^>]+>', ' ', page) + ' ' + attrs)


def test_login_page_in_bangla_has_no_english_ui_text():
    c = Client()
    c.get('/login')
    c.post('/ui-language', {'lang': 'bn', 'next': '/login'})
    page = c.get('/login').text
    assert '<html lang="bn">' in page
    text = _visible(page).replace('Switch to English', '')            # the language button names its target language
    left = [w for w in ENGLISH if w in text]
    assert left == [], left
    for bn in ('লগ ইন', 'ইমেইল বা ইউজারনেম', 'পাসওয়ার্ড', 'সাইন আপ', 'শিক্ষক', 'কোর্স', 'আটটি বিভাগ, একটি দেশ'):
        assert bn in text, bn


def test_statistics_card_script_follows_the_page_language():
    js = open(os.path.join(ROOT, 'static', 'login-sketch.js'), encoding='utf-8').read()
    assert "document.documentElement.lang === 'bn'" in js
    for bn in ('সারা দেশ', 'প্রাথমিক স্তরের প্রতিষ্ঠান', 'মাধ্যমিক বিদ্যালয়', 'বিশ্ববিদ্যালয়', 'চট্টগ্রাম', 'বরিশাল', ' বিভাগ'):
        assert bn in js, bn
    assert 'Signing in from' not in js


def test_login_page_in_english_is_unchanged():
    page = Client().get('/login').text
    assert '<h1>Log in</h1>' in page and 'Email or username' in page and 'Eight divisions, one country' in page
