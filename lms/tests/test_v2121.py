"""2.12.1 (Q-6): teachers add files and links to a week; students see them, mark them done; required ones go to To-do."""
import io
import zipfile
from datetime import timedelta

from sqlalchemy import select

from app import policy
from app.models import AuditLog, CourseResource, ProgressMark, now
from conftest import make_user

PDF = b'%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n'


def _docx():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        z.writestr('[Content_Types].xml', '<Types/>')
        z.writestr('word/document.xml', '<w:document/>')
    return buf.getvalue()


def _add(te, **kw):
    data = {'week': '1', 'title': kw.pop('title', ''), 'source': kw.pop('source', 'file'), 'url': kw.pop('url', ''),
            **({'required': '1'} if kw.pop('required', False) else {})}
    files = [('upload', kw.pop('file'))] if 'file' in kw else None
    return te.post('/teacher/materials', data, files=files)


def test_teacher_adds_a_file_and_a_link_students_see_them_with_size(content, login):
    stu = make_user(content, 'stu')
    make_user(content, 'teach', role='faculty')
    te = login('teach')
    _add(te, title='Lecture 1 slides', file=('lecture-1.pdf', PDF, 'application/pdf'), required=True)
    _add(te, source='link', url='https://www.youtube.com/watch?v=abc123', title='Intro video')
    rows = list(content.scalars(select(CourseResource).order_by(CourseResource.id)))
    assert [(r.kind, r.required) for r in rows] == [('file', True), ('video', False)]
    s = login('stu')
    page = s.get('/student/week/1').text
    assert 'Lecture 1 slides' in page and 'PDF · 1 KB' in page and 'YouTube video' in page                # AC1, AC4
    assert 'Required' in page and 'Optional' in page
    r = s.get(f'/resource/{rows[0].id}')
    assert r.status_code == 200 and r.content == PDF and r.headers['content-type'] == 'application/pdf'
    assert r.headers['x-content-type-options'] == 'nosniff'
    assert s.get(f'/resource/{rows[1].id}', follow_redirects=False).headers['location'] == 'https://www.youtube.com/watch?v=abc123'
    assert 'Lecture 1 slides' in s.get('/student').text                                                    # required: in To-do
    assert 'Intro video' not in s.get('/student').text                                                     # optional: not
    assert content.scalar(select(AuditLog).where(AuditLog.action == 'resource_add'))


def test_mark_done_removes_it_from_todo(content, login):
    stu = make_user(content, 'stu')
    make_user(content, 'teach', role='faculty')
    _add(login('teach'), title='Reading: chapter 2', file=('ch2.pdf', PDF, 'application/pdf'), required=True)
    r = content.scalar(select(CourseResource))
    s = login('stu')
    s.post('/student/week/1/mark', {'key': f'res:{r.id}'})                                                # AC2
    assert content.scalar(select(ProgressMark).where(ProgressMark.user_id == stu.id, ProgressMark.key == f'res:{r.id}'))
    assert 'Reading: chapter 2' not in s.get('/student').text
    assert 'Mark as not done' in s.get('/student/week/1').text
    assert s.post('/student/week/2/mark', {'key': f'res:{r.id}'}).status_code == 404                     # wrong week
    assert s.post('/student/week/1/mark', {'key': 'res:999999'}).status_code == 404


def test_only_allowed_types_checked_by_content(content, login):
    make_user(content, 'teach', role='faculty')
    te = login('teach')
    for name, data in (('x.exe', b'MZ...'), ('page.html', b'<script>alert(1)</script>'), ('pic.svg', b'<svg/>'),
                       ('fake.pdf', b'<html>not a pdf</html>'), ('fake.docx', b'PK\x03\x04garbage'), ('empty.pdf', b'')):
        _add(te, file=(name, data, 'application/octet-stream'))
    assert content.scalar(select(CourseResource)) is None                                                  # AC3
    _add(te, file=('notes.docx', _docx(), 'application/octet-stream'))
    _add(te, file=('pic.png', b'\x89PNG\r\n\x1a\n' + b'0' * 20, 'image/png'))
    assert sorted(r.original_name for r in content.scalars(select(CourseResource))) == ['notes.docx', 'pic.png']
    _add(te, source='link', url='javascript:alert(1)')
    _add(te, source='link', url='ftp://example.org/x')
    assert content.scalar(select(CourseResource).where(CourseResource.kind != 'file')) is None


def test_access_and_removal(content, login):
    make_user(content, 'stu')
    make_user(content, 'teach', role='faculty')
    make_user(content, 'helper', role='ta')
    te = login('teach')
    _add(te, title='Slides', file=('s.pdf', PDF, 'application/pdf'))
    r = content.scalar(select(CourseResource))
    assert login('helper').post('/teacher/materials', {'week': '1', 'source': 'link', 'url': 'https://example.org'}).status_code == 403
    assert 'Slides' in login('helper').get('/teacher/materials').text                                    # TAs can see the list
    te.post(f'/teacher/materials/{r.id}/remove')
    s = login('stu')
    assert s.get(f'/resource/{r.id}').status_code == 404 and 'Slides' not in s.get('/student/week/1').text
    assert login('teach').get('/resource/999999').status_code == 404
