"""2.12.4 (Q-2): structured rubrics: criteria x levels (2-5 levels, each with points, a label and a description), optional
course-outcome tags per criterion (CO1, CO2 ...), three starter templates, and a converter from the old text rubric.

A rubric lives on the task (tasks.rubric_data). When a submission is marked with it, the submission keeps a copy of the
rubric it was marked with and the level chosen per criterion (submissions.rubric_marks). So changing the rubric later never
changes a mark already given: the editor warns how many submissions keep the earlier version."""
import hashlib
import json
import re

MAX_CRITERIA = 10
MAX_LEVELS = 5
LEVEL_SLOTS = 5

STARTERS = {
    'report': ('Written report', [
        ('Problem and purpose', ['Excellent', 'Good', 'Developing', 'Missing'], [4, 3, 2, 0],
         ['States the problem precisely, with who it affects and why it matters.', 'States the problem; some detail missing.',
          'The problem is vague or mixed with the solution.', 'No problem statement.']),
        ('Evidence', ['Excellent', 'Good', 'Developing', 'Missing'], [3, 2, 1, 0],
         ['Several sources (interviews, data), each linked to a claim.', 'Some evidence, not always linked to claims.',
          'Claims mostly without evidence.', 'No evidence.']),
        ('Structure and clarity', ['Excellent', 'Good', 'Developing', 'Poor'], [2, 1.5, 1, 0],
         ['Easy to follow; headings, short paragraphs, plain words.', 'Mostly clear.', 'Hard to follow in places.', 'Hard to follow.']),
        ('AI use disclosed', ['Complete', 'Partial', 'Missing'], [1, 0.5, 0],
         ['Every AI use is listed with what was checked.', 'Some uses listed.', 'Not disclosed.'])]),
    'project': ('Software project / code', [
        ('Works as specified', ['Excellent', 'Good', 'Developing', 'Not working'], [4, 3, 2, 0],
         ['All required features work; edge cases handled.', 'Main features work.', 'Some features work.', 'Does not run.']),
        ('Code quality', ['Excellent', 'Good', 'Developing', 'Poor'], [3, 2, 1, 0],
         ['Readable, small functions, clear names, no duplication.', 'Mostly readable.', 'Hard to read in places.', 'Hard to read.']),
        ('Tests', ['Excellent', 'Good', 'Developing', 'None'], [2, 1.5, 1, 0],
         ['Meaningful tests for the main paths and an edge case.', 'Tests for the main paths.', 'A few tests.', 'No tests.']),
        ('Documentation', ['Complete', 'Partial', 'Missing'], [1, 0.5, 0],
         ['README: how to run, test and what was decided.', 'Some instructions.', 'No README.'])]),
    'presentation': ('Presentation / demo', [
        ('Content', ['Excellent', 'Good', 'Developing', 'Weak'], [4, 3, 2, 1],
         ['Clear message, right level of detail, answers "so what?".', 'Clear message.', 'Message unclear in places.', 'No clear message.']),
        ('Demo', ['Excellent', 'Good', 'Developing', 'No demo'], [3, 2, 1, 0],
         ['Live, works, shows the key flow.', 'Works with small issues.', 'Partly works.', 'No demo.']),
        ('Delivery and time', ['Excellent', 'Good', 'Developing'], [2, 1, 0],
         ['Audible, eye contact, within time.', 'Mostly within time.', 'Over time or hard to hear.']),
        ('Questions', ['Excellent', 'Good', 'Weak'], [1, 0.5, 0],
         ['Answers directly and honestly.', 'Answers most questions.', 'Cannot answer.'])]),
}

CO_RE = re.compile(r'\bCO\s*(\d{1,2})\b', re.I)


def starter(key):
    name, rows = STARTERS[key]
    return {'criteria': [{'id': f'c{i + 1}', 'name': n, 'cos': [], 'levels': [{'points': float(p), 'label': lab, 'desc': d}
                                                                              for lab, p, d in zip(labels, pts, descs)]}
                         for i, (n, labels, pts, descs) in enumerate(rows)]}


def parse_cos(text):
    return sorted({f'CO{int(m)}' for m in CO_RE.findall(text or '')}, key=lambda x: int(x[2:]))


def from_form(get):
    """Read the editor form (c{i}_name, c{i}_cos, c{i}_l{j}_points/_label/_desc). Returns (rubric, errors)."""
    crit, errors = [], []
    for i in range(1, MAX_CRITERIA + 1):
        name = (get(f'c{i}_name') or '').strip()[:120]
        levels = []
        for j in range(1, LEVEL_SLOTS + 1):
            pts, lab, desc = (get(f'c{i}_l{j}_points') or '').strip(), (get(f'c{i}_l{j}_label') or '').strip()[:60], (get(f'c{i}_l{j}_desc') or '').strip()[:400]
            if not (pts or lab or desc):
                continue
            try:
                p = float(pts)
                if p < 0 or p > 1000:
                    raise ValueError
            except ValueError:
                errors.append(f'Criterion {i}, level {j}: points must be a number of 0 or more.')
                continue
            levels.append({'points': p, 'label': lab or f'Level {j}', 'desc': desc})
        if not name and not levels:
            continue
        if not name:
            errors.append(f'Criterion {i} needs a name.')
        if not 2 <= len(levels) <= MAX_LEVELS:
            errors.append(f'Criterion "{name or i}" needs 2 to 5 levels.')
        levels.sort(key=lambda lv: -lv['points'])
        crit.append({'id': f'c{len(crit) + 1}', 'name': name, 'cos': parse_cos(get(f'c{i}_cos')), 'levels': levels})
    if not crit:
        errors.append('Add at least one criterion.')
    return {'criteria': crit}, errors


ROW = re.compile(r'^\|\s*([^|]+?)\s*\|\s*(\d+(?:\.\d+)?)\s*\|\s*([^|]*?)\s*\|?\s*$')
BULLET = re.compile(r'^[-*•]?\s*(.+?)\s*\((\d+(?:\.\d+)?)(?:\s*(?:marks?|points?|pts))?\)\s*[.:]?\s*(.*)$', re.I)


def from_text(text):
    """Convert an old text rubric ("| criterion | points | descriptor |" rows or "- criterion (points)" lines) into
    criteria with three levels: full, half, none. The teacher reviews it before saving."""
    crit = []
    for line in (text or '').splitlines():
        line = line.strip()
        m = ROW.match(line)
        if m and set(m.group(1)) <= set('-: '):
            continue
        m = m or BULLET.match(line)
        if not m:
            continue
        name, pts, desc = m.group(1).strip()[:120], float(m.group(2)), (m.group(3) or '').strip()[:400]
        crit.append({'id': f'c{len(crit) + 1}', 'name': name, 'cos': parse_cos(name + ' ' + desc), 'levels': [
            {'points': pts, 'label': 'Full', 'desc': desc or 'Meets this criterion fully.'},
            {'points': round(pts / 2, 2), 'label': 'Partly', 'desc': 'Meets it in part.'},
            {'points': 0.0, 'label': 'Not yet', 'desc': 'Missing or not met.'}]})
        if len(crit) >= MAX_CRITERIA:
            break
    return {'criteria': crit}


def max_raw(rub):
    return sum(max((lv['points'] for lv in c['levels']), default=0) for c in (rub or {}).get('criteria', []))


def version(rub):
    return hashlib.sha256(json.dumps(rub or {}, sort_keys=True).encode()).hexdigest()[:12]


def score(rub, picks, max_points):
    """(raw, raw_max, mark scaled to the assignment's maximum, complete?). picks: {criterion id: level index}."""
    raw, full, done = 0.0, max_raw(rub), True
    for c in rub.get('criteria', []):
        i = picks.get(c['id'])
        if i is None or not 0 <= i < len(c['levels']):
            done = False
            continue
        raw += c['levels'][i]['points']
    mark = round(raw / full * float(max_points), 2) if full else 0.0
    return raw, full, mark, done


def picks_from(get, rub):
    out = {}
    for c in rub.get('criteria', []):
        v = get(f'pick_{c["id"]}')
        if v not in (None, '') and str(v).isdigit() and int(v) < len(c['levels']):
            out[c['id']] = int(v)
    return out


def marked_with_other_version(db, task):
    """How many submissions of this task were marked with a different version of the rubric (they keep their scores)."""
    from sqlalchemy import select
    from .models import Submission
    v = version(task.rubric_data)
    n = 0
    for rm in db.scalars(select(Submission.rubric_marks).where(Submission.task_id == task.id, Submission.rubric_marks.is_not(None))):
        if rm and rm.get('version') != v:
            n += 1
    return n


def marked_count(db, task):
    from sqlalchemy import func, select
    from .models import Submission
    return db.scalar(select(func.count()).select_from(Submission).where(Submission.task_id == task.id, Submission.rubric_marks.is_not(None))) or 0
