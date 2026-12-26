"""Quiz and practice-set authoring in the portal (/teacher/author), and import of JSON v2 files and the .xlsx question bank.

Quizzes written here or imported live only in the database (graded answer keys never go to a repo or the website).
Quizzes that come from the private repo (course 1) stay read-only here: make an editable copy instead. Faculty only
(TAs read). A quiz can be unlocked only when it passes the same checks as a repo file."""
import hashlib
import json
import os
import re
import secrets
import shutil

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import RedirectResponse, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import authoring, config, policy, quizfmt
from ..ctx import course_id as cid
from ..db import get_db
from ..models import Attempt, Quiz, now
from ..scope import scoped
from ..security import audit, csrf_protect, flash, require_staff
from ..sync import figure_file
from ..web import render

router = APIRouter(prefix='/teacher', dependencies=[Depends(csrf_protect)])
IMG = {b'\x89PNG': '.png', b'\xff\xd8\xff': '.jpg', b'GIF8': '.gif', b'RIFF': '.webp'}


def back(url, request, msg=None, kind='ok'):
    if msg:
        flash(request, msg, kind)
    return RedirectResponse(url, status_code=303)


def editable(db, qid):
    q = scoped(db, Quiz, qid, 'staff')
    if not q:
        raise HTTPException(404)
    if q.source == 'repo':
        raise HTTPException(400, 'This quiz comes from the private assessments repo and is changed there. Make an editable copy instead.')
    return q


def _save(q, content):
    q.content = content
    q.content_hash = hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()
    q.title = str(content.get('title') or q.title)[:300]
    q.week = int(content.get('week') or q.week)
    q.updated_at = now()


def _new_key(db, week, kind):
    while True:
        key = f'week-{week:02d}/{kind}-{secrets.token_hex(3)}'
        if not db.scalar(select(Quiz.id).where(Quiz.course_id == cid(), Quiz.key == key)):
            return key


def _meta(form, content):
    """Quiz-level fields from a form into content. Returns an error text or None."""
    try:
        week = int(form.get('week') or 0)
        kind = form.get('kind') or content.get('kind') or 'practice'
        assert 1 <= week <= policy.n_units() and kind in quizfmt.KINDS
        content.update(format=2, week=week, kind=kind, title=(form.get('title') or '').strip()[:300] or f'{policy.unit_label(week, False)} {kind}')
        if kind == 'practice':
            s = int(form.get('set') or 1)
            assert s in (1, 2, 3)
            content['set'] = s
        else:
            content.pop('set', None)
        from ..rubrics import parse_cos                   # 2.16.1: the course outcomes the quiz checks (CO-PO "checked by")
        if 'cos' in form:
            content['cos'] = parse_cos(form.get('cos'))
        for k in ('time_limit_minutes', 'pass_mark'):
            v = (str(form.get(k) or '')).strip()
            if v:
                content[k] = int(v)
                assert content[k] >= 0
            else:
                content.pop(k, None)
    except (ValueError, AssertionError):
        return f'Check the quiz details: {policy.unit_label(1, False).split()[0].lower()} 1 to {policy.n_units()}, practice set 1 to 3, numbers 0 or more.'
    return None


def _create(db, content, source, user, request):
    kind = content.get('kind', 'practice')
    q = Quiz(course_id=cid(), source=source, key=_new_key(db, content['week'], kind), week=content['week'], kind=kind,
             set_no=int(content.get('set') or 0), title=content.get('title', 'Quiz')[:300], content={}, content_hash='', source_path=f'({source})',
             is_sample=bool(content.get('sample')), present=True, locked=True,
             max_attempts=policy.course_default('graded_attempts') if kind == 'graded' else config.PRACTICE_ATTEMPTS,
             show_results='after_release' if kind == 'graded' else 'immediate')
    db.add(q)
    db.flush()
    _save(q, content)
    return q


@router.get('/author/new')
def new_page(request: Request, user=Depends(require_staff)):
    return render(request, 'teacher/author_new.html', user=user)


@router.post('/author/new')
async def new_quiz(request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    form = await request.form()
    content = {'questions': []}
    err = _meta(form, content)
    if err:
        return back('/teacher/author/new', request, err, 'error')
    q = _create(db, content, 'portal', user, request)
    audit(db, request, user, 'quiz_create', f'quiz:{q.key}', title=q.title)
    db.commit()
    return back(f'/teacher/author/{q.id}', request, 'Quiz created (locked). Add its questions.')


@router.get('/author/{qid}')
def editor(qid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    q = editable(db, qid)
    errors, warnings = quizfmt.validate(q.content, q.kind)
    if not q.content.get('questions'):                     # 2.16.2: plain words for a quiz that has no questions yet
        errors = ['Add at least one question before unlocking.'] + [e for e in errors if 'questions' not in e]
    n_attempts = db.query(Attempt).filter(Attempt.quiz_id == q.id).count()
    rows = [(x, authoring.form_from_question(x)) for x in q.content.get('questions', [])]
    return render(request, 'teacher/author.html', user=user, q=q, rows=rows, errors=errors, warnings=warnings, types=quizfmt.TYPES,
                  n_attempts=n_attempts, blank=authoring.form_from_question({'type': 'single', 'question': ''}),
                  json_text=json.dumps(q.content, indent=2, ensure_ascii=False))


@router.post('/author/{qid}/meta')
async def meta_save(qid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    q = editable(db, qid)
    form = await request.form()
    content = dict(q.content)
    err = _meta(form, content)
    if err:
        return back(f'/teacher/author/{qid}', request, err, 'error')
    if content['kind'] != q.kind and db.query(Attempt).filter(Attempt.quiz_id == q.id).count():
        return back(f'/teacher/author/{qid}', request, 'This quiz has attempts: it cannot change between graded and practice.', 'error')
    q.kind, q.set_no = content['kind'], int(content.get('set') or 0)
    _save(q, content)
    audit(db, request, user, 'quiz_edit', f'quiz:{q.key}', part='details')
    db.commit()
    return back(f'/teacher/author/{qid}', request, 'Details saved.')


def _figure(q, upload_raw, filename):
    ext = next((e for m, e in IMG.items() if upload_raw.startswith(m)), None)
    if not ext or (ext == '.webp' and upload_raw[8:12] != b'WEBP') or len(upload_raw) > 2_000_000:
        return None
    folder = os.path.join(config.UPLOAD_DIR, '_figures', str(q.id), 'figures')
    os.makedirs(folder, exist_ok=True)
    base = re.sub(r'[^a-z0-9-]+', '-', os.path.splitext(filename or 'figure')[0].lower()).strip('-')[:40] or 'figure'
    name = f'{base}-{secrets.token_hex(3)}{ext}'
    with open(os.path.join(folder, name), 'wb') as fh:
        fh.write(upload_raw)
    return f'figures/{name}'


@router.post('/author/{qid}/question')
async def question_save(qid: int, request: Request, figure: UploadFile | None = File(None), user=Depends(require_staff),
                        db: Session = Depends(get_db)):
    q = editable(db, qid)
    form = dict(await request.form())
    content = dict(q.content)
    qs = list(content.get('questions', []))
    old_id = (form.get('qid') or '').strip()
    idx = next((i for i, x in enumerate(qs) if x.get('id') == old_id), None)
    new_id = (form.get('id') or '').strip() or (old_id or authoring.next_id(content))
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,40}', new_id) or any(x.get('id') == new_id for i, x in enumerate(qs) if i != idx):
        return back(f'/teacher/author/{qid}', request, f'The question id "{new_id}" is not valid or is already used.', 'error')
    form.pop('figure', None)
    if idx is not None and qs[idx].get('figure') and not form.get('remove_figure'):
        form['figure_src'] = qs[idx]['figure']['src']
    if figure is not None and figure.filename:
        src = _figure(q, await figure.read(2_000_001), figure.filename)
        if not src:
            return back(f'/teacher/author/{qid}#{old_id}', request, 'The figure must be a PNG, JPEG, GIF or WebP image under 2 MB.', 'error')
        form['figure_src'] = src
    question, errors = authoring.question_from_form(form, new_id)
    if errors:
        return back(f'/teacher/author/{qid}#{old_id or "new"}', request, f'Question {new_id} not saved: ' + '; '.join(errors), 'error')
    if idx is None:
        qs.append(question)
    else:
        qs[idx] = question
    content['questions'] = qs
    _save(q, content)
    audit(db, request, user, 'quiz_edit', f'quiz:{q.key}', question=new_id, new=idx is None)
    db.commit()
    return back(f'/teacher/author/{qid}#{new_id}', request, f'Question {new_id} saved.')


@router.post('/author/{qid}/question/{question_id}/{action}')
def question_action(qid: int, question_id: str, action: str, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    q = editable(db, qid)
    content = dict(q.content)
    qs = list(content.get('questions', []))
    i = next((n for n, x in enumerate(qs) if x.get('id') == question_id), None)
    if i is None or action not in ('delete', 'up', 'down'):
        raise HTTPException(404)
    if action == 'delete':
        qs.pop(i)
    elif action == 'up' and i > 0:
        qs[i - 1], qs[i] = qs[i], qs[i - 1]
    elif action == 'down' and i < len(qs) - 1:
        qs[i + 1], qs[i] = qs[i], qs[i + 1]
    content['questions'] = qs
    _save(q, content)
    audit(db, request, user, 'quiz_edit', f'quiz:{q.key}', question=question_id, action=action)
    db.commit()
    return back(f'/teacher/author/{qid}', request, f'Question {question_id}: {action} done.')


@router.post('/author/{qid}/json')
def json_save(qid: int, request: Request, text: str = Form(''), user=Depends(require_staff), db: Session = Depends(get_db)):
    q = editable(db, qid)
    try:
        content = json.loads(text)
    except ValueError as e:
        return back(f'/teacher/author/{qid}#json', request, f'Not valid JSON: {e}', 'error')
    errors, _ = quizfmt.validate(content, q.kind)
    if errors:
        return back(f'/teacher/author/{qid}#json', request, 'Not saved: ' + '; '.join(errors[:8]), 'error')
    _save(q, content)
    q.set_no = int(content.get('set') or 0)
    audit(db, request, user, 'quiz_edit', f'quiz:{q.key}', part='json')
    db.commit()
    return back(f'/teacher/author/{qid}', request, 'Saved from JSON.')


@router.post('/quiz/{qid}/copy')
def copy_quiz(qid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    """An editable copy of any quiz of this course (figures copied too). The copy is locked."""
    src = scoped(db, Quiz, qid, 'staff')
    if not src:
        raise HTTPException(404)
    content = json.loads(json.dumps(src.content))
    content['title'] = (content.get('title') or src.title)[:290] + ' (copy)'
    q = _create(db, content, 'portal', user, request)
    for x in content.get('questions', []):
        path = figure_file(src, x) if x.get('figure') else None
        if path:
            dest = os.path.join(config.UPLOAD_DIR, '_figures', str(q.id), x['figure']['src'])
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            shutil.copyfile(path, dest)
    audit(db, request, user, 'quiz_copy', f'quiz:{q.key}', source=src.key)
    db.commit()
    return back(f'/teacher/author/{q.id}', request, 'Editable copy made (locked).')


# ---------------- import ----------------

@router.get('/author-import')
def import_page(request: Request, user=Depends(require_staff)):
    return render(request, 'teacher/author_import.html', user=user)


@router.get('/author-import/question-bank.xlsx')
def bank_template(user=Depends(require_staff)):
    return Response(authoring.bank_template(), media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                    headers={'Content-Disposition': 'attachment; filename="question-bank-template.xlsx"'})


@router.post('/author-import')
async def import_quiz(request: Request, file: UploadFile = File(...), figures: list[UploadFile] = File(default=[]),
                      user=Depends(require_staff), db: Session = Depends(get_db)):
    raw = await file.read(5_000_001)
    name = (file.filename or '').lower()
    if len(raw) > 5_000_000:
        return render(request, 'teacher/author_import.html', user=user, errors=['The file is larger than 5 MB.'], status_code=400)
    if name.endswith('.xlsx'):
        content, errors = authoring.quiz_from_bank(raw)
    elif name.endswith('.json'):
        try:
            content, errors = json.loads(raw.decode('utf-8-sig')), []
        except ValueError as e:
            content, errors = None, [f'not valid JSON: {e}']
    else:
        content, errors = None, ['Upload a quiz .json file (format 2) or the .xlsx question bank.']
    if content is not None and not errors:
        content.setdefault('format', 2)
        errors, _ = quizfmt.validate(content)
        if content.get('week') and isinstance(content['week'], int) and content['week'] > policy.n_units():
            errors.append(f'"week" is {content["week"]} but this course has {policy.n_units()}')
    figs = {f.filename: f for f in figures if f.filename}
    needed = {x['figure']['src'] for x in (content or {}).get('questions', []) if isinstance(x, dict) and x.get('figure')}
    missing = [s for s in needed if os.path.basename(s) not in figs]
    if content is not None and not errors and missing:
        errors.append('figures missing: upload ' + ', '.join(sorted(os.path.basename(s) for s in missing)) + ' with the quiz')
    if errors:
        return render(request, 'teacher/author_import.html', user=user, errors=errors, filename=file.filename, status_code=400)
    q = _create(db, content, 'import', user, request)
    for src in needed:
        f = figs[os.path.basename(src)]
        data = await f.read(2_000_001)
        if not next((e for m, e in IMG.items() if data.startswith(m)), None) or len(data) > 2_000_000:
            db.rollback()
            return render(request, 'teacher/author_import.html', user=user, errors=[f'{f.filename}: figures must be PNG, JPEG, GIF or WebP under 2 MB'],
                          status_code=400)
        dest = os.path.abspath(os.path.join(config.UPLOAD_DIR, '_figures', str(q.id), src))
        if not dest.startswith(os.path.abspath(os.path.join(config.UPLOAD_DIR, '_figures', str(q.id))) + os.sep):
            raise HTTPException(400)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, 'wb') as fh:
            fh.write(data)
    audit(db, request, user, 'quiz_import', f'quiz:{q.key}', file=file.filename, questions=len(content.get('questions', [])))
    db.commit()
    return back(f'/teacher/author/{q.id}', request, f'Imported {len(content["questions"])} questions (locked). Check them, then unlock the quiz.')
