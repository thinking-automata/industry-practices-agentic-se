"""LMS 2.13.2: UI/UX audit release 3: design system, disclosure and safety."""
import glob
import os
import re
from datetime import timedelta

import pytest

from conftest import Client, make_user
from app import config
from app.models import AuditLog, Task, now

ROOT = os.path.join(os.path.dirname(__file__), '..', 'app')
CSS = open(os.path.join(ROOT, 'static', 'style.css'), encoding='utf-8').read()


@pytest.fixture(autouse=True)
def mfa_off(monkeypatch):
    monkeypatch.setattr(config, 'MFA_REQUIRED', False)


def test_tokens_one_sans_font_and_no_emoji_icons():
    root = CSS[CSS.index(':root{'):CSS.index('}', CSS.index(':root{'))]
    for tok in ('--chrome-bg:#11151C', '--attn:#B35200', '--sans:Inter', '--radius'):
        assert tok in root
    rest = CSS.replace(root, '')
    assert '#11151C' not in rest and '#1A202A' not in rest and '#202733' not in rest
    assert 'font:var(--fs-md)/1.6 var(--sans)' in CSS   # 2.14.0: the 16 px body is the --fs-md token
    bad = [p for p in glob.glob(os.path.join(ROOT, 'templates', '**', '*.html'), recursive=True)
           if re.search('[✨🔒⚠👍👎]', open(p, encoding='utf-8').read())]
    assert bad == []


def test_touch_targets_and_phone_overlays():
    coarse = CSS.split('@media (pointer:coarse){', 1)[1].split('\n}\n', 1)[0]
    assert 'min-height:44px' in coarse
    assert '.fbtab,.guide-launch{display:none!important}' in CSS


def test_feedback_entry_in_phone_more(content, login):
    make_user(content, 'stu')
    html = login('stu').get('/student').text
    more = html.split('bb-more')[1].split('</details>')[0]
    assert more.index('href="/help"') < more.index('data-fb-open')


def test_week_page_folds_empty_sections(content, login):
    make_user(content, 'stu')
    html = login('stu').get('/student/week/12').text
    if 'No quiz, practice set or assignment this week.' in html:
        assert '<h2>Practice sets</h2>' not in html and '<h2>Assignments</h2>' not in html


def test_feedback_reply_is_a_disclosure():
    src = open(os.path.join(ROOT, 'templates', 'student', 'feedback.html'), encoding='utf-8').read()
    assert '<details class="replydd"><summary class="btn small secondary">' in src


def test_create_form_after_list_and_conditional_fields(content, login):
    make_user(content, 'fac', role='faculty')
    html = login('fac').get('/teacher/tasks').text
    assert html.index('<h1>Assignments</h1>') < html.index('<details class="addform" id="new">')
    assert 'class="cond cond-penalty"' in html and 'class="cond cond-team"' in html
    assert 'form:has(option[value=penalty]:checked) .cond-penalty' in CSS


def test_destructive_actions_ask_first():
    for rel, text in (('teacher/materials.html', 'data-confirm="Remove'), ('admin/terms.html', 'data-confirm="Archive'),
                      ('officehours/staff.html', 'data-confirm="Remove this slot'), ('account.html', 'data-confirm=')):
        assert text in open(os.path.join(ROOT, 'templates', rel), encoding='utf-8').read(), rel
    js = open(os.path.join(ROOT, 'static', 'topbar.js'), encoding='utf-8').read()
    assert "querySelectorAll('[data-confirm]')" in js and "form[data-unsaved]" in js


def test_course_setup_section_nav_and_unsaved_notice(content, login):
    make_user(content, 'fac', role='faculty')
    html = login('fac').get('/teacher/course').text
    assert '<nav class="secnav"' in html and html.count('data-unsaved') >= 5 and 'Unsaved changes in this section' in html


def test_system_page_warns_and_audit_reads_well(content, login):
    u = make_user(content, 'boss', role='admin', roles=['admin'])
    content.add(AuditLog(action='mfa_locked_refused', target=f'user:{u.id}', detail={'failures': 20}))
    content.commit()
    s = login('boss')
    sysp = s.get('/admin/system').text
    assert 'class="badge' in sysp.split('<h2>Health</h2>')[1].split('</table>')[0]
    aud = s.get('/admin/audit?action=mfa_locked').text
    assert 'Mfa locked refused' in aud and 'failed or refused' in aud and f'href="/admin/people/{u.id}">Boss</a>' in aud and '<dt>failures</dt>' in aud


def test_one_primary_button_per_dashboard():
    assert 'ul.needs li:not(:first-child) .btn{background:var(--paper)' in CSS
    adm = open(os.path.join(ROOT, 'templates', 'admin', 'dashboard.html'), encoding='utf-8').read()
    quick = adm.split('<p class="row quick">')[1].split('</p>')[0]
    assert quick.count('class="btn') == 4 and 'class="btn small"' not in quick


def test_calmer_sign_in_pages():
    c = Client()
    html = c.get('/login').text
    assert 'Signing in from' not in html and 'bdkicker' not in html
    assert 'signin-in' not in CSS and 'margin:clamp(24px,10vh,96px) 0 var(--sp3) clamp(16px,4vw,56px)' in CSS   # 2.14.0: the same calm card, on tokens
