"""2.11.3: Markdown callouts. A blockquote that starts with [!TIP], [!NOTE], [!WARNING] or [!INFO] (GitHub's [!IMPORTANT] and
[!CAUTION] map to note and warning) becomes the same callout box as the Jinja macro `callout()`. Keywords inside code blocks in
a callout are wrapped in <span class="kw"> (a small, safe highlighter: the HTML is already escaped by Markdown)."""
import re

ICONS = {
    'tip': 'M21 5c-1.1-.35-2.3-.5-3.5-.5-1.95 0-4.05.4-5.5 1.5-1.45-1.1-3.55-1.5-5.5-1.5S2.45 4.9 1 6v14.65c0 .25.25.5.5.5.1 0 .15-.05.25-.05'
           'C3.1 20.45 5.05 20 6.5 20c1.95 0 4.05.4 5.5 1.5 1.35-.85 3.8-1.5 5.5-1.5 1.65 0 3.35.3 4.75 1.05.1.05.15.05.25.05.25 0 .5-.25.5-.5V6'
           'c-.6-.45-1.25-.75-2-1zm0 13.5c-1.1-.35-2.3-.5-3.5-.5-1.7 0-4.15.65-5.5 1.5V8c1.35-.85 3.8-1.5 5.5-1.5 1.2 0 2.4.15 3.5.5z',
    'note': 'M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20zm1 15h-2v-6h2zm0-8h-2V7h2z',
    'info': 'M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20zm1 15h-2v-6h2zm0-8h-2V7h2z',
    'warning': 'M1 21h22L12 2zm12-3h-2v-2h2zm0-4h-2v-4h2z',
}
NAMES = {'tip': 'Tip', 'note': 'Note', 'warning': 'Warning', 'info': 'Info'}
ALIAS = {'TIP': 'tip', 'NOTE': 'note', 'IMPORTANT': 'note', 'WARNING': 'warning', 'CAUTION': 'warning', 'INFO': 'info'}
KEYWORDS = r'\b(def|class|return|import|from|if|else|elif|for|while|in|not|and|or|None|True|False|const|let|var|function|async|await|' \
           r'try|except|catch|finally|with|as|kubectl|git|docker|pip|npm|SELECT|FROM|WHERE|INSERT|UPDATE)\b'
_BQ = re.compile(r'<blockquote>(.*?)</blockquote>', re.S)
_MARK = re.compile(r'<p>\[!(TIP|NOTE|IMPORTANT|WARNING|CAUTION|INFO)\]\s*(?:<br\s*/?>)?\s*', re.I)


def box(kind, inner_html):
    k = kind if kind in ICONS else 'info'
    return (f'<div class="callout co-{k}" role="note"><svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="{ICONS[k]}"/></svg>'
            f'<div class="co-body"><span class="sr-only">{NAMES[k]}: </span>{inner_html}</div></div>')


def _hl(m):
    return m.group(1) + re.sub(KEYWORDS, r'<span class="kw">\1</span>', m.group(2)) + m.group(3)


def transform(html):
    """Each [!KIND] marker in a blockquote starts a callout (Markdown merges quotes separated by a blank line, so one quote
    may hold several callouts); a quote without a marker stays a quote."""
    def repl(m):
        inner = m.group(1).strip()
        marks = list(_MARK.finditer(inner))
        if not marks or marks[0].start() != 0:
            return m.group(0)
        out = []
        for i, mk in enumerate(marks):
            seg = inner[mk.end():marks[i + 1].start() if i + 1 < len(marks) else len(inner)].strip()
            seg = re.sub(r'<p>\s*</p>', '', '<p>' + seg)
            seg = re.sub(r'(<pre><code[^>]*>)(.*?)(</code></pre>)', _hl, seg, flags=re.S)
            out.append(box(ALIAS[mk.group(1).upper()], seg))
        return '\n'.join(out)
    return _BQ.sub(repl, html or '')
