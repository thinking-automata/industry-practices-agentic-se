"""Bulk course setup from one spreadsheet (.xlsx) or CSV files (one per sheet).

Sheets: Courses (required), Faculty (optional), Students (optional), plus a README sheet in the template.
`plan()` is the dry run: it reads the rows, checks every one and says what Apply would do (create, update, link, unchanged,
error) without writing anything. `apply()` runs the same plan and writes it. Running it twice changes nothing the second
time: courses are matched by (code, term), people by email, roles by (course, person, role).
"""
import csv
import io
import re
from datetime import date, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import courses
from .models import Course, CourseMember, Term, User

EMAIL = re.compile(r'[^@\s]+@[^@\s]+\.[^@\s]+')
SHEETS = {
    'Courses': ['code', 'title', 'department', 'institution', 'term', 'start', 'end', 'weeks', 'status'],
    'Faculty': ['course code', 'term', 'email', 'name', 'role'],
    'Students': ['course code', 'term', 'student id', 'name', 'email', 'team'],
}
REQUIRED = {'Courses': ['code', 'title', 'term'], 'Faculty': ['course code', 'email', 'name'], 'Students': ['course code', 'name', 'email']}
EXAMPLE = {
    'Courses': ['CSE-4105', 'Software Project Management', 'Department of CSE', 'MBSTU', 'Spring 2027', '2027-01-10', '2027-05-30', 14, 'active'],
    'Faculty': ['CSE-4105', 'Spring 2027', 'teacher@mbstu.ac.bd', 'Dr. Example Teacher', 'faculty'],
    'Students': ['CSE-4105', 'Spring 2027', 'CE21001', 'Example Student', 'student@gmail.com', 'Team A'],
}
README = [
    'How to fill this workbook (Orangebd LMS bulk course setup)',
    '',
    'Courses sheet (required): one row per course offering. code, title and term are required.',
    '  term: the term name, e.g. "Spring 2027". A new name creates the term (start and end come from the row).',
    '  start, end: dates as YYYY-MM-DD (optional). weeks: number of weeks (optional, default 14).',
    '  status: draft (only faculty see it), active (default) or archived (read-only).',
    '  A course is matched by code + term: uploading the same row again changes nothing.',
    'Faculty sheet (optional): course code, term (optional if the code is unique in this file), email, name, role.',
    '  role: faculty (default) or ta. An email that already has an account is linked; a new email gets an account and an invitation.',
    'Students sheet (optional): course code, term, student id, name, email, team.',
    '  An email that already has an account is linked (never a second account). The student ID and team belong to this course.',
    '',
    'Upload the workbook on Admin > Courses > Bulk setup. You first see a dry run with every row checked; nothing is written',
    'until you press Apply. Rows with errors are skipped; fix them and upload again. Delete the example rows before uploading.',
    'You can also upload CSV files named courses.csv, faculty.csv and students.csv with the same columns.',
]


def template_xlsx():
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    wb = Workbook()
    ws = wb.active
    ws.title = 'README'
    for line in README:
        ws.append([line])
    ws['A1'].font = Font(bold=True, size=13)
    ws.column_dimensions['A'].width = 120
    for name, cols in SHEETS.items():
        sh = wb.create_sheet(name)
        sh.append(cols)
        sh.append(EXAMPLE[name])
        for c in sh[1]:
            c.font = Font(bold=True)
            c.fill = PatternFill('solid', fgColor='E8EEF5')
        for i, col in enumerate(cols):
            sh.column_dimensions[chr(65 + i)].width = max(14, len(col) + 4, len(str(EXAMPLE[name][i])) + 2)
    buf = io.BytesIO()
    from .exports import safe_workbook
    safe_workbook(wb)
    wb.save(buf)
    return buf.getvalue()


def _cell(v):
    if v is None:
        return ''
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def _rows(header, rows):
    keys = [re.sub(r'[\s_]+', ' ', _cell(h).lower()).strip() for h in header]
    out = []
    for n, r in rows:
        vals = [_cell(v) for v in r]
        if not any(vals):
            continue
        out.append(dict({k: (vals[i] if i < len(vals) else '') for i, k in enumerate(keys) if k}, _row=n))
    return keys, out


def read_files(files):
    """files: [(filename, bytes)]. Returns ({sheet: [row dicts]}, [problems])."""
    data, problems = {}, []
    for name, raw in files:
        low = (name or '').lower()
        if low.endswith('.xlsx'):
            from openpyxl import load_workbook
            try:
                wb = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
            except Exception:
                problems.append(f'{name}: this is not a readable .xlsx file')
                continue
            for ws in wb.worksheets:
                sheet = next((s for s in SHEETS if s.lower() == ws.title.strip().lower()), None)
                if not sheet:
                    continue
                it = ws.iter_rows(values_only=True)
                header = next(it, None) or []
                _, rows = _rows(header, ((i, r) for i, r in enumerate(it, start=2)))
                data.setdefault(sheet, []).extend(rows)
        elif low.endswith('.csv'):
            sheet = next((s for s in SHEETS if s.lower() in low), None)
            if not sheet:
                problems.append(f'{name}: name the CSV courses.csv, faculty.csv or students.csv')
                continue
            rd = list(csv.reader(io.StringIO(raw.decode('utf-8-sig', errors='replace'))))
            if not rd:
                continue
            _, rows = _rows(rd[0], ((i, r) for i, r in enumerate(rd[1:], start=2)))
            data.setdefault(sheet, []).extend(rows)
        else:
            problems.append(f'{name}: upload an .xlsx workbook or .csv files')
    for sheet, rows in data.items():
        if rows:
            missing = [c for c in REQUIRED[sheet] if c not in rows[0]]
            if missing:
                problems.append(f'{sheet}: missing column(s) {", ".join(missing)}')
                data[sheet] = []
    if not data.get('Courses') and not data.get('Faculty') and not data.get('Students') and not problems:
        problems.append('No Courses, Faculty or Students rows were found.')
    return data, problems


def _date(v):
    if not v:
        return None
    try:
        return date.fromisoformat(v[:10])
    except ValueError:
        raise ValueError(f'"{v}" is not a date (use YYYY-MM-DD)')


def plan(db: Session, data):
    """The dry run. Returns a list of actions: {sheet, row, key, action, detail, error, ...data to apply}."""
    acts = []
    new_terms = {}          # lower name -> {name, start, end}
    file_courses = {}       # (code lower, term lower) -> action
    codes_in_file = {}      # code lower -> [term lower]

    def term_of(name):
        t = courses.term_by_name(db, name)
        return t, (name.strip().lower() in new_terms)

    for r in data.get('Courses', []):
        a = {'sheet': 'Courses', 'row': r['_row'], 'key': f"{r.get('code', '')} · {r.get('term', '')}", 'error': None}
        try:
            code, title, term = r.get('code', '').strip(), r.get('title', '').strip(), r.get('term', '').strip()
            if not code or not title or not term:
                raise ValueError('code, title and term are required')
            if len(code) > 40 or len(title) > 200 or len(term) > 60:
                raise ValueError('code (40), title (200) or term (60) is too long')
            start, end = _date(r.get('start')), _date(r.get('end'))
            if start and end and end < start:
                raise ValueError('end is before start')
            weeks = r.get('weeks') or ''
            if weeks and (not weeks.isdigit() or not 1 <= int(weeks) <= 52):
                raise ValueError('weeks must be a whole number from 1 to 52')
            status = (r.get('status') or 'active').strip().lower()
            if status not in ('draft', 'active', 'archived'):
                raise ValueError('status must be draft, active or archived')
            k = (code.lower(), term.lower())
            if k in file_courses:
                raise ValueError(f'the same course and term is already on row {file_courses[k]["row"]}')
            t, _ = term_of(term)
            if not t and term.lower() not in new_terms:
                new_terms[term.lower()] = {'name': term, 'start': start, 'end': end}
                acts.append({'sheet': 'Terms', 'row': r['_row'], 'key': term, 'action': 'create', 'detail': f'new term {term}',
                             'error': None, 'name': term, 'start': start, 'end': end})
            existing = db.scalar(select(Course).where(func.lower(Course.code) == code.lower(), Course.term_id == t.id)) if t else None
            fields = {'code': code, 'title': title, 'department': r.get('department') or None, 'institution': r.get('institution') or None,
                      'status': status}
            a.update(fields, term=term, weeks=int(weeks) if weeks else None, start=start, end=end)
            if existing:
                changes = [f for f in ('title', 'department', 'institution', 'status') if fields[f] and getattr(existing, f) != fields[f]]
                cal = (existing.settings or {}).get('calendar') or {}
                if a['weeks'] and cal.get('weeks') != a['weeks']:
                    changes.append('weeks')
                a.update(action='update' if changes else 'unchanged', course_id=existing.id,
                         detail=('changes ' + ', '.join(changes)) if changes else 'already set up')
            else:
                a.update(action='create', detail=f'new course in {term}' + (' (draft)' if status == 'draft' else ''))
            file_courses[k] = a
            codes_in_file.setdefault(code.lower(), []).append(term.lower())
        except ValueError as e:
            a.update(action='error', error=str(e), detail='')
        acts.append(a)

    def find_course(code, term):
        """(course id or None, file action or None, error)"""
        code_l, term_l = code.strip().lower(), term.strip().lower()
        if not code_l:
            return None, None, 'course code is required'
        if term_l:
            fa = file_courses.get((code_l, term_l))
            if fa:
                return fa.get('course_id'), fa, None
            t = courses.term_by_name(db, term)
            c = db.scalar(select(Course).where(func.lower(Course.code) == code_l, Course.term_id == t.id)) if t else None
            return (c.id, None, None) if c else (None, None, f'no course {code} in term {term}')
        terms = codes_in_file.get(code_l, [])
        if len(terms) == 1:
            fa = file_courses[(code_l, terms[0])]
            return fa.get('course_id'), fa, None
        if len(terms) > 1:
            return None, None, f'{code} is in this file for several terms: fill the term column'
        found = courses.by_code(db, code)
        if len(found) == 1:
            return found[0].id, None, None
        if len(found) > 1:
            return None, None, f'{code} exists in several terms: fill the term column'
        return None, None, f'no course {code} (add it on the Courses sheet)'

    seen_people, new_emails = {}, {}
    for sheet in ('Faculty', 'Students'):
        for r in data.get(sheet, []):
            email = (r.get('email') or '').strip().lower()
            a = {'sheet': sheet, 'row': r['_row'], 'key': f"{r.get('course code', '')} · {email}", 'error': None}
            try:
                if not EMAIL.fullmatch(email) or len(email) > 200:
                    raise ValueError('email is missing or not valid')
                name = (r.get('name') or '').strip()[:200]
                if not name:
                    raise ValueError('name is required')
                role = 'student' if sheet == 'Students' else ((r.get('role') or 'faculty').strip().lower().replace('assistant', 'ta'))
                if role not in ('faculty', 'ta', 'student'):
                    raise ValueError('role must be faculty or ta')
                cid, fa, err = find_course(r.get('course code', ''), r.get('term', ''))
                if err:
                    raise ValueError(err)
                if fa and fa.get('action') == 'error':
                    raise ValueError(f'its course row {fa["row"]} has an error')
                pk = (fa['key'] if fa else cid, email, role)
                if pk in seen_people:
                    raise ValueError(f'repeats row {seen_people[pk]}')
                seen_people[pk] = r['_row']
                u = courses.user_by_email(db, email)
                sid = (r.get('student id') or '').strip()[:40] or None
                team = (r.get('team') or '').strip()[:60] or None
                if sid and cid:
                    other = db.scalar(select(CourseMember.user_id).where(CourseMember.course_id == cid, CourseMember.role == 'student',
                                                                         CourseMember.student_id == sid))
                    if other and (not u or other != u.id):
                        raise ValueError(f'student ID {sid} belongs to someone else in this course')
                a.update(email=email, name=name, role=role, course_id=cid, course_key=fa['key'] if fa else None, student_id=sid, team=team)
                member = None
                if u and cid:
                    member = db.scalar(select(CourseMember).where(CourseMember.course_id == cid, CourseMember.user_id == u.id,
                                                                  CourseMember.role == role))
                if member:
                    diff = role == 'student' and ((sid and member.student_id != sid) or (team and member.team != team))
                    a.update(action='update' if diff else 'unchanged', detail='updates student ID or team' if diff else f'already {role}')
                elif u:
                    a.update(action='link', detail=f'existing account {u.username} becomes {role}')
                elif email in new_emails:
                    a.update(action='link', detail=f'the account made on {new_emails[email]} becomes {role}')
                else:
                    new_emails[email] = f'{sheet} row {r["_row"]}'
                    a.update(action='create', detail=f'new account, {role}' + (', invitation email' if role != 'student' else ''))
            except ValueError as e:
                a.update(action='error', error=str(e), detail='')
            acts.append(a)
    order = {'Terms': 0, 'Courses': 1, 'Faculty': 2, 'Students': 3}
    acts.sort(key=lambda x: (order[x['sheet']], x['row']))
    return acts


def summary(acts):
    out = {}
    for a in acts:
        out.setdefault(a['sheet'], {}).setdefault(a['action'], 0)
        out[a['sheet']][a['action']] += 1
    return out


def apply(db: Session, acts, actor, make_password):
    """Write the plan. Returns (results, new_accounts[(user, password)]). Re-checks against the database as it goes."""
    results, new_accounts = [], []
    terms, by_key = {}, {}
    for a in acts:
        if a['action'] == 'error':
            results.append(dict(a, result='skipped'))
            continue
        if a['sheet'] == 'Terms':
            t = courses.term_by_name(db, a['name'])
            if not t:
                pos = (db.query(Term.position).order_by(Term.position.desc()).first() or (0,))[0] or 0
                t = Term(name=a['name'], start=a['start'], end=a['end'], position=pos + 1)
                db.add(t)
                db.flush()
            terms[a['name'].lower()] = t
            results.append(dict(a, result='done'))
            continue
        if a['sheet'] == 'Courses':
            t = terms.get(a['term'].lower()) or courses.term_by_name(db, a['term'])
            c = db.get(Course, a['course_id']) if a.get('course_id') else None
            if c is None:
                c = db.scalar(select(Course).where(func.lower(Course.code) == a['code'].lower(), Course.term_id == t.id))
            if c is None:
                c = courses.new_course(db, code=a['code'], title=a['title'], department=a['department'], institution=a['institution'],
                                       term_id=t.id, status=a['status'], settings={}, branding={})
            else:
                for f in ('title', 'department', 'institution', 'status'):
                    if a.get(f):
                        setattr(c, f, a[f])
            if a.get('weeks'):
                s = dict(c.settings or {})
                s['calendar'] = dict(s.get('calendar') or {'holidays': []}, weeks=a['weeks'])
                c.settings = s
            db.flush()
            by_key[a['key']] = c.id
            results.append(dict(a, result='done', course_id=c.id))
            continue
        cid = a.get('course_id') or by_key.get(a.get('course_key'))
        if not cid:
            results.append(dict(a, result='skipped: course not created'))
            continue
        u = courses.user_by_email(db, a['email'])
        if u is None:
            pw = make_password()
            from .security import hash_password
            free = a.get('student_id') and not db.scalar(select(User.id).where(User.student_id_default == a['student_id']))
            u = User(username=a['email'], email=a['email'], full_name=a['name'], role=a['role'], roles=[a['role']],
                     student_id_default=a['student_id'] if free else None, password_hash=hash_password(pw), must_change_password=True,
                     email_verified=False)
            db.add(u)
            db.flush()
            new_accounts.append((u, pw, a['role']))
        courses.enrol(db, u, cid, a['role'], student_id=a.get('student_id'), team=a.get('team'))
        results.append(dict(a, result='done', user_id=u.id, course_id=cid))
    db.flush()
    return results, new_accounts


def report_csv(results):
    from .exports import SafeWriter
    buf = io.StringIO()
    w = SafeWriter(buf)
    w.writerow(['sheet', 'row', 'item', 'action', 'detail', 'error', 'result'])
    for a in results:
        w.writerow([a['sheet'], a['row'], a['key'], a['action'], a.get('detail') or '', a.get('error') or '', a.get('result') or 'dry run'])
    return buf.getvalue()
