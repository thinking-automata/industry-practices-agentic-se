"""Test setup: a fresh PostgreSQL database built by the real migrations, emptied before each test."""
import os
import re
import shutil

import pytest
from sqlalchemy import create_engine, text

os.environ.setdefault('COOKIE_SECURE', '0')
os.environ.setdefault('MFA_REQUIRED', '0')     # 2.12.15: the MFA tests switch it on themselves
os.environ.setdefault('UPLOAD_DIR', '/tmp/uploads')
os.environ.setdefault('HOST_BACKUPS_DIR', '/tmp/host-backups')
os.environ.setdefault('ARCHIVE_DIR', '/tmp/archives')
os.environ.setdefault('HOST_STATUS_FILE', '/tmp/host-status.json')
FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fixtures')
os.environ['CONTENT_DIR'] = os.path.join(FIXTURES, 'content')          # stands in for the public course files
os.environ['ASSESSMENTS_DIR'] = os.path.join(FIXTURES, 'assessments')  # stands in for the private graded quizzes
DB_NAME = os.environ['DATABASE_URL'].rsplit('/', 1)[1]


def _create_db():
    admin = create_engine(os.environ['ADMIN_DATABASE_URL'], isolation_level='AUTOCOMMIT')
    with admin.connect() as c:
        c.execute(text(f'DROP DATABASE IF EXISTS {DB_NAME} WITH (FORCE)'))
        c.execute(text(f'CREATE DATABASE {DB_NAME}'))
    admin.dispose()


_create_db()

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402

command.upgrade(Config(os.path.join(os.path.dirname(__file__), '..', 'alembic.ini')), 'head')

from fastapi.testclient import TestClient  # noqa: E402

from app import config  # noqa: E402
from app.db import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import User  # noqa: E402
from app.security import hash_password  # noqa: E402
from app.sync import sync  # noqa: E402

PASSWORD = 'correct-horse-battery'


@pytest.fixture(autouse=True)
def clean():
    with engine.begin() as c:
        c.execute(text('TRUNCATE ' + ', '.join(t.name for t in Base.metadata.sorted_tables) + ' RESTART IDENTITY CASCADE'))
    shutil.rmtree(config.UPLOAD_DIR, ignore_errors=True)
    from app import policy
    policy.clear()
    from app.models import Course, Term
    s = SessionLocal()
    t = Term(name='2026-27', position=1)
    s.add(t)
    s.flush()
    s.add(Course(code='CSE-AgenticSE', title='Industry Practices in Agentic Software Engineering', department='Department of CSE, MBSTU',
                 institution='MBSTU', term_id=t.id, status='active', join_code='COURSE01',
                 settings={'sync_repo': True, 'signup_default': True, 'partner': 'Orangebd',
                           'digest': {'time': '08:00', 'recipients': ['shamim@orangebd.com'], 'enabled': True, 'last_sent': None}}, branding={}))
    s.commit()
    s.close()
    yield
    policy.clear()


@pytest.fixture
def db():
    s = SessionLocal()
    yield s
    s.close()


def make_user(db, username, role='student', team=None, must_change=False, student_id=None, roles=None, preview=False):
    u = User(username=username, email=f'{username}@example.edu', full_name=username.title(), role=role, team=team,
             roles=roles or [role], is_preview=preview,
             student_id=student_id or (f'ST{abs(hash(username)) % 10 ** 6:06d}' if role == 'student' else None),
             password_hash=hash_password(PASSWORD), must_change_password=must_change)
    db.add(u)
    db.flush()
    from app import courses
    for r in list(u.roles):
        if r in courses.COURSE_ROLES:
            courses.enrol(db, u, 1, r, student_id=u.student_id_default, team=team)
    if 'admin' in u.roles:
        u.roles = sorted(set(u.roles) | {'admin'})
    db.commit()
    return u


@pytest.fixture
def content(db):
    sync(db, log=lambda m: None)
    return db


CSRF = re.compile(r'name="csrf" value="([^"]+)"')


class Client:
    """A browser-like client: logs in, keeps cookies, sends the CSRF token with every form."""

    def __init__(self):
        self.c = TestClient(app, base_url='http://testserver')
        self.token = None

    def get(self, url, **kw):
        r = self.c.get(url, **kw)
        m = CSRF.search(r.text) if r.headers.get('content-type', '').startswith('text/html') else None
        if m:
            self.token = m.group(1)
        return r

    def post(self, url, data=None, files=None, csrf=True, **kw):
        if csrf and not self.token:
            self.get('/login')
        data = dict(data or {})
        if csrf:
            data.setdefault('csrf', self.token)
        r = self.c.post(url, data=data, files=files, follow_redirects=kw.pop('follow_redirects', False), **kw)
        m = CSRF.search(r.text) if r.headers.get('content-type', '').startswith('text/html') else None
        if m:
            self.token = m.group(1)
        return r

    def login(self, username, password=PASSWORD):
        self.get('/login')
        r = self.post('/login', {'username': username, 'password': password})
        self.get('/')
        return r


@pytest.fixture
def client():
    return Client()


@pytest.fixture
def login():
    def _login(username, password=PASSWORD):
        c = Client()
        r = c.login(username, password)
        assert r.status_code == 303, r.text[:500]
        return c
    return _login
