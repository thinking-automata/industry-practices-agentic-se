"""Learning materials: the course's public pages (weeks/, a few docs/ files, README.md) served inside the LMS.

Pure functions: no HTTP here. A "repo path" is a POSIX path relative to CONTENT_DIR, e.g. 'weeks/week-01/homework.md'.
URL scheme: /materials/<repo path>; a folder (/materials/weeks/week-01) shows its README.md or a file list.
Links in the markdown (and on GitHub Pages / github.com) are rewritten to /materials/... when the LMS has the file.
"""
import html
import os
import posixpath
import re
from urllib.parse import unquote, urlsplit

import markdown

from . import config, policy

SITE = 'https://thinking-automata.github.io/industry-practices-agentic-se/'
SITE_PATH = '/industry-practices-agentic-se/'          # root-relative links inside the GitHub Pages html files
REPO = 'https://github.com/thinking-automata/industry-practices-agentic-se'
_GH = re.compile(r'^https?://(?:www\.)?github\.com/thinking-automata/industry-practices-agentic-se/(?:blob|tree)/[^/]+/?(.*)$')
_LMS_HOSTS = {'orange-lms.62-171-148-12.sslip.io', 'agentic-se.62-171-148-12.sslip.io',   # the old address (redirects since 18 Dec 2026)
              urlsplit(config.SITE_URL).netloc.lower()}   # host[:port]: a localhost portal on another port stays external

MD_EXT = {'.md'}
FILE_EXT = {'.png', '.jpg', '.jpeg', '.gif', '.svg', '.pdf', '.csv', '.txt'}
# scripts, code and data the weeks hand out (setup checks, starter code): served as plain text downloads, never executed
TEXT_EXT = {'.sh', '.ps1', '.py', '.js', '.ts', '.tsv', '.yml', '.yaml', '.toml', '.tex', '.gitattributes'}
HTML_DIRS = ('docs/journey', 'docs/interactive')
# what may be served at all (the image copies only these; in development CONTENT_DIR is the whole repo)
SCOPE_FILES = ('README.md', 'docs/course-overview.md', 'docs/agentic-toolchain.md', 'docs/claude-code-free-models.md', 'docs/week-layout.md',
               'docker/README.md', 'docker/details.md')
SCOPE_DIRS = ('weeks', 'docs/figures', 'docs/journey', 'docs/interactive', 'docs/assets', 'templates', 'policies')
TEACHER_NOTES = ('stream-a/session-plan.md', 'stream-b/lab-plan.md')
_WEEK = re.compile(r'^weeks/week-(\d+)(?:/|$)')


def root():
    return os.path.realpath(config.CONTENT_DIR)


# ---------------- paths ----------------

def clean(path):
    """A safe, normalised repo path ('' = the content root), or None. No '..', no absolute paths, no dotfiles."""
    if path is None:
        return None
    path = str(path)
    if '\\' in path or '\x00' in path or path.startswith('/'):
        return None
    parts = [p for p in path.split('/') if p != '']
    if any(p in ('.', '..') or p.startswith('.') for p in parts):
        return None
    return '/'.join(parts)


def abspath(rel):
    """The real file system path of a clean repo path, or None if it escapes CONTENT_DIR (e.g. through a symlink)."""
    rel = clean(rel)
    if rel is None:
        return None
    base = root()
    full = os.path.realpath(os.path.join(base, rel))
    if full != base and os.path.commonpath([base, full]) != base:
        return None
    return full


def in_scope(rel):
    return rel in SCOPE_FILES or any(rel == d or rel.startswith(d + '/') for d in SCOPE_DIRS)


def denied(rel):
    """Never served: quiz data (.json anywhere, practice/ folders, files named quiz*)."""
    parts = rel.split('/')
    name = parts[-1].lower()
    return name.endswith('.json') or 'practice' in parts or name.startswith('quiz')


def ext(rel):
    return posixpath.splitext(rel)[1].lower()


def kind(rel):
    """'md', 'file', 'html', 'dir' or None (not servable). Does not check who is asking."""
    rel = clean(rel)
    if not rel or not in_scope(rel) or denied(rel):
        return None
    full = abspath(rel)
    if not full:
        return None
    if os.path.isdir(full):
        return 'dir'
    if not os.path.isfile(full):
        return None
    e = ext(rel)
    if e in MD_EXT:
        return 'md'
    if e in FILE_EXT or e in TEXT_EXT:
        return 'file'
    if e == '.html' and posixpath.dirname(rel) in HTML_DIRS:
        return 'html'
    return None


def week_of(rel):
    m = _WEEK.match(rel or '')
    return int(m.group(1)) if m else None


def teacher_only(rel):
    return bool(_WEEK.match(rel or '')) and any(rel.endswith('/' + n) for n in TEACHER_NOTES)


def visible(rel, staff):
    """May this viewer see this repo path? Staff see everything; students only open weeks and no teacher notes."""
    if staff:
        return True
    if teacher_only(rel):
        return False
    w = week_of(rel)
    return w is None or policy.week_open(w)


# ---------------- links ----------------

def site_target(p):
    """A GitHub Pages path ('journey/week-01.html') -> the repo path the LMS serves, or None."""
    p = unquote(p or '').strip('/')
    if p in ('', 'index.html'):
        return 'README.md'
    cands = []
    if p.startswith('view/') and p.endswith('.html'):
        cands.append(p[5:-5] + '.md')
    if p in ('interactive', 'interactive/index.html', 'journey'):
        cands.append('docs/' + p.split('/')[0] + '/index.html')
    cands.append('docs/' + p)
    cands.append(p)
    for c in cands:
        c = clean(c)
        if c and kind(c):
            return c
    return None


def internal(rel, frag=''):
    rel = rel.rstrip('/')
    return '/materials/' + rel + (('#' + frag) if frag else '')


def rewrite(href, base_rel):
    """One link or image source from page `base_rel` -> (new url, is_external)."""
    href = (href or '').strip()
    if not href or href.startswith('#'):
        return href, False
    sp = urlsplit(href)
    if sp.scheme in ('mailto', 'tel'):
        return href, False
    if sp.scheme in ('http', 'https') or href.startswith('//'):
        host = (sp.netloc or '').lower()
        if host in _LMS_HOSTS:
            return (sp.path or '/') + (('?' + sp.query) if sp.query else '') + (('#' + sp.fragment) if sp.fragment else ''), False
        full = href.split('#', 1)[0].split('?', 1)[0]
        if full.rstrip('/') + '/' == SITE or full.startswith(SITE):
            t = site_target(full[len(SITE):] if full.startswith(SITE) else '')
            if t:
                return internal(t, sp.fragment), False
        m = _GH.match(full)
        if m:
            t = clean(unquote(m.group(1)))
            if t is not None and kind(t):
                return internal(t, sp.fragment), False
        return href, True
    if sp.scheme:                                   # javascript:, data: and the like: drop
        return '#', False
    if href.startswith(SITE_PATH):                  # root-relative links in the GitHub Pages html files
        t = site_target(sp.path[len(SITE_PATH):])
        return (internal(t, sp.fragment), False) if t else (SITE + sp.path[len(SITE_PATH):], True)
    if href.startswith('/'):
        return href, False
    target = posixpath.normpath(posixpath.join(posixpath.dirname(base_rel), unquote(sp.path)))
    if target == '.' or target.startswith('..'):
        return href, True
    t = clean(target)
    if t is not None and kind(t):
        return internal(t, sp.fragment), False
    w = week_of(target)
    if w and '/practice/' in '/' + target + '/':   # practice sets are taken in the LMS, never read as files
        return f'/student/week/{w}', False
    return f'{REPO}/blob/main/{target}' + (('#' + sp.fragment) if sp.fragment else ''), True   # e.g. scripts, templates


_TAG = re.compile(r'<(a|img)\b([^>]*)>', re.I)
_ATTR = re.compile(r'''\b(href|src)\s*=\s*(?:"([^"]*)"|'([^']*)')''', re.I)


def rewrite_html(text, base_rel):
    """Rewrite every <a href> and <img src> in an html fragment."""
    def tag(m):
        name, attrs = m.group(1), m.group(2)
        am = _ATTR.search(attrs)
        if not am:
            return m.group(0)
        old = html.unescape(am.group(2) if am.group(2) is not None else am.group(3))
        new, external = rewrite(old, base_rel)
        attrs = attrs[:am.start()] + f'{am.group(1)}="{html.escape(new, quote=True)}"' + attrs[am.end():]
        if external and name.lower() == 'a':
            if re.search(r'\bclass\s*=\s*"', attrs):
                attrs = re.sub(r'\bclass\s*=\s*"', 'class="external ', attrs, count=1)
            else:
                attrs += ' class="external"'
            if not re.search(r'\brel\s*=', attrs):
                attrs += ' rel="noopener"'
        return f'<{name}{attrs}>'
    return _TAG.sub(tag, text)


# ---------------- markdown ----------------

_COMMENT = re.compile(r'<!--.*?-->', re.S)
_H1 = re.compile(r'^#\s+(.+?)\s*#*\s*$', re.M)


def title_of(text, rel):
    m = _H1.search(text or '')
    if m:
        return m.group(1).strip()
    name = posixpath.splitext(posixpath.basename(rel))[0]
    return name.replace('-', ' ').replace('_', ' ').capitalize()


def render_markdown(text, rel):
    """(html, title) of a markdown page at repo path `rel`, with its links rewritten."""
    text = _COMMENT.sub('', text or '')
    md = markdown.Markdown(extensions=['tables', 'fenced_code', 'sane_lists', 'toc'])
    from .callouts import transform                     # 2.11.3: > [!TIP] / [!NOTE] / [!WARNING] / [!INFO] blocks
    return rewrite_html(transform(md.convert(text)), rel), title_of(text, rel)


def read(rel):
    with open(abspath(rel), encoding='utf-8', errors='replace') as fh:
        return fh.read()


LMS_BAR = ('<div style="font:14px system-ui,sans-serif;padding:8px 16px;background:#F2F3F5;border-bottom:1px solid #d5d8dd">'
           '<a href="/materials" style="color:#1F3A5F">&larr; Learning materials</a> &middot; '
           '<a href="/courses" style="color:#1F3A5F">My courses</a></div>')


def html_file(rel):
    """A GitHub Pages html page (journey, interactive figure) shown inside the LMS: the public site's own navigation and
    footer (with its GitHub links) are removed, a bar back into the LMS is added, and its links point at the LMS."""
    html = re.sub(r'<nav>.*?</nav>|<footer>.*?</footer>', '', read(rel), count=0, flags=re.S)
    html = re.sub(r'(<body[^>]*>)', lambda m: m.group(1) + LMS_BAR, html, count=1)
    return rewrite_html(html, rel)


def listing(rel, staff):
    """A folder without a README: its servable files and subfolders that this viewer may see."""
    out = []
    for name in sorted(os.listdir(abspath(rel))):
        child = f'{rel}/{name}'
        k = kind(child)
        if k and visible(child, staff):
            out.append({'name': name + ('/' if k == 'dir' else ''), 'url': internal(child), 'kind': k})
    return out


# ---------------- index ----------------

def unit_dir(w):
    return f'weeks/week-{w:02d}'


def unit_pages(w):
    d = unit_dir(w)
    pages = [('Overview', d + '/README.md'), ('Homework', d + '/homework.md'), ('Details', d + '/details.md'),
             ('Stream A', d + '/stream-a/README.md'), ('Stream B', d + '/stream-b/README.md')]
    out = [{'label': label, 'url': internal(p)} for label, p in pages if kind(p)]
    slides = d + '/slides'
    if kind(slides) == 'dir':
        pdfs = sorted(n for n in os.listdir(abspath(slides)) if n.lower().endswith('.pdf'))
        if pdfs:
            out.append({'label': 'Slides (PDF)', 'url': internal(f'{slides}/{pdfs[0]}')})
    return out


def index(staff):
    """One entry per unit 1..n_units() that has a README and that this viewer may see."""
    units = []
    for w in range(1, policy.n_units() + 1):
        readme = unit_dir(w) + '/README.md'
        if not kind(readme) or not visible(readme, staff):
            continue
        units.append({'week': w, 'title': title_of(read(readme), readme), 'url': internal(unit_dir(w)), 'pages': unit_pages(w),
                      'open': policy.week_open(w)})
    extra = [{'label': label, 'url': internal(p)} for label, p in
             (('Course overview', 'README.md'), ('Tools and setup', 'docs/agentic-toolchain.md')) if kind(p)]
    return {'units': units, 'extra': extra}
