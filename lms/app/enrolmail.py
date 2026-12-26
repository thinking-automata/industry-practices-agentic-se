"""2.16.0: the email a person gets when they are put into a course (by an administrator, or by a teacher from a student list).

A new account gets a one-time link to choose a password (valid 7 days); an existing account gets a notice with a sign-in link.
Both name the course, the term and the role; a student's email also carries the course join code. Demo accounts are never sent
to a mail server: their mail lands in the demo inbox (mailer.capture_demo), so a demo course can always invite."""
from . import config, jobs
from .security import new_token

ROLE = {'faculty': 'teacher (faculty)', 'ta': 'teaching assistant', 'student': 'student'}
INVITE_DAYS = 7


def can_email(user):
    return bool(user.email) and (config.email_configured() or bool(user.demo_env_id))


def subject(course, role, new):
    return (f'You are invited to {course.code}: {course.title}' if new else f'You were added to {course.code} as {ROLE.get(role, role)}')


def send(db, user, course, role, new, by=None):
    """Queue the email; returns True when it was queued (or captured), False when email cannot reach this person."""
    if not can_email(user):
        return False
    link = f'{config.SITE_URL}/login'
    if new:
        raw = new_token(db, user, 'reset', INVITE_DAYS * 24 * 60, {'invite': True, 'course': course.id})
        db.commit()
        link = f'{config.SITE_URL}/reset?token={raw}'
    jobs.enqueue('app.tasks.send_email', user.email, subject(course, role, new), 'course_invite',
                 {'name': user.full_name, 'username': user.username, 'role': ROLE.get(role, role), 'course_code': course.code,
                  'course_title': course.title, 'term': course.term.name if course.term else '', 'course_id': course.id,
                  'join_code': course.join_code if role == 'student' else '', 'link': link, 'new': new, 'days': INVITE_DAYS,
                  'by': by or ''})
    return True
