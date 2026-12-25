"""Quiz authoring in the portal and quiz import (JSON v2, or the .xlsx question bank). Same engine (quizfmt) as the repo files.

In the editor every question is one form with plain-text fields:
  single / multiple   options: one per line, a * in front of each correct option
  true_false          answer: true or false
  matching            options: one pair per line "left => right"; a line "=> extra" adds a distractor
  ordering            options: the items, one per line, in the correct order
  short_answer        accepted: one accepted answer per line
  fill_blank          question with ___ per blank; accepted: one line per blank, alternatives separated by |
  open                rubric (and an optional sample answer)
"""
import io
import re

from . import quizfmt

BANK_COLS = ['id', 'type', 'question', 'options', 'answer', 'points', 'co', 'topic', 'explanation', 'rubric', 'partial_credit', 'figure_alt']
BANK_META = ['title', 'week', 'kind', 'set', 'time_limit_minutes', 'pass_mark']
BANK_EXAMPLES = [
    ['q01', 'single', 'Which change is safe to merge?', 'A diff nobody can explain | *A reviewed diff with passing tests | An agent-approved diff', '', 1, 'CO1',
     'Review', 'Someone must be able to explain every change.', '', '', ''],
    ['q02', 'multiple', 'Which are good review habits?', '*Read the diff | *Run the tests | Trust the agent', '', 2, '', '', 'Read and run; never trust blindly.', '', 'true', ''],
    ['q03', 'true_false', 'Passing tests prove a change is correct.', '', 'false', 1, '', '', 'Tests show only what they test.', '', '', ''],
    ['q04', 'matching', 'Match each tool to its use.', 'git => version control | pytest => testing | => deployment', '', 2, '', '', '', '', '', ''],
    ['q05', 'ordering', 'Put the steps in order.', 'Write a failing test | Make it pass | Refactor', '', 1, '', '', 'Red, green, refactor.', '', '', ''],
    ['q06', 'short_answer', 'What does CI stand for?', '', 'continuous integration | CI', 1, '', '', '', '', '', ''],
    ['q07', 'fill_blank', 'A ___ request asks a teammate to review a ___.', '', 'pull | merge ; change | diff', 2, '', '', '', '', '', ''],
    ['q08', 'open', 'When would you not use an AI agent? Give one example.', '', '', 3, '', '', '', 'Names a real risk (privacy, safety, unclear ownership) and explains it.', '', ''],
]
BANK_README = [
    'Question bank template (Orangebd LMS). One quiz per workbook.',
    'Quiz sheet: title, week (1-52), kind (graded or practice), set (practice: 1, 2 or 3), time_limit_minutes, pass_mark.',
    'Questions sheet: one question per row. type is one of: ' + ', '.join(quizfmt.TYPES) + '.',
    '  single / multiple: options separated by |, a * in front of each correct option.',
    '  true_false: answer true or false.',
    '  matching: options "left => right" separated by |; "=> extra" adds a distractor.',
    '  ordering: options in the correct order, separated by |.',
    '  short_answer: answer = accepted answers separated by |.',
    '  fill_blank: ___ in the question for each blank; answer = one group per blank separated by ;, alternatives by |.',
    '  open: rubric for the marker.',
    'Figures: add them on the question in the portal after the import (upload the image and its alt text).',
    'Delete the example rows. Upload on Teacher > Quizzes > Import; you see every problem before anything is saved.',
]


def _lines(text, sep='\n'):
    return [x.strip() for x in (text or '').split(sep) if x.strip()]


def question_from_form(form, qid):
    """Build one question dict from the editor's fields. Returns (question, errors)."""
    t = (form.get('type') or 'single').strip()
    q = {'id': qid, 'type': t, 'question': (form.get('question') or '').strip()}
    for k in ('co', 'topic', 'explanation'):
        v = (form.get(k) or '').strip()
        if v:
            q[k] = v
    try:
        p = float(form.get('points') or 1)
        q['points'] = int(p) if p.is_integer() else p
    except ValueError:
        q['points'] = 0
    if form.get('partial_credit') in ('1', 'on', 'true'):
        q['partial_credit'] = True
    opts = form.get('options') or ''
    if t in ('single', 'multiple'):
        lines = _lines(opts)
        q['options'] = [x.lstrip('*').strip() for x in lines]
        right = [i for i, x in enumerate(lines) if x.startswith('*')]
        q['answer'] = (right[0] if len(right) == 1 else -1) if t == 'single' else right
    elif t == 'true_false':
        q['answer'] = (form.get('answer') or '').strip().lower() in ('true', 't', 'yes', '1')
    elif t == 'matching':
        pairs, extra = [], []
        for line in _lines(opts):
            left, _, right = line.partition('=>')
            if left.strip() and right.strip():
                pairs.append([left.strip(), right.strip()])
            elif right.strip():
                extra.append(right.strip())
        q['pairs'] = pairs
        if extra:
            q['distractors'] = extra
    elif t == 'ordering':
        q['items'] = _lines(opts)
    elif t == 'short_answer':
        q['accepted'] = _lines(form.get('accepted') or '')
    elif t == 'fill_blank':
        q['blanks'] = [[a.strip() for a in line.split('|') if a.strip()] for line in _lines(form.get('accepted') or '')]
    elif t == 'open':
        if (form.get('rubric') or '').strip():
            q['rubric'] = form['rubric'].strip()
        if (form.get('sample_answer') or '').strip():
            q['sample_answer'] = form['sample_answer'].strip()
    fig = form.get('figure_src')
    if fig:
        q['figure'] = {'src': fig, 'alt': (form.get('figure_alt') or '').strip()}
    errors, _ = quizfmt.validate_question(q)
    if t == 'single' and q.get('answer') == -1:
        errors = ['mark exactly one option with * as the correct one'] + [e for e in errors if 'answer' not in e]
    return q, errors


def form_from_question(q):
    """The editor's fields for an existing question."""
    t = quizfmt.qtype(q)
    f = {'type': t, 'question': q.get('question', ''), 'points': q.get('points', 1), 'co': q.get('co', ''), 'topic': q.get('topic', ''),
         'explanation': q.get('explanation', ''), 'partial_credit': q.get('partial_credit', False), 'options': '', 'accepted': '',
         'answer': '', 'rubric': q.get('rubric', ''), 'sample_answer': q.get('sample_answer', ''),
         'figure_src': (q.get('figure') or {}).get('src', ''), 'figure_alt': (q.get('figure') or {}).get('alt', '')}
    if t in ('single', 'multiple'):
        right = {q.get('answer')} if t == 'single' else set(q.get('answer') or [])
        f['options'] = '\n'.join(('*' if i in right else '') + o for i, o in enumerate(q.get('options') or []))
    elif t == 'true_false':
        f['answer'] = 'true' if q.get('answer') else 'false'
    elif t == 'matching':
        f['options'] = '\n'.join([f'{a} => {b}' for a, b in q.get('pairs') or []] + [f'=> {d}' for d in q.get('distractors') or []])
    elif t == 'ordering':
        f['options'] = '\n'.join(q.get('items') or [])
    elif t == 'short_answer':
        f['accepted'] = '\n'.join(q.get('accepted') or [])
    elif t == 'fill_blank':
        f['accepted'] = '\n'.join(' | '.join(b) for b in q.get('blanks') or [])
    return f


def next_id(content):
    used = {q.get('id') for q in content.get('questions', [])}
    n = len(used) + 1
    while f'q{n:02d}' in used:
        n += 1
    return f'q{n:02d}'


# ---------------- the .xlsx question bank ----------------

def bank_template():
    from openpyxl import Workbook
    from openpyxl.styles import Font
    wb = Workbook()
    ws = wb.active
    ws.title = 'README'
    for line in BANK_README:
        ws.append([line])
    ws.column_dimensions['A'].width = 120
    m = wb.create_sheet('Quiz')
    m.append(['field', 'value'])
    for row in (['title', 'Week 3 practice set 1'], ['week', 3], ['kind', 'practice'], ['set', 1], ['time_limit_minutes', 15], ['pass_mark', 60]):
        m.append(row)
    qs = wb.create_sheet('Questions')
    qs.append(BANK_COLS)
    for r in BANK_EXAMPLES:
        qs.append(r)
    for sh in (m, qs):
        for c in sh[1]:
            c.font = Font(bold=True)
    for i, w in enumerate([6, 13, 50, 60, 28, 7, 6, 14, 40, 40, 13, 20]):
        qs.column_dimensions[chr(65 + i)].width = w
    buf = io.BytesIO()
    from .exports import safe_workbook
    safe_workbook(wb)
    wb.save(buf)
    return buf.getvalue()


def _s(v):
    if v is None:
        return ''
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def quiz_from_bank(raw):
    """Read the .xlsx question bank into a quiz dict. Returns (quiz, errors by row)."""
    from openpyxl import load_workbook
    try:
        wb = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    except Exception:
        return None, ['this is not a readable .xlsx file']
    names = {ws.title.strip().lower(): ws for ws in wb.worksheets}
    if 'questions' not in names:
        return None, ['the workbook needs a sheet named Questions']
    quiz = {'format': 2, 'questions': []}
    if 'quiz' in names:
        for row in names['quiz'].iter_rows(min_row=2, values_only=True):
            if row and row[0] and _s(row[0]).lower() in BANK_META:
                k, v = _s(row[0]).lower(), _s(row[1] if len(row) > 1 else '')
                if v:
                    quiz[k] = int(v) if k in ('week', 'set', 'time_limit_minutes', 'pass_mark') and v.isdigit() else v
    it = names['questions'].iter_rows(values_only=True)
    header = [_s(h).lower() for h in (next(it, None) or [])]
    if 'question' not in header or 'type' not in header:
        return None, ['the Questions sheet needs at least the columns type and question']
    errors = []
    for n, row in enumerate(it, start=2):
        r = {header[i]: _s(v) for i, v in enumerate(row) if i < len(header) and header[i]}
        if not any(r.values()):
            continue
        t = (r.get('type') or 'single').lower()
        form = {'type': t, 'question': r.get('question', ''), 'points': r.get('points') or '1', 'co': r.get('co', ''),
                'topic': r.get('topic', ''), 'explanation': r.get('explanation', ''), 'rubric': r.get('rubric', ''),
                'partial_credit': 'true' if r.get('partial_credit', '').lower() in ('true', 'yes', '1') else ''}
        opts, ans = r.get('options', ''), r.get('answer', '')
        if t in ('single', 'multiple', 'matching', 'ordering'):
            form['options'] = '\n'.join(_lines(opts, '|'))
            if t in ('single', 'multiple') and ans and '*' not in opts:      # answer given as numbers (1-based) instead of *
                idx = {int(x) - 1 for x in re.findall(r'\d+', ans)}
                form['options'] = '\n'.join(('*' if i in idx else '') + o for i, o in enumerate(_lines(opts, '|')))
        elif t == 'true_false':
            form['answer'] = ans
        elif t == 'short_answer':
            form['accepted'] = '\n'.join(_lines(ans, '|'))
        elif t == 'fill_blank':
            form['accepted'] = '\n'.join(_lines(ans, ';'))
        qid = r.get('id') or f'q{len(quiz["questions"]) + 1:02d}'
        q, errs = question_from_form(form, qid)
        errors += [f'row {n} ({qid}): {e}' for e in errs]
        quiz['questions'].append(q)
    return quiz, errors
