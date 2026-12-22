"""Learning materials: the course pages (weeks, figures, journeys) read inside the LMS instead of on GitHub. GET only."""
import mimetypes
import re

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse, Response
from sqlalchemy.orm import Session

from .. import materials as M
from .. import policy
from ..db import get_db
from ..models import Course
from ..security import NoCourse, require_user
from ..web import render

router = APIRouter()

HTML_CSP = ("default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; "
            "frame-ancestors 'self'")
SVG_CSP = "default-src 'none'; style-src 'unsafe-inline'"


def _viewer(request: Request, user, db):
    """(staff?, has repo content?) for the current course; 403 for someone who is not part of it."""
    if not request.state.course_id:
        raise NoCourse()
    staff = bool(user.is_grader or user.has('admin'))
    if not (staff or user.is_student):
        raise HTTPException(403, 'You are not part of this course.')
    from .. import policy as _p
    _p.require_feature('materials')
    course = db.get(Course, request.state.course_id)
    return staff, bool(course and (course.settings or {}).get('sync_repo'))


def week_content(db, course_id):
    """2.4: {week: {title, intro, objectives, lecture, reading, tutorial, practical, team}} stored with the course, or {}."""
    c = db.get(Course, course_id) if course_id else None
    return ((c.settings or {}).get('week_content') or {}) if c else {}


@router.get('/materials/week/{week}')
def materials_week(week: int, request: Request, user=Depends(require_user), db: Session = Depends(get_db)):
    from .. import policy as _p
    staff, _ = _viewer(request, user, db)
    w = week_content(db, request.state.course_id).get(str(week))
    if not w or not (staff or _p.week_open(week)):
        raise HTTPException(404)
    return render(request, 'materials/week.html', week=week, w=w, staff=staff, n=len(week_content(db, request.state.course_id)))


@router.get('/materials')
def materials_index(request: Request, user=Depends(require_user), db: Session = Depends(get_db)):
    staff, has = _viewer(request, user, db)
    data = M.index(staff) if has else {'units': [], 'extra': []}
    if has:                                                 # 2.7.0: a repository course may also keep a week plan in the LMS
        from .. import policy as _p
        wc = week_content(db, request.state.course_id)
        for u in data['units']:
            m = re.search(r'week-(\d+)', u.get('url') or '')
            if m and str(int(m.group(1))) in wc:
                u['plan'] = f'/materials/week/{int(m.group(1))}'
                u['outline'] = bool(wc[str(int(m.group(1)))].get('outline'))
    if not has:                                             # 2.4: a course with its own week content (no repository)
        from .. import policy as _p
        wc = week_content(db, request.state.course_id)
        if wc:
            has = True
            data = {'extra': [], 'units': [{'url': f'/materials/week/{w}', 'title': f'Week {w}: {wc[str(w)]["title"]}', 'open': _p.week_open(w),
                                            'pages': []} for w in sorted(int(k) for k in wc) if staff or _p.week_open(w)]}
    from .. import resources as _RS                         # 2.12.1 (Q-6): files and links added in the LMS
    from .. import policy as _p
    ups = [r for r in _RS.for_course(db, request.state.course_id) if staff or _p.week_open(r.week)]
    uploads = [(w, [r for r in ups if r.week == w]) for w in sorted({r.week for r in ups})]
    return render(request, 'materials/index.html', title='Learning materials', has=has, staff=staff, units=data['units'],
                  extra=data['extra'], course_page='/teacher/course' if staff else '/student/course', uploads=uploads, describe=_RS.describe)


def _crumbs(rel, title):
    out = [{'label': 'Learning materials', 'url': '/materials'}]
    w = M.week_of(rel)
    if w:
        wdir = M.unit_dir(w)
        is_overview = rel in (wdir, wdir + '/README.md')
        out.append({'label': policy.unit_label(w, titled=False), 'url': None if is_overview else M.internal(wdir)})
    out.append({'label': title, 'url': None})
    return out


def _neighbours(rel, staff):
    """Previous / next week links on a week overview."""
    m = re.fullmatch(r'weeks/week-(\d+)(?:/README\.md)?', rel)
    if not m:
        return None, None
    w = int(m.group(1))

    def link(n):
        readme = M.unit_dir(n) + '/README.md'
        if 1 <= n <= policy.n_units() and M.kind(readme) and M.visible(readme, staff):
            return {'label': policy.unit_label(n), 'url': M.internal(M.unit_dir(n))}
        return None
    return link(w - 1), link(w + 1)


@router.get('/materials/{path:path}')
def materials_page(path: str, request: Request, user=Depends(require_user), db: Session = Depends(get_db)):
    staff, has = _viewer(request, user, db)
    if not path.strip('/'):
        return RedirectResponse('/materials', status_code=303)
    rel = M.clean(path)
    k = M.kind(rel) if (has and rel) else None
    if not k or not M.visible(rel, staff):
        raise HTTPException(404)
    if k == 'dir':
        readme = rel + '/README.md'
        if M.kind(readme) == 'md' and M.visible(readme, staff):
            return _page(request, readme, staff, shown_as=rel)
        files = M.listing(rel, staff)
        title = rel.rsplit('/', 1)[-1]
        prev, nxt = _neighbours(rel, staff)
        return render(request, 'materials/page.html', title=title, body=None, files=files, has_h1=False,
                      crumbs=_crumbs(rel, title), prev=prev, next=nxt)
    if k == 'md':
        return _page(request, rel, staff)
    if k == 'html':
        resp = Response(M.html_file(rel), media_type='text/html; charset=utf-8')
        resp.headers['Content-Security-Policy'] = HTML_CSP
        resp.headers['X-Frame-Options'] = 'SAMEORIGIN'
        return resp
    media = mimetypes.guess_type(rel)[0] or 'application/octet-stream'
    if M.ext(rel) in M.TEXT_EXT:
        media = 'text/plain'                    # scripts and code are shown as text, never run as scripts of this site
    if media.startswith('text/'):
        media += '; charset=utf-8'
    resp = FileResponse(M.abspath(rel), media_type=media)
    if M.ext(rel) == '.svg':
        resp.headers['Content-Security-Policy'] = SVG_CSP
    return resp


def _page(request, rel, staff, shown_as=None):
    body, title = M.render_markdown(M.read(rel), rel)
    if not staff:      # links to teacher notes would 404 for students: show the words, not a dead link
        import re as _re
        body = _re.sub(r'<a href="/materials/[^"]*?/(?:session-plan|lab-plan)\.md[^"]*"[^>]*>(.*?)</a>', r'\1 <span class="muted small">(teacher notes)</span>', body)
    prev, nxt = _neighbours(shown_as or rel, staff)
    return render(request, 'materials/page.html', title=title, body=body, files=None, has_h1='<h1' in body,
                  crumbs=_crumbs(shown_as or rel, title), prev=prev, next=nxt)
