"""2.3: search and the command palette (Ctrl+K / Cmd+K). Results are built only from what the signed-in person can already
open: their own courses, the current course's pages for their role there, and (admins) people, courses and terms. A student
never gets another student's name, a hidden quiz or a staff page from here."""
from sqlalchemy import or_, select

from . import config, ctx, policy
from .models import Course, Term, User

ACTIONS = {
    'student': [('Open team formation', '/student/team', 'team choose create invite'), ('View my invitations', '/notifications?show=action', 'invitation team'),
                ('Continue a reflection', '/reflections', 'reflection write'), ('View my progress', '/student/progress', 'analytics grades results'),
                ('My timeline', '/timeline', 'calendar deadlines dates'), ('Learning materials', '/materials', 'week lecture reading'),
                ('My assignments', '/student/tasks', 'submit task'), ('Ask a question', '/discussions', 'discussion forum help'),
                ('Read my feedback', '/student/feedback', 'teacher feedback')],
    'staff': [('Review pending submissions', '/teacher/grading', 'grade mark'), ('View student analytics', '/teacher/analysis?scope=student', 'individual student analytics'),
              ('View team analytics', '/teacher/analysis?scope=team&view=teams', 'team analytics'), ('Course analytics', '/teacher/analysis?scope=course', 'overview'),
              ('Create an announcement', '/teacher/announcements', 'post message'), ('New assignment', '/teacher/tasks', 'task create'),
              ('Manage teams', '/teacher/teams', 'team formation rules'), ('Manage students', '/teacher/students', 'enrol roster'),
              ('Review reflections', '/teacher/forms', 'reflection feedback'), ('Course setup', '/teacher/course', 'settings weeks calendar')],
    'admin': [('Manage users and roles', '/admin/people', 'people accounts'), ('Manage courses', '/admin/courses', 'offerings faculty'),
              ('Academic terms', '/admin/terms', 'semester dates'), ('Enrol from a spreadsheet', '/admin/bulk', 'bulk import'),
              ('Email delivery log', '/admin/email', 'mail failed'), ('Audit history', '/admin/audit', 'log'), ('System and backups', '/admin/system', 'health'),
              ('Demo Experience Centre', '/admin/demo', 'demo presentation training')],
    'all': [('Notifications', '/notifications', 'bell alerts'), ('Help and guided tour', '/help', 'tour onboarding'), ('My courses', '/courses', 'switch course')],
}


def _hit(q, *texts):
    return all(any(w in (t or '').lower() for t in texts) for w in q.split())


def run(db, user, q, limit=24):
    q = ' '.join((q or '').lower().split())[:80]
    out = []

    def add(group, label, url, sub=''):
        if len(out) < limit:
            out.append({'group': group, 'label': label, 'url': url, 'sub': sub})
    cid = ctx.course_id()
    roles = user.course_roles() if cid else set()
    is_staff_here = bool(roles & {'faculty', 'ta'}) or user.has('admin')
    kinds = ['all'] + (['student'] if 'student' in roles else []) + (['staff'] if cid and is_staff_here else []) + (['admin'] if user.has('admin') else [])
    for k in kinds:
        for label, url, words in ACTIONS[k]:
            if url.startswith('/admin/demo') and not config.DEMO_CENTRE:      # 2.12.10: the Demo Centre is local only
                continue
            if not q or _hit(q, label, words):
                add('Actions', label, url)
    if not q:
        return out
    from . import courses as C
    for c, rs in C.my_courses(db, user):
        if _hit(q, c.code, c.title):
            add('Courses', f'{c.code} · {c.title}', f'/c/{c.id}?to={"teacher" if set(rs) & {"faculty", "ta"} else "student"}', ', '.join(rs))
    if cid and 'student' in roles:
        from . import forms as F, logic
        from .routes.student import week_quizzes
        for w in policy.units():
            lab = policy.unit_label(w)
            if policy.week_open(w) and _hit(q, lab, f'week {w}'):
                add('This course', lab, f'/student/week/{w}')
        if policy.feature('assignments'):
            for t in logic.tasks_for(db, user):
                if (not t.week or policy.week_open(t.week)) and _hit(q, t.title):
                    add('This course', t.title, f'/student/task/{t.id}', 'assignment')
        if policy.feature('quizzes'):
            for x in week_quizzes(db, user=user):
                if _hit(q, x.title):
                    add('This course', x.title, f'/student/quiz/{x.id}', 'quiz')
        if policy.feature('reflections') or policy.feature('templates'):
            for t in F.templates_for(db):
                if _hit(q, t.title):
                    add('This course', t.title, f'/forms/{t.id}', 'reflection' if t.kind == 'reflection' else 'document')
    if cid and is_staff_here:
        from . import grades, teams
        for s in grades.class_students(db):
            if _hit(q, s.full_name, s.student_id, s.username):
                add('Students', s.full_name, f'/teacher/student/{s.id}', s.student_id or '')
        if policy.feature('teams'):
            for n in teams.names(db):
                if _hit(q, n):
                    add('Teams', n, f'/teacher/analysis?scope=team&view=progress&team={n}', 'team analytics')
        from .models import Quiz, Task
        for x in db.scalars(select(Quiz).where(Quiz.course_id == cid, Quiz.present.is_(True))):
            if _hit(q, x.title):
                add('Assessments', x.title, f'/teacher/quiz/{x.id}', 'quiz')
        for x in db.scalars(select(Task).where(Task.course_id == cid, Task.active.is_(True))):
            if _hit(q, x.title):
                add('Assessments', x.title, f'/teacher/task/{x.id}', 'assignment')
    if user.has('admin'):
        like = f'%{q}%'
        for u in db.scalars(select(User).where(User.demo_env_id.is_(None), or_(User.full_name.ilike(like), User.username.ilike(like), User.email.ilike(like))).limit(8)):
            add('People', u.full_name, f'/admin/people/{u.id}', ', '.join(u.roles or []))
        for c in db.scalars(select(Course).where(Course.demo_env_id.is_(None), or_(Course.code.ilike(like), Course.title.ilike(like))).limit(6)):
            add('All courses', f'{c.code} · {c.title}', f'/admin/courses/{c.id}', c.status)
        for t in db.scalars(select(Term).where(Term.name.ilike(like)).limit(4)):
            add('Terms', t.name, '/admin/terms')
    return out
