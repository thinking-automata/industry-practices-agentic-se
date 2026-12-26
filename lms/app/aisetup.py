"""2.20.0: the AI course-setup assistant: a syllabus or old course plan (PDF, Word or text) -> a draft of the course setup
workbook -> the existing "every change before it is applied" review page. Nothing is applied without the teacher's review.

The teacher's own free AI writes the draft (gateway feature 'setup': the course AI switch, free models only, the usage log).
The draft is turned into the same workbook the Excel template uses and read by the same parser (courseplan.parse), so every
check of an uploaded template applies to it too.
"""
import io
import re
import zipfile

MAX_BYTES = 5_000_000
MAX_PAGES = 40
MAX_CHARS = 14_000


class Unreadable(Exception):
    pass


def extract_text(name, data):
    """Plain text of a PDF, a Word (.docx) or a text file."""
    n = (name or '').lower()
    if len(data) > MAX_BYTES:
        raise Unreadable('The file is larger than 5 MB.')
    if n.endswith('.pdf') or data[:5] == b'%PDF-':
        try:
            from pypdf import PdfReader
            r = PdfReader(io.BytesIO(data))
            text = '\n'.join((p.extract_text() or '') for p in r.pages[:MAX_PAGES])
        except Exception:
            raise Unreadable('That PDF could not be read. Save it again as PDF, or upload the Word file.')
    elif n.endswith('.docx'):
        try:
            from defusedxml import ElementTree as ET
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                info = z.getinfo('word/document.xml')
                if info.file_size > 20_000_000:
                    raise Unreadable('That Word file is too large to read.')
                root = ET.fromstring(z.read(info))
            ns = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
            text = '\n'.join(''.join(t.text or '' for t in p.iter(ns + 't')) for p in root.iter(ns + 'p'))
        except Unreadable:
            raise
        except Exception:
            raise Unreadable('That Word file could not be read. Save it as .docx and try again.')
    elif n.endswith(('.txt', '.md')):
        text = data.decode('utf-8', errors='replace')
    else:
        raise Unreadable('Upload a PDF, a Word file (.docx) or a text file.')
    text = re.sub(r'[ \t]+', ' ', re.sub(r'\n{3,}', '\n\n', text)).strip()
    if len(text) < 200:
        raise Unreadable('Too little text was found in the file (a scanned PDF has no text; upload the Word file instead).')
    return text[:MAX_CHARS]


def _num(v, default=None):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def to_workbook(draft, course):
    """The AI draft -> the bytes of a course setup workbook (the same sheets as the template)."""
    from openpyxl import Workbook
    from . import coursebook as CB
    from .copo import STANDARD_POS
    from .routes import courseplan as CP
    wb = Workbook()
    ws = wb.active
    ws.title = 'Read me'
    ws.append(['Draft written by AI from an uploaded syllabus: check every change on the review page.'])
    weeks = sorted((w for w in draft.get('weeks') or [] if _num(w.get('week'))), key=lambda w: _num(w.get('week')))[:52]
    ws = wb.create_sheet('Course')
    ws.append(['Field', 'Value'])
    for row in (('Code', course.code), ('Title', course.title), ('Department', course.department or ''), ('Unit', 'Week'),
                ('Number of units', max(1, min(52, int(max((_num(w.get('week'), 0) for w in weeks), default=len(weeks)) or 1)))),
                ('Streams (comma separated)', '')):
        ws.append(list(row))
    ws = wb.create_sheet('Weeks')
    ws.append(CP.WEEK_COLS)
    for w in weeks:
        ws.append([int(_num(w.get('week'))), str(w.get('title') or '')[:120], str(w.get('lecture') or ''), '', '', str(w.get('reading') or ''),
                   str(w.get('deliverable') or ''), 'Yes', '', 'No', ''])
    cos = [c for c in draft.get('outcomes') or [] if re.fullmatch(r'CO\d{1,2}', str(c.get('code') or '').upper())]
    ws = wb.create_sheet('Outcomes')
    ws.append(['CO', 'Description', 'Programme outcomes (PO)', 'Assessed in'])
    for c in cos:
        ws.append([str(c['code']).upper(), str(c.get('text') or '')[:500], '', str(c.get('assessed') or '')[:200]])
    ws = wb.create_sheet('Programme outcomes')
    ws.append(['PO', 'Description'])
    for k, v in STANDARD_POS:
        ws.append([k, v])
    ws = wb.create_sheet('CO-PO matrix')
    pos = [k for k, _ in STANDARD_POS]
    ws.append(['CO'] + pos)
    levels = {}
    for m in draft.get('copo') or []:
        co, po, lv = str(m.get('co') or '').upper(), str(m.get('po') or '').upper(), _num(m.get('level'))
        if co in {str(c['code']).upper() for c in cos} and po in pos and lv in (1, 2, 3):
            levels.setdefault(co, {})[po] = int(lv)
    for c in cos:
        ws.append([str(c['code']).upper()] + [levels.get(str(c['code']).upper(), {}).get(p, '') for p in pos])
    if draft.get('assessment'):
        ws = wb.create_sheet('Assessment')
        ws.append(['Key', 'Component', 'Weight (%)'])
        for a in draft['assessment']:
            key = re.sub(r'[^a-z0-9_]+', '_', str(a.get('key') or a.get('label') or '').lower()).strip('_')[:20] or None
            if key and key[0].isdigit():
                key = 'c_' + key[:18]
            ws.append([key, str(a.get('label') or key or '')[:80], _num(a.get('weight'), 0)])
    keys = set()
    ws = wb.create_sheet('Assignments')
    ws.append(CB.ASSIGN_COLS)
    for i, a in enumerate(draft.get('assignments') or [], 1):
        k = str(a.get('key') or f'A{i}')[:10]
        if k in keys:
            continue
        keys.add(k)
        ws.append([k, str(a.get('title') or k)[:300], int(_num(a.get('week'), 0)) or '', 'other', '', '', _num(a.get('points'), 10),
                   'Team' if str(a.get('work') or '').lower().startswith('team') else 'Individual', 'File', 'Accept', 0, 'No',
                   str(a.get('description') or '')[:20000], ''])
    ws = wb.create_sheet('Rubric')
    ws.append(CB.RUBRIC_COLS)
    for r in draft.get('rubrics') or []:
        if str(r.get('assignment') or '') not in keys:
            continue
        for lv in (r.get('levels') or [])[:5]:
            ws.append([str(r['assignment']), str(r.get('criterion') or '')[:200], '', str(lv.get('label') or '')[:60], _num(lv.get('points'), 0),
                       str(lv.get('desc') or '')[:500]])
    ab = draft.get('about') or {}
    ws = wb.create_sheet('About')
    ws.append(['Field', 'Text'])
    for k, label in CP.ABOUT:
        if ab.get(k):
            ws.append([label, str(ab[k])[:20000]])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
