"""Command line for the server operator.

  python -m app.cli sync                       import quizzes from CONTENT_DIR (new ones arrive locked)
  python -m app.cli create-user --role admin --username NAME --email EMAIL --name "Full Name"
        creates the account with a random password and prints ONE line "username<TAB>password" to stdout:
        redirect it straight into a root-only file, never to a terminal you share.
  python -m app.cli reset-password --username NAME     same output format
  python -m app.cli list-staff
  python -m app.cli mfa-reset --username NAME      2.12.15 break-glass: removes the account's second factor and recovery
        codes and ends its sessions (for the owner admin locked out of their authenticator); audited as mfa_reset_cli
  python -m app.cli depcheck-notify                 2.12.16: after deploy/depcheck.sh wrote status/depcheck.json, email the
        owner admin if a new vulnerability or a newly released fix appeared (nothing when the result is unchanged)
  python -m app.cli rotate-keys [--dry-run]        2.12.17: seal every two-step secret and stored AI key again with the first
        key in AI_KEY_KEK (after putting a new key first; old keys still open until they are removed). Prints counts only.
"""
import argparse
import sys

from sqlalchemy import func, select

from .db import SessionLocal
from .models import User
from .security import audit, hash_password, random_password
from .sync import sync


def main(argv=None):
    p = argparse.ArgumentParser(prog='app.cli')
    sub = p.add_subparsers(dest='cmd', required=True)
    sub.add_parser('sync')
    c = sub.add_parser('create-user')
    c.add_argument('--role', choices=('admin', 'faculty', 'student'), required=True, help='primary role')
    c.add_argument('--roles', default='', help='every role, comma separated, e.g. admin,faculty,student')
    c.add_argument('--preview', action='store_true', help='mark the student record as staff preview (left out of statistics)')
    c.add_argument('--username', required=True)
    c.add_argument('--email', default=None)
    c.add_argument('--name', required=True)
    c.add_argument('--student-id', default=None)
    c.add_argument('--if-missing', action='store_true', help='do nothing (and print nothing) if the username exists')
    r = sub.add_parser('reset-password')
    r.add_argument('--username', required=True)
    sub.add_parser('list-staff')
    m = sub.add_parser('mfa-reset')
    m.add_argument('--username', required=True)
    sub.add_parser('depcheck-notify')
    k = sub.add_parser('rotate-keys')
    k.add_argument('--dry-run', action='store_true')
    args = p.parse_args(argv)
    db = SessionLocal()
    try:
        if args.cmd == 'sync':
            problems = sync(db, log=lambda m: print(m, file=sys.stderr))
            return 1 if problems else 0
        if args.cmd == 'create-user':
            if db.scalar(select(User).where(func.lower(User.username) == args.username.lower())):
                if args.if_missing:
                    return 0
                print(f'username {args.username} already exists', file=sys.stderr)
                return 1
            pw = random_password(16)
            u = User(username=args.username.lower(), email=args.email, full_name=args.name, role=args.role, student_id=args.student_id,
                     roles=sorted({args.role} | {r.strip() for r in args.roles.split(',') if r.strip() in ('admin', 'faculty', 'student')}),
                     is_preview=args.preview,
                     password_hash=hash_password(pw), must_change_password=True)
            db.add(u)
            db.flush()
            from .models import Course
            from . import courses
            course = db.query(Course).order_by(Course.id).first()
            if course:
                for r in list(u.roles):
                    if r in courses.COURSE_ROLES:
                        courses.enrol(db, u, course.id, r, student_id=args.student_id)
            audit(db, None, None, 'user_create_cli', f'user:{u.id}', username=u.username, roles=u.roles, preview=u.is_preview)
            db.commit()
            print(f'{u.username}\t{pw}')
            return 0
        if args.cmd == 'reset-password':
            u = db.scalar(select(User).where(func.lower(User.username) == args.username.lower()))
            if not u:
                print('no such user', file=sys.stderr)
                return 1
            pw = random_password(16)
            u.password_hash, u.must_change_password = hash_password(pw), True
            u.session_version += 1
            audit(db, None, None, 'password_reset_cli', f'user:{u.id}', username=u.username)
            db.commit()
            print(f'{u.username}\t{pw}')
            return 0
        if args.cmd == 'mfa-reset':
            from . import mfa
            from .models import UserSession
            u = db.scalar(select(User).where(func.lower(User.username) == args.username.lower()))
            if not u:
                print('no such user', file=sys.stderr)
                return 1
            mfa.remove(db, u)
            u.session_version += 1
            db.query(UserSession).filter(UserSession.user_id == u.id).delete(synchronize_session=False)
            audit(db, None, None, 'mfa_reset_cli', f'user:{u.id}', username=u.username)
            db.commit()
            print(f'{u.username}\ttwo-step sign-in removed; set it up again at the next sign-in')
            return 0
        if args.cmd == 'rotate-keys':
            from . import mfa
            from .assist import vault
            from .models import AIConnection
            n_mfa = n_ai = bad = 0
            for u in db.scalars(select(User).where(User.mfa_secret.is_not(None))):
                try:
                    n_mfa += mfa.reseal(u)
                except mfa.MfaUnavailable:
                    bad += 1
            mf = vault._fernet()
            for c in db.scalars(select(AIConnection).where(AIConnection.key_enc.is_not(None))):
                try:
                    c.key_enc = mf.rotate(bytes(c.key_enc))
                    n_ai += 1
                except Exception:
                    bad += 1
            if args.dry_run:
                db.rollback()
            else:
                audit(db, None, None, 'keys_rotated_cli', None, mfa=n_mfa, ai=n_ai, unreadable=bad)
                db.commit()
            print(f'two-step secrets: {n_mfa}\tAI keys: {n_ai}\tunreadable: {bad}' + ('\t(dry run: nothing saved)' if args.dry_run else ''))
            return 1 if bad else 0
        if args.cmd == 'depcheck-notify':
            from . import depcheck
            print(depcheck.notify(db))
            return 0
        if args.cmd == 'list-staff':
            for u in db.scalars(select(User).where(User.staff_expr()).order_by(User.username)):
                print(f'{u.username}\t{",".join(u.roles)}\t{u.email or ""}\t{"active" if u.active else "inactive"}')
            return 0
    finally:
        db.close()


if __name__ == '__main__':
    sys.exit(main())
