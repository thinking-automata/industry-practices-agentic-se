"""2.12.9 (Q-8): accessibility scan of the key LMS pages with axe-core (WCAG 2.0, 2.1 and 2.2, levels A and AA).

There is no CI pipeline in this repository, so this script is part of the release checklist (docs: lms/docs/accessibility.md).
It downloads a pinned axe-core from the npm registry and refuses to run if the file does not match the published sha512, then
signs in as a student and as a teacher (accounts passed in the environment, never on the command line) and scans each page
at 1280 px and 375 px. Exit code 1 when any serious or critical violation is found.

  A11Y_BASE=http://127.0.0.1:8110 A11Y_STUDENT=... A11Y_TEACHER=... A11Y_PASSWORD=... python tools/a11y_scan.py report.json
Since 2.12.15 teachers need two-step sign-in: pass the teacher account's TOTP secret in A11Y_TOTP_TEACHER (local test accounts only).
Since 2.14.0 every page is scanned in the light and the dark theme (A11Y_THEMES=light,dark by default; the browser's colour scheme).
"""
import base64
import hashlib
import io
import json
import os
import sys
import tarfile
import urllib.request

AXE_VERSION = '4.14.1'
AXE_URL = f'https://registry.npmjs.org/axe-core/-/axe-core-{AXE_VERSION}.tgz'
AXE_INTEGRITY = 'sha512-FHfa+lmNjQZfJz1q8wKqIDwC6DExcHt/pkjNQb09a3NPjCKg2rhu5qb2S4r76ASyFNNtuFooJpZe37OgudVGtQ=='   # npm "integrity" of the pinned version
TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']
STUDENT_PAGES = ['/login', '/student', '/student/week/1', '/student/tasks', '/student/task/{task}', '/student/feedback', '/student/progress',
                 '/student/team', '/messages', '/messages/new', '/office-hours', '/attendance', '/account', '/timeline', '/notifications', '/accessibility']
TEACHER_PAGES = ['/teacher', '/teacher/students', '/teacher/grading', '/teacher/tasks', '/teacher/task/{task}', '/teacher/messages',
                 '/teacher/attendance', '/teacher/office-hours', '/teacher/materials', '/teacher/course']


def axe_source():
    meta = json.load(urllib.request.urlopen(f'https://registry.npmjs.org/axe-core/{AXE_VERSION}', timeout=30))
    integrity = meta['dist']['integrity']
    if integrity != AXE_INTEGRITY:
        raise SystemExit('axe-core: the registry integrity value changed; refusing to run')
    data = urllib.request.urlopen(AXE_URL, timeout=60).read()
    if 'sha512-' + base64.b64encode(hashlib.sha512(data).digest()).decode() != AXE_INTEGRITY:
        raise SystemExit('axe-core: the download does not match its sha512; refusing to run')
    with tarfile.open(fileobj=io.BytesIO(data)) as t:
        return t.extractfile('package/axe.min.js').read().decode()


def scan(page, axe):
    page.add_script_tag(content=axe)
    return page.evaluate("""async (tags) => { const r = await axe.run(document, {runOnly: {type: 'tag', values: tags}});
        return r.violations.map(v => ({id: v.id, impact: v.impact, help: v.help, url: v.helpUrl, tags: v.tags,
                                       nodes: v.nodes.slice(0, 5).map(n => n.target.join(' ')), count: v.nodes.length})); }""", TAGS)


def main(out):
    from playwright.sync_api import sync_playwright
    base, pw = os.environ['A11Y_BASE'].rstrip('/'), os.environ['A11Y_PASSWORD']
    task = os.environ.get('A11Y_TASK', '1')
    axe = axe_source()
    results = []
    used = {}
    with sync_playwright() as p:
        b = p.chromium.launch()
        for who, pages in (('student', STUDENT_PAGES), ('teacher', TEACHER_PAGES)):
            for theme, width in [(t, w) for t in os.environ.get('A11Y_THEMES', 'light,dark').split(',') for w in (1280, 375)]:
                ctx = b.new_context(viewport={'width': width, 'height': 900}, bypass_csp=True, color_scheme=theme)   # CSP forbids the injected axe script
                pg = ctx.new_page()
                pg.goto(base + '/login')
                pg.fill('#u', os.environ['A11Y_' + who.upper()])
                pg.fill('#p', pw)
                with pg.expect_navigation():
                    pg.click('button:has-text("Log in")')
                if '/login/mfa' in pg.url and os.environ.get('A11Y_TOTP_' + who.upper()):    # 2.13.0: staff sign in with two steps
                    import time
                    import pyotp
                    while 30 - int(time.time()) % 30 < 4 or int(time.time()) // 30 == used.get('step'):
                        time.sleep(1)                 # each code works once (2.12.17, L-1): wait for the next one
                    used['step'] = int(time.time()) // 30
                    pg.fill('input[name=code]', pyotp.TOTP(os.environ['A11Y_TOTP_' + who.upper()]).now())
                    with pg.expect_navigation():
                        pg.press('input[name=code]', 'Enter')
                    if '/login' in pg.url:
                        raise SystemExit(f'{who}: two-step sign-in failed; nothing scanned')
                for path in pages:
                    if path == '/login' and who != 'student':
                        continue
                    if path == '/login':
                        lp = b.new_context(viewport={'width': width, 'height': 900}, bypass_csp=True, color_scheme=theme).new_page()
                        lp.goto(base + path)
                        v = scan(lp, axe)
                    else:
                        r = pg.goto(base + path.format(task=task))
                        tw = pg.locator('.tourwelcome button:has-text("Explore on my own")')
                        if tw.count() and tw.is_visible():
                            tw.click()
                        v = scan(pg, axe) if r and r.status == 200 else [{'id': 'http', 'impact': 'critical', 'help': f'HTTP {r.status if r else "?"}', 'nodes': [], 'count': 1}]
                    results.append({'who': who, 'theme': theme, 'width': width, 'path': path, 'violations': v})
                ctx.close()
        b.close()
    json.dump({'axe': AXE_VERSION, 'tags': TAGS, 'results': results}, open(out, 'w'), indent=1)
    bad = [(r['path'], r.get('theme'), r['width'], v['id'], v['impact'], v['count']) for r in results for v in r['violations'] if v['impact'] in ('serious', 'critical')]
    pages = len({(r['who'], r['path']) for r in results})
    print(f'axe-core {AXE_VERSION}: {pages} pages x 2 widths x {len({r.get("theme") for r in results})} themes; serious or critical: {len(bad)}')
    for x in sorted(set(bad)):
        print('  ', *x)
    minor = sorted({(v['id'], v['impact']) for r in results for v in r['violations'] if v['impact'] not in ('serious', 'critical')})
    if minor:
        print('moderate or minor rules seen:', ', '.join(f'{i} ({m})' for i, m in minor))
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else 'a11y-report.json'))
