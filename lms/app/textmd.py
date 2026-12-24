"""2.12.11: Markdown that teachers type (assignment descriptions, text rubrics, quiz explanations), rendered safely.

Unlike course-repository pages (app.materials.render_markdown, trusted content), this text comes from people, so:
- raw HTML is switched off: "<script>" or "<img onerror=...>" is shown as text, never parsed;
- every link and image address is checked after rendering (entities decoded first): only http(s), mailto, same-site
  paths and #anchors stay; anything else (javascript:, data:, vbscript:, //host) becomes "#";
- links to other sites get rel="noopener nofollow".
Single line breaks are kept (nl2br), so descriptions written as plain text look as they did with white-space: pre-wrap.
"""
import html
import re

import markdown
from markupsafe import Markup

_EXT = ['tables', 'sane_lists', 'fenced_code', 'nl2br']
_ATTR = re.compile(r'\b(href|src)="([^"]*)"', re.I)
_SAFE = re.compile(r'^(https?://|mailto:|/(?!/)|#)', re.I)
_A_EXT = re.compile(r'<a href="(https?://[^"]*)"', re.I)


_LIST = re.compile(r'^\s{0,3}([-*+]|\d{1,3}[.)])\s+\S')
_TABLE = re.compile(r'^\s{0,3}\|')


def _blocks(text):
    """Teachers often start a list or table straight under a line of text; Markdown needs a blank line there."""
    out, fence, prev = [], False, ''
    for line in text.replace('\r\n', '\n').split('\n'):
        if line.lstrip().startswith('```'):
            fence = not fence
        elif not fence and prev.strip():
            if (_LIST.match(line) and not _LIST.match(prev) and not prev.startswith((' ', '\t'))) or (_TABLE.match(line) and not _TABLE.match(prev)):
                out.append('')
        out.append(line)
        prev = line
    return '\n'.join(out)


_SEP = re.compile(r'^\s{0,3}\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$')


def _tables(text):
    """A run of | pipe | rows with no |---| line under its first row is not a Markdown table; give it an empty header
    (hidden by CSS) so the rows still show as a table, e.g. rubrics written as rows only."""
    lines, out, i = text.split('\n'), [], 0
    while i < len(lines):
        if _TABLE.match(lines[i]):
            j = i
            while j < len(lines) and _TABLE.match(lines[j]):
                j += 1
            run = lines[i:j]
            if not (len(run) > 1 and _SEP.match(run[1])) and not any(_SEP.match(x) for x in run):
                n = max(1, run[0].strip().strip('|').count('|') + 1)
                out += ['|' + ' |' * n, '|' + '---|' * n]
            out += run
            i = j
        else:
            out.append(lines[i])
            i += 1
    return '\n'.join(out)


def _md():
    m = markdown.Markdown(extensions=_EXT, output_format='html')
    m.preprocessors.deregister('html_block')              # no raw HTML blocks
    m.inlinePatterns.deregister('html')                   # no inline raw HTML
    return m


def _url(m):
    value = html.unescape(m.group(2)).strip()
    value = re.sub(r'[\x00-\x20]', '', value)             # "java\tscript:" and friends
    return f'{m.group(1)}="{html.escape(value, quote=True) if _SAFE.match(value) else "#"}"'


def render(text):
    """Safe HTML (Markup) for teacher-written Markdown; empty Markup for empty text."""
    if not text or not str(text).strip():
        return Markup('')
    out = _md().convert(_tables(_blocks(str(text))))
    out = _ATTR.sub(_url, out)
    out = _A_EXT.sub(lambda m: f'<a href="{m.group(1)}" rel="noopener nofollow"', out)
    return Markup(out)
