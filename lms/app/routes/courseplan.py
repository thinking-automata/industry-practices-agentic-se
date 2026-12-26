"""2.10: course plan PDF (teachers; students once published), the guided course setup, and the Excel template / import
(download a workbook filled with the course's current data, edit it, upload it, review the changes, apply them)."""
import io
import re
from datetime import date
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import RedirectResponse, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from .. import courseplan, policy, settings
from ..db import get_db
from ..models import Course, Task
from ..security import audit, csrf_protect, flash, require_staff, require_user
from ..web import render

router = APIRouter(dependencies=[Depends(csrf_protect)])
UNITS = ('Week', 'Module', 'Unit', 'Topic')
ABOUT = [('description', 'Description'), ('syllabus', 'Syllabus and organisation'), ('schedule', 'Schedule'), ('reading', 'Reading list'),
         ('policies', 'Course policies')]
WEEK_COLS = ['Week', 'Title', 'Stream A / lecture', 'Stream B / lab', 'Lab block / tutorial', 'Reading', 'Deliverable',
             'Students see it (Yes/No)', 'Release date (YYYY-MM-DD)', 'Outline (Yes/No)', 'Note for students']


def _course(db, request):
    c = db.get(Course, request.state.course_id) if request.state.course_id else None
    if c is None:
        raise HTTPException(404)
    return c


def _pdf_response(data, c, view=False):
    # 2.16.2: ?view=1 opens the PDF in the browser instead of downloading it
    return Response(data, media_type='application/pdf',
                    headers={'Content-Disposition': f'{"inline" if view else "attachment"}; filename="{re.sub(r"[^A-Za-z0-9._-]", "-", c.code)}-course-plan.pdf"'})


@router.get('/teacher/course/plan.pdf')
def plan_teacher(request: Request, view: int = 0, user=Depends(require_staff), db: Session = Depends(get_db)):
    c = _course(db, request)
    return _pdf_response(courseplan.build(db, c.id), c, view=bool(view))


@router.post('/teacher/course/plan/publish')
async def plan_publish(request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    form = await request.form()
    c = _course(db, request)
    on = form.get('publish') == '1'
    c.settings = dict(c.settings or {}, plan_published=on)
    flag_modified(c, 'settings')
    audit(db, request, user, 'course_plan_publish', f'course:{c.id}', published=on)
    db.commit()
    policy.clear()
    flash(request, 'Students can now download the course plan from their Course page.' if on else 'The course plan is hidden from students.')
    return RedirectResponse(form.get('next') if str(form.get('next') or '').startswith('/teacher/course') else '/teacher/course', status_code=303)


@router.get('/student/course/plan.pdf')
def plan_student(request: Request, view: int = 0, user=Depends(require_user), db: Session = Depends(get_db)):
    c = _course(db, request)
    if not ((c.settings or {}).get('plan_published') and c.status == 'active' and (user.is_student or user.is_staff)):
        raise HTTPException(404)
    return _pdf_response(courseplan.build(db, c.id), c, view=bool(view))


# ---------------------------------------------------------------- guided setup
# 2.16.0: the step-by-step path reaches what the Excel template does: assignments, rubrics, peer review, materials and the
# first announcement (each step uses the LMS's own form and comes back here)
STEPS = ['Start', 'Code and title', 'Structure', 'About the course', 'Outcomes', 'Assessment', 'Assignments', 'Rubrics', 'Quizzes',
         'Peer review', 'Materials and welcome', 'Finish']
FINISH = len(STEPS) - 1


@router.get('/teacher/course/guided')
def guided(request: Request, step: int = 0, user=Depends(require_staff), db: Session = Depends(get_db)):
    c = _course(db, request)
    step = max(0, min(len(STEPS) - 1, step))
    s = c.settings or {}
    ins = settings.get(db, 'insights')
    weights = settings.get(db, 'weights')
    from ..models import Announcement, CourseResource, PeerForm
    tasks = list(db.scalars(select(Task).where(Task.course_id == c.id, Task.active.is_(True)).order_by(Task.week.is_(None), Task.week, Task.id)))
    forms = list(db.scalars(select(PeerForm).where(PeerForm.course_id == c.id, PeerForm.active.is_(True)).order_by(PeerForm.id)))
    res = list(db.scalars(select(CourseResource).where(CourseResource.course_id == c.id, CourseResource.active.is_(True))
                          .order_by(CourseResource.week, CourseResource.position)))
    anns = list(db.scalars(select(Announcement).where(Announcement.course_id == c.id).order_by(Announcement.created_at.desc()).limit(5)))
    from ..models import Quiz
    quizzes = list(db.scalars(select(Quiz).where(Quiz.course_id == c.id).order_by(Quiz.week, Quiz.kind, Quiz.set_no)))
    from .. import copo as _copo
    cp = _copo.get(db, c)
    filled = {'Code and title': bool(c.code and c.title), 'Structure': bool((settings.get(db, 'structure') or {}).get('titles')),
              'About the course': bool(ins.get('description')), 'Outcomes': bool(cp['cos'] and cp['map']),
              'Assessment': abs(sum(float(w['weight']) for w in weights) - 100) < 0.01, 'Assignments': bool(tasks),
              'Rubrics': bool(tasks) and all(t.rubric_data for t in tasks), 'Quizzes': bool(quizzes), 'Peer review': bool(forms), 'Materials and welcome': bool(res and anns)}
    return render(request, 'teacher/guided.html', user=user, step=step, steps=STEPS, filled=filled, c=c, ins=ins, about=ABOUT,
                  st=settings.get(db, 'structure'), cal=settings.get(db, 'calendar'), wk=settings.get(db, 'weeks'), units_=UNITS,
                  weights=weights, tasks=tasks, forms=forms, res=res, anns=anns, copo=cp, quizzes=quizzes, categories=settings.categories(db), finish=FINISH,
                  peer_on=policy.feature('peer_feedback'), published=bool(s.get('plan_published')), pending=s.get('import_pending'))


# ---------------------------------------------------------------- Excel template and import
def _style(ws, widths):
    from openpyxl.styles import Alignment, Font, PatternFill
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[chr(64 + i)].width = w
    for cell in ws[1]:
        cell.font = Font(bold=True, color='FFFFFF')
        cell.fill = PatternFill('solid', fgColor='1F2F4D')
        cell.alignment = Alignment(vertical='center', wrap_text=True)
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(vertical='top', wrap_text=True)
    ws.freeze_panes = 'A2'


@router.get('/teacher/course/template.xlsx')
def template(request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    from openpyxl import Workbook
    from openpyxl.worksheet.datavalidation import DataValidation
    c = _course(db, request)
    s = c.settings or {}
    st, ins = settings.get(db, 'structure'), settings.get(db, 'insights')
    n = int(settings.get(db, 'calendar').get('weeks') or 14)
    wks, wc = settings.get(db, 'weeks'), s.get('week_content') or {}
    wb = Workbook()
    ws = wb.active
    ws.title = 'Read me'
    for line in ['Course setup template · Orangebd LMS', '',
                 'Fill or change the sheets, save the file, and upload it on Course setup › Excel. You see every change before it is applied.',
                 'Course: one value per row (code, title, department, unit, number of units, streams).',
                 'Weeks: one row per week (or module). Leave a cell empty to keep it empty. Students see it: Yes or No.',
                 'Outcomes: one row per course outcome (CO1, CO2 ...) and where it is assessed. Programme outcomes: the programme\'s POs.',
                 'CO-PO matrix: one row per CO, one column per PO; 3 high, 2 medium, 1 low, empty none (it decides the PO column of Outcomes).',
                 'Assessment: the weighting. The weights must add up to 100. Keep the keys of existing rows; new rows get a key from the name.',
                 'About: the description, syllabus, schedule, reading list and policies (plain text; blank lines start a new paragraph).',
                 *courseplan_more_readme(),
                 'Nothing about students, marks or submissions is in this file, and nothing in it can change them.']:
        ws.append([line])
    ws.column_dimensions['A'].width = 120
    ws['A1'].font = __import__('openpyxl').styles.Font(bold=True, size=14, color='1F2F4D')
    ws = wb.create_sheet('Course')
    ws.append(['Field', 'Value'])
    for k, v in (('Code', c.code), ('Title', c.title), ('Department', c.department or ''), ('Unit', st.get('unit') or 'Week'),
                 ('Number of units', n), ('Streams (comma separated)', ', '.join(st.get('streams') or []))):
        ws.append([k, v])
    dv = DataValidation(type='list', formula1='"Week,Module,Unit,Topic"', allow_blank=False)
    ws.add_data_validation(dv)
    dv.add('B5')
    _style(ws, [28, 80])
    ws = wb.create_sheet('Weeks')
    ws.append(WEEK_COLS)
    for w in range(1, n + 1):
        d, k = wc.get(str(w)) or {}, wks.get(str(w)) or {}
        ws.append([w, (st.get('titles') or {}).get(str(w)) or d.get('title') or '', d.get('lecture') or '',
                   d.get('practical') or '', d.get('tutorial') or '', d.get('reading') or '',
                   d.get('team') or '', 'No' if k.get('visible') is False else 'Yes', k.get('release') or '', 'Yes' if d.get('outline') else 'No',
                   d.get('intro') or ''])
    yn = DataValidation(type='list', formula1='"Yes,No"', allow_blank=True)
    ws.add_data_validation(yn)
    yn.add(f'H2:H{n + 60}')
    yn.add(f'J2:J{n + 60}')
    _style(ws, [7, 28, 50, 40, 26, 26, 30, 14, 16, 10, 50])
    ws = wb.create_sheet('Outcomes')
    ws.append(['CO', 'Description', 'Programme outcomes (PO)', 'Assessed in'])
    from .. import copo as _copo                    # 2.16.1: from the structured outcomes (levels in brackets)
    cp = _copo.get(db, c)
    for x in cp['cos']:
        row = cp['map'].get(x['code']) or {}
        ws.append([x['code'], x['text'], ', '.join(f'{p["code"]} ({row[p["code"]]})' for p in cp['pos'] if row.get(p['code'])), x.get('assessed') or ''])
    _style(ws, [8, 70, 22, 30])
    ws = wb.create_sheet('Programme outcomes')
    ws.append(['PO', 'Description'])
    for p_ in (cp['pos'] or [{'code': k, 'text': v} for k, v in _copo.STANDARD_POS]):
        ws.append([p_['code'], p_['text']])
    _style(ws, [8, 70])
    ws = wb.create_sheet('CO-PO matrix')
    pcodes = [p_['code'] for p_ in cp['pos']] or [k for k, _ in _copo.STANDARD_POS]
    ws.append(['CO'] + pcodes)
    for x in cp['cos']:
        row = cp['map'].get(x['code']) or {}
        ws.append([x['code']] + [row.get(k) or '' for k in pcodes])
    _style(ws, [8] + [7] * len(pcodes))
    ws = wb.create_sheet('Assessment')
    ws.append(['Key', 'Component', 'Weight (%)'])
    for w in settings.get(db, 'weights'):
        ws.append([w['key'], w['label'], w['weight']])
    _style(ws, [16, 60, 12])
    ws = wb.create_sheet('About')
    ws.append(['Field', 'Text'])
    for k, label in ABOUT:
        ws.append([label, ins.get(k) or ''])
    _style(ws, [26, 120])
    from .. import coursebook                       # 2.16.0: assignments, rubric, peer review, materials, first announcement
    coursebook.export(db, c, wb, _style)
    buf = io.BytesIO()
    from ..exports import safe_workbook
    safe_workbook(wb)
    wb.save(buf)
    return Response(buf.getvalue(), media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                    headers={'Content-Disposition': f'attachment; filename="{re.sub(r"[^A-Za-z0-9._-]", "-", c.code)}-course-setup.xlsx"'})


def _cell(v):
    if v is None:
        return ''
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    if hasattr(v, 'isoformat'):
        return v.date().isoformat() if hasattr(v, 'date') else v.isoformat()
    return str(v).strip()


def courseplan_more_readme():
    from .. import coursebook
    return coursebook.README


def parse(data, current_code='', categories=None, n_units=None):
    """The uploaded workbook -> (changes dict, problems list). Reads only the known sheets and columns."""
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    out, problems = {}, []
    if 'Course' in wb.sheetnames:
        vals = {(_cell(r[0]) or '').lower(): _cell(r[1]) for r in wb['Course'].iter_rows(min_row=2, values_only=True) if r and r[0]}
        ident = {'code': vals.get('code', ''), 'title': vals.get('title', ''), 'department': vals.get('department', '')}
        if ident['code'] and not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{1,39}', ident['code']):
            problems.append('Course › Code: 2–40 letters, digits, dots, dashes or underscores.')
        out['identity'] = ident
        unit = vals.get('unit') or 'Week'
        if unit not in UNITS:
            problems.append(f'Course › Unit must be one of {", ".join(UNITS)}.')
        try:
            n = int(float(vals.get('number of units') or 14))
            assert 1 <= n <= 52
        except (ValueError, AssertionError):
            problems.append('Course › Number of units must be 1 to 52.')
            n = 14
        out['structure'] = {'unit': unit, 'n': n, 'streams': [x.strip() for x in (vals.get('streams (comma separated)') or '').split(',') if x.strip()]}
    if 'Weeks' in wb.sheetnames:
        weeks = {}
        for r in wb['Weeks'].iter_rows(min_row=2, values_only=True):
            if not r or r[0] in (None, ''):
                continue
            row = [_cell(x) for x in (list(r) + [None] * 11)[:11]]
            try:
                w = int(float(row[0]))
            except ValueError:
                problems.append(f'Weeks: "{row[0]}" is not a week number.')
                continue
            rel = row[8]
            if rel:
                try:
                    rel = date.fromisoformat(rel[:10]).isoformat()
                except ValueError:
                    problems.append(f'Weeks › {w}: the release date must look like 2027-01-31.')
                    rel = ''
            weeks[str(w)] = {'title': row[1][:120], 'lecture': row[2], 'practical': row[3], 'tutorial': row[4], 'reading': row[5], 'team': row[6],
                             'visible': row[7].lower() != 'no', 'release': rel or None, 'outline': row[9].lower() == 'yes',
                             'intro': row[10][:2000] if len(r) > 10 else None}         # 2.16.1: None = the column is not in the file
        out['weeks'] = weeks
    if 'Outcomes' in wb.sheetnames:
        cos = [[_cell(x) for x in (list(r) + [None] * 4)[:4]] for r in wb['Outcomes'].iter_rows(min_row=2, values_only=True) if r and r[0]]
        out['outcomes'] = '\n'.join(f'{a} {b}' for a, b, _, _ in cos)
        out['co_po'] = '\n'.join(f'{a} → {c}' + (f' · {d}' if d else '') for a, _, c, d in cos if c or d)
    if 'Assessment' in wb.sheetnames:
        rows, keys = [], set()
        for r in wb['Assessment'].iter_rows(min_row=2, values_only=True):
            if not r or not (r[1] or r[0]):
                continue
            key, label, wt = _cell(r[0]).lower(), _cell(r[1]), _cell(r[2])
            key = key or re.sub(r'[^a-z0-9]+', '_', label.lower()).strip('_')[:20]
            try:
                wt = float(wt or 0)
                assert 0 <= wt <= 100
            except (ValueError, AssertionError):
                problems.append(f'Assessment › {label}: the weight must be 0 to 100.')
                continue
            if not re.fullmatch(r'[a-z][a-z0-9_]{0,19}', key) or key in keys or key == 'other':
                problems.append(f'Assessment › {label}: the key "{key}" must be short lower-case letters/digits/_ and unique.')
                continue
            keys.add(key)
            rows.append({'key': key, 'label': label[:80], 'weight': wt})
        if rows and abs(sum(x['weight'] for x in rows) - 100) > 0.01:
            problems.append(f'Assessment: the weights add up to {sum(x["weight"] for x in rows):g}%, not 100%.')
        out['weights'] = rows
    if 'About' in wb.sheetnames:
        names = {label.lower(): k for k, label in ABOUT}
        out['about'] = {names[_cell(r[0]).lower()]: _cell(r[1])[:20000] for r in wb['About'].iter_rows(min_row=2, values_only=True)
                        if r and r[0] and _cell(r[0]).lower() in names}
    # 2.16.0: the assignments may count towards a weighting row of this same file (or of the course, when the file has none)
    cats = ({w['key'] for w in out['weights']} if out.get('weights') else set(categories or [])) | {'other'}
    cats.discard('quizzes')
    from .. import coursebook
    coursebook.parse(wb, out, problems, cats, (out.get('structure') or {}).get('n') or n_units or 14)
    return out, problems


def _co_only(text):
    """The CO lines of an outcomes or CO-PO text (the template carries only these; other paragraphs are kept on import)."""
    return '\n'.join(l.strip() for l in (text or '').splitlines() if re.match(r'\s*CO\d+', l))


def _merge_co(new, old):
    rest = '\n'.join(l for l in (old or '').splitlines() if l.strip() and not re.match(r'\s*CO\d+', l))
    return new + ('\n\n' + rest if rest else '')


def summary(db, c, ch):
    """What would change, in words, for the review page."""
    lines = []
    ins, st = settings.get(db, 'insights'), settings.get(db, 'structure')
    i = ch.get('identity') or {}
    for k, before in (('code', c.code), ('title', c.title), ('department', c.department or '')):
        if i.get(k) and i[k] != before:
            lines.append(f'Course {k}: "{before}" → "{i[k]}"')
    s = ch.get('structure') or {}
    if s:
        n0 = int(settings.get(db, 'calendar').get('weeks') or 14)
        if s['n'] != n0 or s['unit'] != (st.get('unit') or 'Week'):
            lines.append(f'Structure: {n0} {(st.get("unit") or "Week").lower()}s → {s["n"]} {s["unit"].lower()}s')
        if s['streams'] != (st.get('streams') or []):
            lines.append(f'Streams → {", ".join(s["streams"]) or "none"}')
    wc = (c.settings or {}).get('week_content') or {}
    vis = settings.get(db, 'weeks')
    changed = [w for w, d in (ch.get('weeks') or {}).items()
               if any(str(d.get(k) or '') != str((wc.get(w) or {}).get(k) or '') for k in ('lecture', 'practical', 'tutorial', 'reading', 'team'))
               or bool(d.get('outline')) != bool((wc.get(w) or {}).get('outline'))
               or (d.get('intro') is not None and d['intro'] != ((wc.get(w) or {}).get('intro') or ''))
               or d['title'] != ((st.get('titles') or {}).get(w) or (wc.get(w) or {}).get('title') or '')
               or d['visible'] != ((vis.get(w) or {}).get('visible') is not False) or (d['release'] or None) != ((vis.get(w) or {}).get('release') or None)]
    if changed:
        lines.append(f'Weeks: {len(ch["weeks"])} rows read; {len(changed)} with a changed title, plan, reading, deliverable, note or visibility '
                     f'({", ".join(sorted(changed, key=int)[:12])})')
    if ch.get('copo') is None:          # 2.16.1: with the structured outcomes the comparison is structural (coursebook.summary)
        if ch.get('outcomes') is not None and ch['outcomes'] != _co_only(ins.get('outcomes')):
            lines.append('Course outcomes replaced')
        if ch.get('co_po') is not None and ch['co_po'] != _co_only(ins.get('co_po')):
            lines.append('CO–PO map replaced')
    for k, v in (ch.get('about') or {}).items():
        if v != (ins.get(k) or ''):
            lines.append(f'{dict(ABOUT)[k]} replaced')
    if ch.get('weights') and [(w['key'], w['label'], float(w['weight'])) for w in ch['weights']] != \
            [(w['key'], w['label'], float(w['weight'])) for w in settings.get(db, 'weights')]:
        lines.append('Weighting: ' + ', '.join(f'{w["label"]} {w["weight"]:g}%' for w in ch['weights']))
    from .. import coursebook
    return lines + coursebook.summary(db, c, ch)


@router.post('/teacher/course/import')
async def import_upload(request: Request, file: UploadFile = File(...), user=Depends(require_staff), db: Session = Depends(get_db)):
    c = _course(db, request)
    data = await file.read(5_000_001)                 # 2.12.14 (S18): never more than the limit is read
    if not data or len(data) > 5_000_000 or not (file.filename or '').lower().endswith('.xlsx'):
        flash(request, 'Upload the course setup template as an .xlsx file (at most 5 MB).', 'error')
        return RedirectResponse('/teacher/course/guided?step=0', status_code=303)
    try:
        ch, problems = parse(data, c.code, [k for k, _ in settings.categories(db)], int(settings.get(db, 'calendar').get('weeks') or 14))
    except Exception:
        flash(request, 'That file could not be read as an Excel workbook. Start from the template.', 'error')
        return RedirectResponse('/teacher/course/guided?step=0', status_code=303)
    code = (ch.get('identity') or {}).get('code')
    if code and db.scalar(select(Course).where(func.lower(Course.code) == code.lower(), Course.id != c.id)):
        problems.append(f'Another course already uses the code {code}.')
    c.settings = dict(c.settings or {}, import_pending={'by': user.id, 'changes': ch, 'problems': problems, 'file': (file.filename or '')[:100]})
    flag_modified(c, 'settings')
    audit(db, request, user, 'course_import_preview', f'course:{c.id}', file=file.filename, problems=len(problems))
    db.commit()
    return RedirectResponse('/teacher/course/import', status_code=303)


@router.get('/teacher/course/import')
def import_review(request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    c = _course(db, request)
    p = (c.settings or {}).get('import_pending')
    if not p:
        return RedirectResponse('/teacher/course/guided?step=0', status_code=303)
    return render(request, 'teacher/course_import.html', user=user, p=p, lines=summary(db, c, p['changes']))


@router.post('/teacher/course/import/apply')
async def import_apply(request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    form = await request.form()
    c = _course(db, request)
    p = (c.settings or {}).get('import_pending')
    s = dict(c.settings or {})
    if form.get('cancel') == '1' or not p:
        s.pop('import_pending', None)
        c.settings = s
        flag_modified(c, 'settings')
        db.commit()
        flash(request, 'Nothing was changed.')
        return RedirectResponse('/teacher/course/guided?step=0', status_code=303)
    if p.get('problems'):
        flash(request, 'Fix the problems in the file and upload it again.', 'error')
        return RedirectResponse('/teacher/course/import', status_code=303)
    ch, before = p['changes'], {'code': c.code, 'title': c.title, 'insights': settings.get(db, 'insights'), 'weights': settings.get(db, 'weights')}
    i = ch.get('identity') or {}
    if i.get('code'):
        c.code = i['code']
    if i.get('title'):
        c.title = i['title']
    if i.get('department'):
        c.department = i['department']
    if ch.get('structure'):
        st = dict(s.get('structure') or {})
        st.update(unit=ch['structure']['unit'], streams=ch['structure']['streams'])
        s['calendar'] = dict(s.get('calendar') or {}, weeks=ch['structure']['n'])
        s['structure'] = st
    if ch.get('weeks'):
        st = dict(s.get('structure') or {})
        titles, vis, wc = dict(st.get('titles') or {}), dict(s.get('weeks') or {}), dict(s.get('week_content') or {})
        for w, d in ch['weeks'].items():
            if d['title']:
                titles[w] = d['title']
            vis[w] = {'visible': d['visible'], 'release': d['release']}
            old = dict(wc.get(w) or {})
            old.update(title=d['title'] or old.get('title', ''), lecture=d['lecture'], practical=d['practical'], tutorial=d['tutorial'],
                       reading=d['reading'], team=d['team'], outline=d['outline'])
            if d.get('intro') is not None:
                old['intro'] = d['intro']
            old.setdefault('objectives', [])
            old.setdefault('intro', '')
            wc[w] = old
        st['titles'] = titles
        s['structure'], s['weeks'], s['week_content'] = st, vis, wc
    ins = dict(s.get('insights') or settings.get(db, 'insights'))
    for k in ('outcomes', 'co_po'):
        if ch.get('copo') is None and ch.get(k) is not None and ch[k] != _co_only(ins.get(k)):    # 2.16.1: else copo.save writes them
            ins[k] = _merge_co(ch[k], ins.get(k))
    ins.update(ch.get('about') or {})
    s['insights'] = ins
    if ch.get('weights'):
        s['weights'] = ch['weights']
    s.pop('import_pending', None)
    c.settings = s
    flag_modified(c, 'settings')
    db.flush()
    from .. import coursebook
    made = coursebook.apply(db, c, ch, user)          # 2.16.0: assignments, rubrics, peer review, materials, announcement
    audit(db, request, user, 'course_import_apply', f'course:{c.id}', file=p.get('file'), before=before, records=made)
    db.commit()
    policy.clear()
    flash(request, 'The course setup from your Excel file is applied. Check the course plan.')
    return RedirectResponse(f'/teacher/course/guided?step={FINISH}', status_code=303)


# ---------------------------------------------------------------- 2.16.1: course outcomes, programme outcomes, the matrix
@router.get('/teacher/course/copo')
def copo_page(request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    from .. import copo
    c = _course(db, request)
    st = copo.get(db, c)
    if not st['pos'] and request.query_params.get('standard') != '0':
        st['pos'] = [{'code': k, 'text': v} for k, v in copo.STANDARD_POS]          # a start: the twelve standard POs
    from ..web import guided_next
    cos = st['cos'] + [{'code': '', 'text': '', 'assessed': ''}] * max(1, min(3, copo.MAX_COS - len(st['cos'])))
    pos = st['pos'] + [{'code': '', 'text': ''}] * max(1, min(2, copo.MAX_POS - len(st['pos'])))
    return render(request, 'teacher/copo.html', user=user, c=c, cos=cos[:copo.MAX_COS], pos=pos[:copo.MAX_POS], mp=st['map'],
                  checked=copo.checked_by(db, c, st), levels=copo.LEVELS, nxt=guided_next(request.query_params.get('next')),
                  saved=bool((c.settings or {}).get('copo')))


@router.post('/teacher/course/copo')
async def copo_save(request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    from .. import copo
    from ..web import guided_next
    c = _course(db, request)
    form = await request.form()
    st, problems = copo.from_form(form.get)
    nxt = guided_next(form.get('next'))
    if problems:
        flash(request, ' '.join(problems[:4]), 'error')
        return RedirectResponse('/teacher/course/copo' + (f'?next={quote(nxt)}' if nxt else ''), status_code=303)
    before = copo.norm(copo.get(db, c))
    copo.save(db, c, st, user)
    audit(db, request, user, 'course_copo', f'course:{c.id}', cos=len(st['cos']), pos=len(st['pos']), changed=before != copo.norm(st))
    db.commit()
    policy.clear()
    flash(request, f'Saved: {len(st["cos"])} course outcomes, {len(st["pos"])} programme outcomes, '
                   f'{sum(len(r) for r in st["map"].values())} links in the matrix. The course plan shows them.')
    if form.get('stay'):
        return RedirectResponse('/teacher/course/copo' + (f'?next={quote(nxt)}' if nxt else ''), status_code=303)
    return RedirectResponse(nxt or '/teacher/course/copo', status_code=303)
