"""2.16.0: the rest of a course in the setup workbook, so a new course can be designed A to Z from one file.

Sheets (next to Course, Weeks, Outcomes, Assessment and About in app/routes/courseplan.py; 2.16.1 reads Outcomes, Programme
outcomes and CO-PO matrix here into the structured outcomes, app/copo.py):
  Assignments   one row per assignment (Key, title, week, weighting, release and due time, marks, individual or team,
                file or text, late work, peer review yes/no, instructions)
  Rubric        one row per level of a criterion of an assignment (by the assignment's Key)
  Peer review   one row per feedback window (kind, week, opens, closes, anonymous, rating items, written questions), optionally
                for an assignment (Key)
  Materials     one row per web link of a week (files are added in the LMS)
  Announcement  the first announcement of the course

Rows are matched to what the course has (assignments and windows by title, materials by week and address, the announcement by
title): a new row is created, a changed row is updated, an unchanged row is left alone, so uploading the same file again changes
nothing. A row taken out of the file is not deleted: close it in the LMS. Nothing about students, submissions or marks is read
or written here.
"""
import re
from datetime import datetime, time, timedelta

from sqlalchemy import select

ASSIGN_COLS = ['Key', 'Title', 'Week', 'Counts towards (Assessment key)', 'Students see it from (YYYY-MM-DD HH:MM)',
               'Due (YYYY-MM-DD HH:MM)', 'Out of (marks)', 'Work (Individual/Team)', 'Submission (File/Text)',
               'Late work (Accept/Penalty/Per day/Block)', 'Late penalty % (flat or per day)', 'Peer review (Yes/No)', 'Instructions',
               'Late: days accepted (Per day)']
RUBRIC_COLS = ['Assignment key', 'Criterion', 'Course outcomes (CO1, CO2)', 'Level', 'Points', 'What this level looks like']
PEER_COLS = ['Title', 'Kind (peer/team/self/course)', 'Week', 'Opens (YYYY-MM-DD HH:MM)', 'Closes (YYYY-MM-DD HH:MM)',
             'Anonymous (Yes/No)', 'For assignment key', 'Rating items (one per line)', 'Written questions (one per line)']
MAT_COLS = ['Week', 'Title', 'Web address (https://...)', 'Required (Yes/No)']
ANN_COLS = ['Title', 'Message']
README = [
    'Assignments: one row per assignment. Key is a short name used only inside this file (A1, A2 ...) to link a rubric or a peer '
    'review. "Counts towards" is a key of the Assessment sheet. Dates in course time; empty "Students see it from" means at once.',
    'Rubric: one row per level of each criterion (2 to 5 levels, at most 10 criteria), by the assignment\'s Key.',
    'Peer review: one row per feedback window. "Peer review: Yes" on an assignment without its own row here gets a standard '
    'window from the due date for 7 days.',
    'Materials: web links per week (files are added in the LMS, Learning materials).',
    'Announcement: the first announcement students see (posted once; email it later from Announcements).',
    'Rows are matched to what the course already has, so uploading the same file again changes nothing. A row taken out of the '
    'file is not deleted: close or hide it in the LMS.',
]
DEFAULT_DIMS = ['Contribution to the work', 'Communication', 'Reliability']
DEFAULT_PROMPTS = ['What did this teammate do well?', 'What could they do better next time?']
YES = ('yes', 'y', 'true', '1', 'হ্যাঁ')


def _tz():
    from .web import tz
    return tz()


def fmt(dt):
    return dt.astimezone(_tz()).strftime('%Y-%m-%d %H:%M') if dt else ''


def when(v, end_of_day=False):
    """A cell -> ISO text in course time, '' for empty; ValueError when it is not a date."""
    if v in (None, ''):
        return ''
    if isinstance(v, datetime):
        d = v
    elif hasattr(v, 'isoformat') and not isinstance(v, str):
        d = datetime.combine(v, time(23, 59) if end_of_day else time(0, 0))
    else:
        s = str(v).strip().replace('T', ' ')
        if re.fullmatch(r'\d{4}-\d{2}-\d{2}', s):
            s += ' 23:59' if end_of_day else ' 00:00'
        d = datetime.strptime(s[:16], '%Y-%m-%d %H:%M')
    if d.tzinfo is None:
        d = d.replace(tzinfo=_tz())
    return d.astimezone(_tz()).replace(second=0, microsecond=0).isoformat()


def _dt(iso):
    return datetime.fromisoformat(iso) if iso else None


def _same(a, b):
    return (a is None and b is None) or (a is not None and b is not None and abs((a - b).total_seconds()) < 60)


def _txt(v):
    from .routes.courseplan import _cell
    return _cell(v)


def _lines(items):
    return '\n'.join(x['label'] for x in items or [])


def peer_links(c):
    return {int(k): int(v) for k, v in ((c.settings or {}).get('peer_links') or {}).items()}


# ---------------------------------------------------------------- export (the template filled with the course's data)
def export(db, c, wb, style):
    from .models import Announcement, CourseResource, PeerForm, Task
    tasks = list(db.scalars(select(Task).where(Task.course_id == c.id, Task.active.is_(True), Task.target == 'all')
                            .order_by(Task.week.is_(None), Task.week, Task.id)))
    keys = {t.id: f'A{i}' for i, t in enumerate(tasks, 1)}
    forms = list(db.scalars(select(PeerForm).where(PeerForm.course_id == c.id, PeerForm.active.is_(True)).order_by(PeerForm.id)))
    links = peer_links(c)
    with_peer = set(links.values())
    ws = wb.create_sheet('Assignments')
    ws.append(ASSIGN_COLS)
    for t in tasks:
        ws.append([keys[t.id], t.title, t.week or '', t.category, fmt(t.opens_at), fmt(t.due_at), t.max_points,
                   'Team' if t.work == 'team' else 'Individual', 'File' if t.allow_files else 'Text',
                   {'allow': 'Accept', 'penalty': 'Penalty', 'daily': 'Per day', 'block': 'Block'}[t.late_policy], t.late_penalty or 0,
                   'Yes' if t.id in with_peer else 'No', t.description or '', t.late_max_days if t.late_max_days is not None else ''])
    style(ws, [7, 34, 7, 16, 18, 18, 9, 12, 12, 14, 9, 10, 60])
    ws = wb.create_sheet('Rubric')
    ws.append(RUBRIC_COLS)
    for t in tasks:
        for cr in (t.rubric_data or {}).get('criteria') or []:
            for lv in sorted(cr['levels'], key=lambda x: -float(x['points'])):
                ws.append([keys[t.id], cr['name'], ', '.join(cr.get('cos') or []), lv['label'], lv['points'], lv.get('desc') or ''])
    style(ws, [10, 30, 14, 16, 8, 70])
    ws = wb.create_sheet('Peer review')
    ws.append(PEER_COLS)
    for f in forms:
        ws.append([f.title, f.kind, f.week or '', fmt(f.opens_at), fmt(f.closes_at), 'Yes' if f.anonymous else 'No',
                   keys.get(links.get(f.id), ''), _lines(f.dimensions), _lines(f.prompts)])
    style(ws, [32, 12, 7, 18, 18, 10, 12, 40, 40])
    ws = wb.create_sheet('Materials')
    ws.append(MAT_COLS)
    for r in db.scalars(select(CourseResource).where(CourseResource.course_id == c.id, CourseResource.active.is_(True),
                                                      CourseResource.kind != 'file').order_by(CourseResource.week, CourseResource.position)):
        ws.append([r.week, r.title, r.url, 'Yes' if r.required else 'No'])
    style(ws, [7, 40, 60, 10])
    ws = wb.create_sheet('Announcement')
    ws.append(ANN_COLS)
    first = db.scalar(select(Announcement).where(Announcement.course_id == c.id).order_by(Announcement.created_at, Announcement.id))
    if first:
        ws.append([first.title, first.body])
    style(ws, [40, 100])


# ---------------------------------------------------------------- parse
def parse(wb, out, problems, categories, n_units):
    """Adds 'assignments', 'peer', 'materials', 'announcement' to out (only for sheets present)."""
    from . import resources
    keys = {}
    _parse_copo(wb, out, problems)
    if 'Assignments' in wb.sheetnames:
        rows = []
        for r in wb['Assignments'].iter_rows(min_row=2, values_only=True):
            r = (list(r or []) + [None] * 14)[:14]
            if not r[1] and not r[0]:
                continue
            key, title = _txt(r[0]) or f'row{len(rows) + 2}', _txt(r[1])[:300]
            where = f'Assignments › {title or key}'
            if not title:
                problems.append(f'{where}: the title is missing.')
                continue
            try:
                week = int(float(r[2])) if _txt(r[2]) else None
                assert week is None or 1 <= week <= n_units
            except (ValueError, AssertionError):
                problems.append(f'{where}: the week must be 1 to {n_units}.')
                continue
            cat = (_txt(r[3]) or 'other').lower()
            if cat not in categories:
                problems.append(f'{where}: "{cat}" is not a key of the Assessment sheet ({", ".join(sorted(categories))}).')
                continue
            try:
                opens, due = when(r[4]), when(r[5], end_of_day=True)
            except ValueError:
                problems.append(f'{where}: dates must look like 2027-02-14 23:59.')
                continue
            if opens and due and opens > due:
                problems.append(f'{where}: students would see it only after it is due.')
                continue
            try:
                pts = float(r[6] if r[6] not in (None, '') else 10)
                pen = int(float(r[10] or 0))
                assert 0 <= pts <= 1000 and 0 <= pen <= 100
            except (ValueError, AssertionError):
                problems.append(f'{where}: marks must be 0 to 1000 and the late penalty 0 to 100.')
                continue
            late = {'accept': 'allow', 'allow': 'allow', 'penalty': 'penalty', 'per day': 'daily', 'daily': 'daily', 'block': 'block'}.get(
                _txt(r[9]).lower() or 'accept')
            if late is None:
                problems.append(f'{where}: late work must be Accept, Penalty, Per day or Block.')
                continue
            try:
                max_days = int(float(r[13])) if late == 'daily' and _txt(r[13]) else None
                assert max_days is None or 0 <= max_days <= 60
            except (ValueError, AssertionError):
                problems.append(f'{where}: the days accepted must be 0 to 60.')
                continue
            if key in keys:
                problems.append(f'{where}: the key {key} is used twice.')
                continue
            keys[key] = title
            rows.append({'key': key, 'title': title, 'week': week, 'category': cat, 'opens': opens, 'due': due, 'points': pts,
                         'work': 'team' if _txt(r[7]).lower().startswith('team') else 'individual',
                         'files': not _txt(r[8]).lower().startswith('text'), 'late': late, 'penalty': pen,
                         'peer': _txt(r[11]).lower() in YES, 'description': _txt(r[12])[:20000], 'rubric': None, 'max_days': max_days})
        out['assignments'] = rows
    if 'Rubric' in wb.sheetnames:
        by_key = {a['key']: a for a in out.get('assignments') or []}
        crits = {}
        for r in wb['Rubric'].iter_rows(min_row=2, values_only=True):
            r = (list(r or []) + [None] * 6)[:6]
            if not r[0] and not r[1]:
                continue
            key, name = _txt(r[0]), _txt(r[1])[:200]
            if key not in by_key:
                problems.append(f'Rubric: "{key}" is not a Key on the Assignments sheet.')
                continue
            try:
                pts = float(r[4])
            except (TypeError, ValueError):
                problems.append(f'Rubric › {key} › {name}: points must be a number.')
                continue
            crits.setdefault(key, {}).setdefault(name, {'cos': _txt(r[2]), 'levels': []})['levels'].append(
                {'points': pts, 'label': _txt(r[3])[:60] or 'Level', 'desc': _txt(r[5])[:500]})
        from .rubrics import MAX_CRITERIA, MAX_LEVELS, parse_cos
        for key, cs in crits.items():
            if len(cs) > MAX_CRITERIA:
                problems.append(f'Rubric › {key}: at most {MAX_CRITERIA} criteria.')
                continue
            out_c = []
            for i, (name, d) in enumerate(cs.items(), 1):
                if not 2 <= len(d['levels']) <= MAX_LEVELS:
                    problems.append(f'Rubric › {key} › {name}: 2 to {MAX_LEVELS} levels.')
                out_c.append({'id': f'c{i}', 'name': name, 'cos': parse_cos(d['cos']),
                              'levels': sorted(d['levels'], key=lambda x: -x['points'])})
            by_key[key]['rubric'] = {'criteria': out_c}
    if 'Peer review' in wb.sheetnames:
        forms = []
        for r in wb['Peer review'].iter_rows(min_row=2, values_only=True):
            r = (list(r or []) + [None] * 9)[:9]
            if not r[0]:
                continue
            title, where = _txt(r[0])[:200], f'Peer review › {_txt(r[0])}'
            kind = (_txt(r[1]) or 'peer').lower()
            if kind not in ('peer', 'team', 'self', 'course'):
                problems.append(f'{where}: the kind must be peer, team, self or course.')
                continue
            try:
                week = int(float(r[2])) if _txt(r[2]) else None
                opens, closes = when(r[3]), when(r[4], end_of_day=True)
            except ValueError:
                problems.append(f'{where}: the week must be a number and dates look like 2027-02-14 23:59.')
                continue
            if opens and closes and opens >= closes:
                problems.append(f'{where}: it closes before it opens.')
                continue
            akey = _txt(r[6])
            if akey and akey not in keys:
                problems.append(f'{where}: "{akey}" is not a Key on the Assignments sheet.')
                continue
            dims, prompts = _txt(r[7]) or '\n'.join(DEFAULT_DIMS), _txt(r[8])
            forms.append({'title': title, 'kind': kind, 'week': week, 'opens': opens, 'closes': closes,
                          'anonymous': _txt(r[5]).lower() in YES or not _txt(r[5]), 'for': akey, 'dims': dims, 'prompts': prompts})
        out['peer'] = forms
    if out.get('assignments') is not None:            # "Peer review: Yes" without its own row: the standard window
        named = {f['for'] for f in out.get('peer') or [] if f['for']}
        for a in out['assignments']:
            if a['peer'] and a['key'] not in named:
                due = _dt(a['due'])
                out.setdefault('peer', []).append({
                    'title': f'Peer review: {a["title"]}'[:200], 'kind': 'peer', 'week': a['week'], 'opens': a['due'],
                    'closes': (due + timedelta(days=7)).isoformat() if due else '', 'anonymous': True, 'for': a['key'],
                    'dims': '\n'.join(DEFAULT_DIMS), 'prompts': '\n'.join(DEFAULT_PROMPTS)})
    if 'Materials' in wb.sheetnames:
        mats = []
        for r in wb['Materials'].iter_rows(min_row=2, values_only=True):
            r = (list(r or []) + [None] * 4)[:4]
            if not r[2] and not r[1]:
                continue
            title, url = _txt(r[1])[:200], _txt(r[2])
            try:
                week = int(float(r[0]))
                assert 1 <= week <= n_units
                kind = resources.link_kind(url)
            except (TypeError, ValueError, AssertionError) as e:
                problems.append(f'Materials › {title or url}: {e if isinstance(e, ValueError) and "https" in str(e) else f"the week must be 1 to {n_units}"}.')
                continue
            mats.append({'week': week, 'title': title or url[:200], 'url': url, 'kind': kind, 'required': _txt(r[3]).lower() in YES})
        out['materials'] = mats
    if 'Announcement' in wb.sheetnames:
        rows = [(_txt(r[0])[:200], _txt(r[1])[:10000]) for r in wb['Announcement'].iter_rows(min_row=2, values_only=True) if r and r[0]]
        if rows:
            out['announcement'] = {'title': rows[0][0], 'body': rows[0][1]}
            if not rows[0][1]:
                problems.append('Announcement: the message is empty.')
    return out


def _parse_copo(wb, out, problems):
    """2.16.1: Outcomes (+ Programme outcomes, + CO-PO matrix) -> out['copo'], and the texts the LMS reads."""
    from . import copo
    if 'Outcomes' not in wb.sheetnames:
        return
    cos, from_col = [], {}
    for r in wb['Outcomes'].iter_rows(min_row=2, values_only=True):
        r = (list(r or []) + [None] * 4)[:4]
        code = _txt(r[0]).upper()
        if not code:
            continue
        if not re.fullmatch(r'CO\d{1,2}', code):
            problems.append(f'Outcomes: "{code}" is not a course outcome code (CO1, CO2 ...).')
            continue
        cos.append({'code': code, 'text': _txt(r[1])[:500], 'assessed': _txt(r[3])[:200]})
        for m in re.finditer(r'([A-Z]{1,4}\d{1,2})(?:\s*\((\d)\))?', _txt(r[2]).upper()):
            from_col.setdefault(code, {})[m.group(1)] = int(m.group(2)) if m.group(2) in ('1', '2', '3') else 2
    names = dict(copo.STANDARD_POS)
    pos = []
    if 'Programme outcomes' in wb.sheetnames:
        for r in wb['Programme outcomes'].iter_rows(min_row=2, values_only=True):
            r = (list(r or []) + [None] * 2)[:2]
            code = _txt(r[0]).upper()
            if not code:
                continue
            if not copo.CODE.fullmatch(code):
                problems.append(f'Programme outcomes: "{code}" is not a code like PO1.')
                continue
            pos.append({'code': code, 'text': _txt(r[1])[:200]})
    mp = {}
    if 'CO-PO matrix' in wb.sheetnames:
        rows = list(wb['CO-PO matrix'].iter_rows(values_only=True))
        head = [_txt(h).upper() for h in (rows[0] if rows else [])][1:]
        known = {p['code'] for p in pos}
        for r in rows[1:]:
            co = _txt(r[0]).upper() if r else ''
            if not co:
                continue
            for po, v in zip(head, list(r[1:])):
                v = _txt(v)
                if not v or not po:
                    continue
                if v not in ('1', '2', '3'):
                    problems.append(f'CO-PO matrix › {co} × {po}: use 1, 2 or 3 (or leave it empty).')
                    continue
                mp.setdefault(co, {})[po] = int(v)
                if po not in known:
                    pos.append({'code': po, 'text': names.get(po, '')})
                    known.add(po)
    else:
        mp = from_col
        known = {p['code'] for p in pos}
        for row in from_col.values():
            for po in row:
                if po not in known:
                    pos.append({'code': po, 'text': names.get(po, '')})
                    known.add(po)
    codes = {x['code'] for x in cos}
    for co in list(mp):
        if co not in codes:
            problems.append(f'CO-PO matrix: {co} is not on the Outcomes sheet.')
            mp.pop(co)
    st = {'cos': cos, 'pos': pos, 'map': mp}
    out['copo'] = st
    out['outcomes'], out['co_po'] = copo.texts(st)


# ---------------------------------------------------------------- compare and apply
def _task_changes(t, a):
    from .web import tz  # noqa: F401
    ch = []
    if (t.week or None) != a['week']:
        ch.append('week')
    if t.category != a['category']:
        ch.append('weighting')
    if not _same(t.opens_at, _dt(a['opens'])):
        ch.append('release')
    if not _same(t.due_at, _dt(a['due'])):
        ch.append('due')
    if float(t.max_points) != float(a['points']):
        ch.append('marks')
    if (t.work or 'individual') != a['work'] or bool(t.allow_files) != a['files']:
        ch.append('work')
    if t.late_policy != a['late'] or (a['late'] in ('penalty', 'daily') and (t.late_penalty or 0) != a['penalty']) \
            or (a['late'] == 'daily' and t.late_max_days != a.get('max_days')):
        ch.append('late work')
    if (t.description or '') != a['description']:
        ch.append('instructions')
    if a['rubric'] is not None and _rub(t.rubric_data) != _rub(a['rubric']):
        ch.append('rubric')
    return ch


def _rub(r):
    return [(c['name'], tuple(c.get('cos') or []), tuple((float(l['points']), l['label'], l.get('desc') or '') for l in
                                                         sorted(c['levels'], key=lambda x: -float(x['points']))))
            for c in (r or {}).get('criteria') or []]


def _form_changes(f, p):
    from . import peer
    ch = []
    if f.kind != p['kind'] or (f.week or None) != p['week'] or bool(f.anonymous) != p['anonymous']:
        ch.append('settings')
    if not _same(f.opens_at, _dt(p['opens'])) or not _same(f.closes_at, _dt(p['closes'])):
        ch.append('window')
    if _lines(f.dimensions) != _lines(peer.lines_to_items(p['dims'])) or _lines(f.prompts) != _lines(peer.lines_to_items(p['prompts'])):
        ch.append('questions')
    return ch


def plan(db, c, ch):
    """{'tasks': [(row, task or None, changes)], 'forms': [...], 'materials': [(row, res or None, changes)], 'announcement': (row, ann, changed)}"""
    from .models import Announcement, CourseResource, PeerForm, Task
    out = {}
    if ch.get('assignments') is not None:
        by_title = {t.title.lower(): t for t in db.scalars(select(Task).where(Task.course_id == c.id, Task.active.is_(True)))}
        out['tasks'] = [(a, by_title.get(a['title'].lower()), _task_changes(by_title[a['title'].lower()], a) if a['title'].lower() in by_title else [])
                        for a in ch['assignments']]
    if ch.get('peer') is not None:
        by_title = {f.title.lower(): f for f in db.scalars(select(PeerForm).where(PeerForm.course_id == c.id, PeerForm.active.is_(True)))}
        out['forms'] = [(p, by_title.get(p['title'].lower()), _form_changes(by_title[p['title'].lower()], p) if p['title'].lower() in by_title else [])
                        for p in ch['peer']]
    if ch.get('materials') is not None:
        have = {(r.week, r.url): r for r in db.scalars(select(CourseResource).where(CourseResource.course_id == c.id, CourseResource.active.is_(True),
                                                                                    CourseResource.kind != 'file'))}
        out['materials'] = []
        for m in ch['materials']:
            r = have.get((m['week'], m['url']))
            out['materials'].append((m, r, [] if r is None else [x for x, ok in (('title', r.title == m['title']), ('required', bool(r.required) == m['required'])) if not ok]))
    if ch.get('announcement'):
        a = ch['announcement']
        ann = db.scalar(select(Announcement).where(Announcement.course_id == c.id, Announcement.title == a['title']))
        out['announcement'] = (a, ann, ann is not None and ann.body != a['body'])
    return out


def summary(db, c, ch):
    p, lines = plan(db, c, ch), []
    if ch.get('copo') is not None:
        from . import copo
        st = ch['copo']
        if copo.norm(st) != copo.norm(copo.get(db, c)):
            lines.append(f'Outcomes: {len(st["cos"])} course outcomes, {len(st["pos"])} programme outcomes, '
                         f'{sum(len(r) for r in st["map"].values())} links in the CO–PO matrix')
    for name, key in (('Assignments', 'tasks'), ('Peer review windows', 'forms'), ('Materials (links)', 'materials')):
        rows = p.get(key)
        if rows is None:
            continue
        new = [r[0].get('title') for r in rows if r[1] is None]
        changed = [f'{r[0].get("title")} ({", ".join(r[2])})' for r in rows if r[1] is not None and r[2]]
        if new or changed:
            lines.append(f'{name}: ' + '; '.join(x for x in (f'{len(new)} new ({", ".join(new[:8])}{" …" if len(new) > 8 else ""})' if new else '',
                                                               f'{len(changed)} changed: {", ".join(changed[:8])}' if changed else '') if x))
    if 'tasks' in p:
        rub = [r[0]['title'] for r in p['tasks'] if r[0]['rubric'] and (r[1] is None or 'rubric' in r[2])]
        if rub:
            lines.append(f'Rubrics for {len(rub)} assignment{"s" if len(rub) != 1 else ""}: {", ".join(rub[:8])}')
    if p.get('announcement'):
        a, ann, changed = p['announcement']
        if ann is None:
            lines.append(f'Announcement posted: "{a["title"]}" (no email; send it to the class from Announcements when students have joined)')
        elif changed:
            lines.append(f'Announcement "{a["title"]}": message changed')
    return lines


def apply(db, c, ch, user):
    """Create and update what plan() found. Returns the number of records created or changed."""
    from sqlalchemy.orm.attributes import flag_modified
    from . import peer
    from .models import Announcement, CourseResource, PeerForm, Task
    p, n, task_by_key = plan(db, c, ch), 0, {}
    if ch.get('copo') is not None:
        from . import copo
        if copo.norm(ch['copo']) != copo.norm(copo.get(db, c)):
            copo.save(db, c, ch['copo'], user)
            n += 1
    for a, t, changes in p.get('tasks') or []:
        if t is None:
            t = Task(course_id=c.id, title=a['title'], target='all', created_by=user.id)
            db.add(t)
        if t.id is None or changes:
            t.week, t.category, t.opens_at, t.due_at = a['week'], a['category'], _dt(a['opens']), _dt(a['due'])
            t.max_points, t.work, t.allow_files, t.late_policy = a['points'], a['work'], a['files'], a['late']
            t.late_penalty, t.description = a['penalty'] if a['late'] in ('penalty', 'daily') else 0, a['description']
            t.late_max_days = a.get('max_days') if a['late'] == 'daily' else None
            if a['rubric'] is not None:
                t.rubric_data = a['rubric']
            n += 1
        db.flush()
        task_by_key[a['key']] = t
    links = dict((c.settings or {}).get('peer_links') or {})
    for f_, f, changes in p.get('forms') or []:
        if f is None:
            f = PeerForm(course_id=c.id, title=f_['title'], created_by=user.id)
            db.add(f)
        if f.id is None or changes:
            f.kind, f.week, f.anonymous = f_['kind'], f_['week'], f_['anonymous']
            f.opens_at, f.closes_at = _dt(f_['opens']), _dt(f_['closes'])
            f.dimensions, f.prompts = peer.lines_to_items(f_['dims']), peer.lines_to_items(f_['prompts'])
            n += 1
        db.flush()
        if f_['for'] and f_['for'] in task_by_key and links.get(str(f.id)) != task_by_key[f_['for']].id:
            links[str(f.id)] = task_by_key[f_['for']].id
    if links != ((c.settings or {}).get('peer_links') or {}):
        c.settings = dict(c.settings or {}, peer_links=links)
        flag_modified(c, 'settings')
    for m, r, changes in p.get('materials') or []:
        if r is None:
            pos = len([x for x in p['materials'] if x[0]['week'] == m['week']])
            db.add(CourseResource(course_id=c.id, week=m['week'], kind=m['kind'], title=m['title'], url=m['url'], required=m['required'],
                                  position=pos, created_by=user.id))
            n += 1
        elif changes:
            r.title, r.required = m['title'], m['required']
            n += 1
    if p.get('announcement'):
        a, ann, changed = p['announcement']
        if ann is None:
            db.add(Announcement(course_id=c.id, title=a['title'], body=a['body'], target='all', send_email=False, created_by=user.id))
            n += 1
        elif changed:
            ann.body = a['body']
            n += 1
    db.flush()
    return n
