"""Files that both portals serve: question figures and submitted files, each behind an access check."""
import mimetypes
import urllib.parse

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from .. import logic
from ..db import get_db
from ..models import Attempt, Quiz, SubmissionFile
from ..security import require_user
from ..scope import scoped_any
from ..sync import figure_file

router = APIRouter()


def find_question(content, qid):
    return next((q for q in (content or {}).get('questions', []) if q.get('id') == qid), None)


@router.get('/figure/{quiz_id}/{qid}')
def figure(quiz_id: int, qid: str, attempt: int = 0, user=Depends(require_user), db: Session = Depends(get_db)):
    quiz = scoped_any(db, Quiz, quiz_id)
    if not quiz:
        raise HTTPException(404)
    content = quiz.content
    if attempt:
        a = db.get(Attempt, attempt)
        if not a or a.quiz_id != quiz.id or (a.user_id != user.id and not user.is_grader):
            raise HTTPException(404)
        content = a.snapshot
    elif not user.is_grader and logic.quiz_state(quiz) != 'open':
        raise HTTPException(404)
    q = find_question(content, qid)
    path = figure_file(quiz, q) if q else None
    if not path:
        raise HTTPException(404)
    ctype = 'image/svg+xml' if path.lower().endswith('.svg') else (mimetypes.guess_type(path)[0] or 'application/octet-stream')
    return FileResponse(path, media_type=ctype, headers={'Content-Security-Policy': "default-src 'none'; style-src 'unsafe-inline'"})


def download(f: SubmissionFile):
    name = urllib.parse.quote(f.original_name)
    return FileResponse(logic.file_path(f), media_type='application/octet-stream',
                        headers={'Content-Disposition': f"attachment; filename*=UTF-8''{name}"})


A11Y = {'axe_version': '4.14.1', 'n_pages': 26, 'result': 'no serious or critical violations', 'checked_on': '25 December 2026'}


@router.get('/accessibility')
def accessibility(request: Request):
    """2.12.9 (Q-8): the accessibility statement (public)."""
    from ..web import render
    return render(request, 'accessibility.html', **A11Y)


@router.get('/file/v/{vid}/{idx}')
def get_version_file(vid: int, idx: int, user=Depends(require_user), db: Session = Depends(get_db)):
    """2.12.2 (Q-4): a file of an earlier version: the student who sent it and the course's staff only."""
    import os
    from .. import config
    from ..models import SubmissionVersion
    v = db.get(SubmissionVersion, vid)
    from ..models import Submission
    s = db.get(Submission, v.submission_id) if v else None
    if not s or not 0 <= idx < len(v.files or []):
        raise HTTPException(404)
    staff = user.has('admin') or bool(user.course_roles(s.task.course_id) & {'faculty', 'ta'})
    if s.user_id != user.id and not staff:
        raise HTTPException(404)
    f = v.files[idx]
    path = os.path.abspath(os.path.join(config.UPLOAD_DIR, f.get('stored_name') or ''))
    if not path.startswith(os.path.abspath(config.UPLOAD_DIR) + os.sep) or not os.path.exists(path):
        raise HTTPException(404)
    name = urllib.parse.quote(f.get('original_name') or 'file')
    return FileResponse(path, media_type='application/octet-stream', headers={'Content-Disposition': f"attachment; filename*=UTF-8''{name}"})


@router.get('/file/{file_id}')
def get_file(file_id: int, user=Depends(require_user), db: Session = Depends(get_db)):
    f = scoped_any(db, SubmissionFile, file_id)
    if not f or (f.submission.user_id != user.id and not user.is_grader):
        raise HTTPException(404)
    return download(f)
