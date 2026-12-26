"""2.12.1 (Q-6): teachers add files and links to a week (/teacher/materials); students and staff open them (/resource/<id>)."""
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, RedirectResponse
from sqlalchemy.orm import Session

from .. import policy, resources as RS
from ..ctx import course_id as cid
from ..db import get_db
from ..models import CourseResource
from ..security import audit, csrf_protect, flash, require_staff, require_user
from ..web import render

router = APIRouter(dependencies=[Depends(csrf_protect)])


def _own(db, rid):
    r = db.get(CourseResource, rid)
    if r is None or r.course_id != cid():
        raise HTTPException(404)
    return r


@router.get('/teacher/materials')
def manage_page(request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    items = RS.for_course(db, cid())
    weeks = policy.n_units()
    by_week = {w: [r for r in items if r.week == w] for w in range(1, weeks + 1)}
    from .. import settings
    from ..web import guided_next
    wc = settings.get(db, 'week_content') if 'week_content' in settings.COURSE_KEYS else None
    if wc is None:
        from ..models import Course
        c = db.get(Course, cid())
        wc = (c.settings or {}).get('week_content') or {}
    notes = {w: (wc.get(str(w)) or {}).get('intro') or '' for w in range(1, weeks + 1)}
    return render(request, 'teacher/materials.html', user=user, by_week=by_week, weeks=weeks, describe=RS.describe,
                  limit=policy.UPLOAD_BUDGET_MB, can_edit=user.is_staff, notes=notes, nxt=guided_next(request.query_params.get('next')))


@router.post('/teacher/materials/note')
async def week_note(request: Request, week: int = Form(1), note: str = Form(''), next: str = Form(''), user=Depends(require_staff),
                    db: Session = Depends(get_db)):
    """2.16.1: a short note for students at the top of the week's page (the week's introduction)."""
    from sqlalchemy.orm.attributes import flag_modified
    from ..models import Course
    if not 1 <= week <= policy.n_units():
        raise HTTPException(400)
    c = db.get(Course, cid())
    s = dict(c.settings or {})
    wc = dict(s.get('week_content') or {})
    d = dict(wc.get(str(week)) or {})
    d['intro'] = note.strip()[:2000]
    d.setdefault('objectives', [])
    wc[str(week)] = d
    s['week_content'] = wc
    c.settings = s
    flag_modified(c, 'settings')
    audit(db, request, user, 'week_note', f'course:{c.id}', week=week)
    db.commit()
    policy.clear()
    flash(request, f'Note saved: students see it at the top of {policy.unit_label(week)}.')
    from ..web import guided_next
    return RedirectResponse('/teacher/materials' + (f'?next={quote(guided_next(next))}' if guided_next(next) else '') + '#note', status_code=303)


@router.post('/teacher/materials')
async def add(request: Request, week: int = Form(1), title: str = Form(''), source: str = Form('file'), url: str = Form(''),
              required: str = Form(''), upload: UploadFile | None = File(None), next: str = Form(''), user=Depends(require_staff),
              db: Session = Depends(get_db)):
    from ..web import guided_next
    keep = f'?next={quote(guided_next(next))}' if guided_next(next) else ''    # 2.16.2: stay on the way back to the guided setup
    if not user.is_staff:
        raise HTTPException(403)
    if not 1 <= week <= policy.n_units():
        flash(request, 'Choose a week.', 'error')
        return RedirectResponse(f'/teacher/materials{keep}', status_code=303)
    title = title.strip()[:200]
    r = CourseResource(course_id=cid(), week=week, title=title, required=bool(required), created_by=user.id)
    has_file = upload is not None and bool(upload.filename)
    if source == 'file' and not has_file and url.strip():      # 2.12.12: a link typed in while "A file" stayed selected
        source = 'link'
    elif source == 'link' and not url.strip() and has_file:     # and the other way round
        source = 'file'
    if source == 'file' and not has_file:
        flash(request, 'Nothing was added: choose a file, or paste a web address under "Link (if adding a link)".', 'error')
        return RedirectResponse(f'/teacher/materials{keep}#w{week}', status_code=303)
    if source == 'file':
        data = await upload.read(RS.max_bytes() + 1) if upload is not None else b''
        name = (upload.filename if upload is not None else '') or ''
        err = RS.check_file(name, data)
        if err:
            flash(request, err, 'error')
            return RedirectResponse(f'/teacher/materials{keep}#w{week}', status_code=303)
        r.kind, r.original_name, r.size = 'file', name[-255:], len(data)
        r.stored_name, r.sha256 = RS.store(cid(), name, data)
        r.title = r.title or name.rsplit('.', 1)[0][:200]
    else:
        try:
            r.kind = RS.link_kind(url)
        except ValueError as e:
            flash(request, str(e), 'error')
            return RedirectResponse(f'/teacher/materials{keep}#w{week}', status_code=303)
        r.url = url.strip()
        r.title = r.title or RS.KIND_LABEL[r.kind]
    db.add(r)
    db.flush()
    audit(db, request, user, 'resource_add', f'resource:{r.id}', week=week, kind=r.kind, required=r.required, size=r.size)
    db.commit()
    flash(request, f'Added to week {week}: {r.title}.')
    return RedirectResponse(f'/teacher/materials{keep}#w{week}', status_code=303)


@router.post('/teacher/materials/{rid}/required')
def toggle_required(rid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    if not user.is_staff:
        raise HTTPException(403)
    r = _own(db, rid)
    r.required = not r.required
    audit(db, request, user, 'resource_required', f'resource:{r.id}', required=r.required)
    db.commit()
    return RedirectResponse(f'/teacher/materials#w{r.week}', status_code=303)


@router.post('/teacher/materials/{rid}/remove')
def remove(rid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    if not user.is_staff:
        raise HTTPException(403)
    r = _own(db, rid)
    r.active = False                                       # hidden; the file and the students' "done" marks are kept
    audit(db, request, user, 'resource_remove', f'resource:{r.id}', title=r.title)
    db.commit()
    flash(request, f'Removed from week {r.week}: {r.title}.')
    return RedirectResponse(f'/teacher/materials#w{r.week}', status_code=303)


@router.get('/resource/{rid}')
def open_resource(rid: int, request: Request, user=Depends(require_user), db: Session = Depends(get_db)):
    r = db.get(CourseResource, rid)
    if r is None or not r.active:
        raise HTTPException(404)
    roles = user.course_roles(r.course_id)
    staff = user.has('admin') or bool(roles & {'faculty', 'ta'})
    if not staff and not ('student' in roles and r.course_id == cid() and policy.feature('materials') and policy.week_open(r.week)):
        raise HTTPException(404)
    if r.kind != 'file':
        return RedirectResponse(r.url, status_code=303)
    try:
        path = RS.path_of(r)
    except FileNotFoundError:
        raise HTTPException(404)
    ext = RS.ext_of(r)
    return FileResponse(path, media_type=RS.TYPES.get(ext, 'application/octet-stream'), filename=r.original_name,
                        content_disposition_type='inline' if ext in RS.INLINE else 'attachment',
                        headers={'X-Content-Type-Options': 'nosniff', 'Cache-Control': 'private, max-age=3600',
                                 'Content-Security-Policy': "default-src 'none'; style-src 'unsafe-inline'"})
