"""2.16.1: course outcomes (CO), programme outcomes (PO) and the CO x PO matrix, structured.

Kept in the course settings as copo = {'cos': [{code, text, assessed}], 'pos': [{code, text}], 'map': {CO: {PO: level 1-3}}}.
Every save also writes the plain texts the rest of the LMS reads (insights 'outcomes': "CO1 text" lines, and 'co_po':
"CO1 → PO1 (3), PO2 (2) · assessed in A1" lines), so the Course page and older exports keep working. A course that has only
the older texts gets its structure read from them (levels 2, the strength not being written there).

"Checked by" is also worked out from the course itself: assignments whose rubric criteria are tagged with the CO, and quizzes
tagged with it, next to what the teacher wrote in "assessed in".
"""
import re

from sqlalchemy import select

LEVELS = {1: 'low', 2: 'medium', 3: 'high'}
CODE = re.compile(r'[A-Z]{1,4}\d{1,2}')
# The twelve graduate attributes of the Washington Accord (BAETE uses the same twelve): a starting list, editable per course.
STANDARD_POS = [('PO1', 'Engineering knowledge'), ('PO2', 'Problem analysis'), ('PO3', 'Design and development of solutions'),
                ('PO4', 'Investigation'), ('PO5', 'Modern tool usage'), ('PO6', 'The engineer and society'),
                ('PO7', 'Environment and sustainability'), ('PO8', 'Ethics'), ('PO9', 'Individual work and teamwork'),
                ('PO10', 'Communication'), ('PO11', 'Project management and finance'), ('PO12', 'Life-long learning')]
MAX_COS, MAX_POS = 12, 16


def _from_text(outcomes, co_po):
    cos, pos, mp = [], [], {}
    where = {}
    for line in (co_po or '').splitlines():
        m = re.match(r'\s*(CO\d+)\s*→\s*(.*)', line)
        if not m:
            continue
        po_part, _, w = m.group(2).partition('·')
        where[m.group(1)] = re.sub(r'^\s*assessed in\s*', '', w.strip())
        for pm in re.finditer(r'([A-Z]{1,4}\d{1,2})(?:\s*\((\d)\))?', po_part):
            lvl = int(pm.group(2)) if pm.group(2) and 1 <= int(pm.group(2)) <= 3 else 2
            mp.setdefault(m.group(1), {})[pm.group(1)] = lvl
            if pm.group(1) not in pos:
                pos.append(pm.group(1))
    for line in (outcomes or '').splitlines():
        m = re.match(r'\s*(CO\d+)\s+(.*)', line)
        if m:
            cos.append({'code': m.group(1), 'text': m.group(2).strip(), 'assessed': where.get(m.group(1), '')})
    names = dict(STANDARD_POS)
    pos.sort(key=lambda p: (re.sub(r'\d', '', p), int(re.sub(r'\D', '', p) or 0)))
    return {'cos': cos, 'pos': [{'code': p, 'text': names.get(p, '')} for p in pos], 'map': mp}


def get(db, c):
    """The course's structure (from its settings, else read from the older texts)."""
    s = (c.settings or {}).get('copo')
    if s:
        return {'cos': list(s.get('cos') or []), 'pos': list(s.get('pos') or []), 'map': dict(s.get('map') or {})}
    from . import settings
    ins = settings.get(db, 'insights') or {}
    return _from_text(ins.get('outcomes'), ins.get('co_po'))


def texts(st):
    """(outcomes text, co_po text) in the forms the rest of the LMS reads."""
    out = '\n'.join(f'{x["code"]} {x["text"]}' for x in st['cos'])
    lines = []
    for x in st['cos']:
        row = st['map'].get(x['code']) or {}
        pos = ', '.join(f'{p["code"]} ({row[p["code"]]})' for p in st['pos'] if row.get(p['code']))
        if pos or x.get('assessed'):
            lines.append(f'{x["code"]} → {pos or "–"}' + (f' · assessed in {x["assessed"]}' if x.get('assessed') else ''))
    return out, '\n'.join(lines)


def norm(st):
    """A comparable form (codes, texts, levels in order)."""
    return ([(x['code'], x['text'], x.get('assessed') or '') for x in st['cos']], [(p['code'], p.get('text') or '') for p in st['pos']],
            sorted((co, po, int(v)) for co, row in st['map'].items() for po, v in row.items() if v))


def save(db, c, st, user=None):
    """Store the structure and write the texts (other paragraphs of the texts are kept)."""
    from sqlalchemy.orm.attributes import flag_modified
    from . import settings
    from .routes.courseplan import _merge_co
    c.settings = dict(c.settings or {}, copo=st)
    flag_modified(c, 'settings')
    ins = dict(settings.get(db, 'insights') or {})
    out, cp = texts(st)
    ins['outcomes'], ins['co_po'] = _merge_co(out, ins.get('outcomes')), _merge_co(cp, ins.get('co_po'))
    settings.put(db, 'insights', ins, user)


def from_form(get):
    """The editor's form -> (structure, problems)."""
    problems, cos, pos, mp = [], [], [], {}
    co_idx, po_idx = [], []
    for i in range(MAX_COS):
        code = (get(f'co_code_{i}') or '').strip().upper()
        text = (get(f'co_text_{i}') or '').strip()[:500]
        if not code and not text:
            continue
        if not re.fullmatch(r'CO\d{1,2}', code):
            problems.append(f'"{code or text[:20]}": a course outcome code looks like CO1.')
            continue
        if code in [x['code'] for x in cos]:
            problems.append(f'{code} is listed twice.')
            continue
        cos.append({'code': code, 'text': text, 'assessed': (get(f'co_assessed_{i}') or '').strip()[:200]})
        co_idx.append((i, code))
    for j in range(MAX_POS):
        code = (get(f'po_code_{j}') or '').strip().upper()
        text = (get(f'po_text_{j}') or '').strip()[:200]
        if not code and not text:
            continue
        if not CODE.fullmatch(code):
            problems.append(f'"{code or text[:20]}": a programme outcome code looks like PO1 (or PSO1).')
            continue
        if code in [p['code'] for p in pos]:
            problems.append(f'{code} is listed twice.')
            continue
        pos.append({'code': code, 'text': text})
        po_idx.append((j, code))
    for i, co in co_idx:
        for j, po in po_idx:
            v = (get(f'm_{i}_{j}') or '').strip()
            if v in ('1', '2', '3'):
                mp.setdefault(co, {})[po] = int(v)
    return {'cos': cos, 'pos': pos, 'map': mp}, problems


def checked_by(db, c, st):
    """{CO: [what checks it]}: the teacher's "assessed in", rubric criteria tagged with the CO, quizzes tagged with it."""
    from .models import Quiz, Task
    out = {x['code']: ([x['assessed']] if x.get('assessed') else []) for x in st['cos']}
    for t in db.scalars(select(Task).where(Task.course_id == c.id, Task.active.is_(True)).order_by(Task.week, Task.id)):
        tagged = {co for cr in (t.rubric_data or {}).get('criteria') or [] for co in cr.get('cos') or []}
        for co in tagged & set(out):
            out[co].append(f'{t.title} (rubric)')
    for q in db.scalars(select(Quiz).where(Quiz.course_id == c.id).order_by(Quiz.week, Quiz.id)):
        from .rubrics import parse_cos
        tagged = set((q.content or {}).get('cos') or []) | {co for x in (q.content or {}).get('questions') or [] if isinstance(x, dict)
                                                             for co in parse_cos(str(x.get('co') or ''))}
        for co in tagged & set(out):
            out[co].append(f'{q.title} (quiz)')
    return out
