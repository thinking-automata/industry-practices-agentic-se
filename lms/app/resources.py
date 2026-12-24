"""2.12.1 (Q-6): files and links as learning materials, added by teachers to a week (no Git needed; Git sync stays for the
courses that use it).

Files: at most UPLOAD_BUDGET_MB (32 MB), only pdf, pptx, docx, images (png, jpg, gif, webp) and zip. The type is decided by the
file's own first bytes, not by its name or the browser's claim, and it must agree with the extension. SVG and HTML are never
accepted (they can carry scripts). Served with the type we decide, nosniff, and as a download except PDF and images.
Links: http(s) only; YouTube and Google Drive links are labelled as such (never embedded)."""
import hashlib
import os
import re
import uuid
from urllib.parse import urlparse

from sqlalchemy import select

from . import config, policy
from .models import CourseResource, ProgressMark

TYPES = {'pdf': 'application/pdf',
         'pptx': 'application/vnd.openxmlformats-officedocument.presentationml.presentation',
         'docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
         'zip': 'application/zip', 'png': 'image/png', 'jpg': 'image/jpeg', 'jpeg': 'image/jpeg', 'gif': 'image/gif', 'webp': 'image/webp'}
LABEL = {'pdf': 'PDF', 'pptx': 'Slides', 'docx': 'Word', 'zip': 'ZIP', 'png': 'Image', 'jpg': 'Image', 'jpeg': 'Image', 'gif': 'Image', 'webp': 'Image'}
INLINE = {'pdf', 'png', 'jpg', 'jpeg', 'gif', 'webp'}
KIND_LABEL = {'file': 'File', 'link': 'Link', 'video': 'YouTube video', 'drive': 'Google Drive'}
BIG = 5 * 1024 * 1024                  # from this size the page says so before download (low-data users)


def max_bytes():
    return policy.UPLOAD_BUDGET_MB * 1024 * 1024


def sniff(data):
    """The type from the first bytes: 'pdf' | 'zipfamily' | 'png' | 'jpg' | 'gif' | 'webp' | None."""
    if data[:5] == b'%PDF-':
        return 'pdf'
    if data[:4] in (b'PK\x03\x04', b'PK\x05\x06'):
        return 'zipfamily'
    if data[:8] == b'\x89PNG\r\n\x1a\n':
        return 'png'
    if data[:3] == b'\xff\xd8\xff':
        return 'jpg'
    if data[:6] in (b'GIF87a', b'GIF89a'):
        return 'gif'
    if data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        return 'webp'
    return None


def check_file(name, data):
    """None when the file may be kept, else the reason (shown to the teacher)."""
    ext = (name or '').rsplit('.', 1)[-1].lower() if '.' in (name or '') else ''
    if ext not in TYPES:
        return ('Only PDF, PowerPoint (.pptx), Word (.docx), images (PNG, JPG, GIF, WebP) and ZIP files can be added. '
                'For another kind of file, put it on Google Drive and add the link instead.')
    if not data:
        return 'The file is empty.'
    if len(data) > max_bytes():
        return f'The file is larger than {policy.UPLOAD_BUDGET_MB} MB. Put it on Google Drive and add the link instead.'
    got = sniff(data)
    want = 'zipfamily' if ext in ('pptx', 'docx', 'zip') else ('jpg' if ext == 'jpeg' else ext)
    if got != want:
        return f'This file does not look like a real .{ext} file, so it was not added.'
    if ext in ('pptx', 'docx'):
        import io
        import zipfile
        try:
            names = zipfile.ZipFile(io.BytesIO(data)).namelist()
        except zipfile.BadZipFile:
            return f'This .{ext} file is damaged.'
        if '[Content_Types].xml' not in names or not any(n.startswith('ppt/' if ext == 'pptx' else 'word/') for n in names):
            return f'This file does not look like a real .{ext} file, so it was not added.'
    return None


def link_kind(url):
    """'video' | 'drive' | 'link' for an http(s) URL; ValueError otherwise."""
    url = (url or '').strip()
    p = urlparse(url)
    if p.scheme not in ('http', 'https') or not p.netloc or len(url) > 500 or re.search(r'\s', url):
        raise ValueError('Give a full web address that starts with https://')
    host = p.netloc.lower().split(':')[0]
    if host in ('youtu.be', 'youtube.com', 'www.youtube.com', 'm.youtube.com'):
        return 'video'
    if host in ('drive.google.com', 'docs.google.com'):
        return 'drive'
    return 'link'


def store(course_id, name, data):
    ext = name.rsplit('.', 1)[-1].lower()
    rel = f'_materials/{course_id}/{uuid.uuid4().hex}.{ext}'
    path = os.path.join(config.UPLOAD_DIR, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as fh:
        fh.write(data)
    return rel, hashlib.sha256(data).hexdigest()


def path_of(r):
    base = os.path.abspath(os.path.join(config.UPLOAD_DIR, '_materials'))
    p = os.path.abspath(os.path.join(config.UPLOAD_DIR, r.stored_name or ''))
    if not p.startswith(base + os.sep):
        raise FileNotFoundError(r.stored_name)
    return p


def ext_of(r):
    return (r.original_name or '').rsplit('.', 1)[-1].lower()


def describe(r):
    """'PDF · 2.4 MB' | 'YouTube video' | 'Link · example.org'."""
    if r.kind == 'file':
        return f'{LABEL.get(ext_of(r), "File")} · {human_size(r.size or 0)}'
    if r.kind == 'link':
        return 'Link · ' + urlparse(r.url or '').netloc
    return KIND_LABEL.get(r.kind, 'Link')


def human_size(n):
    if n >= 1024 * 1024:
        return f'{n / 1024 / 1024:.1f} MB'
    return f'{max(1, round(n / 1024))} KB'


def for_course(db, course_id, week=None, active_only=True):
    q = select(CourseResource).where(CourseResource.course_id == course_id)
    if active_only:
        q = q.where(CourseResource.active.is_(True))
    if week is not None:
        q = q.where(CourseResource.week == week)
    return list(db.scalars(q.order_by(CourseResource.week, CourseResource.required.desc(), CourseResource.position, CourseResource.id)))


def mark_key(r):
    return f'res:{r.id}'


def done_keys(db, user, course_id):
    return {m.key for m in db.scalars(select(ProgressMark).where(ProgressMark.course_id == course_id, ProgressMark.user_id == user.id,
                                                                  ProgressMark.key.like('res:%')))}


def required_todo(db, user, course_id):
    """Required materials in open weeks that this student has not marked done (for the To-do list)."""
    done = done_keys(db, user, course_id)
    return [r for r in for_course(db, course_id) if r.required and policy.week_open(r.week) and mark_key(r) not in done]
