"""2.3: first-run guided tours, one per role (student, faculty, admin), shown on that role's home page.

A tour only points at what is on the page: each step names one or more targets (CSS selectors, first match wins) and is
skipped when none is present (a course without teams has no team step). Progress is kept per person and tour in
tour_progress, so a tour finished once is not offered again, "Explore on my own" is remembered, and closing a tour keeps
its place for later. Raise VERSION to offer a changed tour to everyone again. A tour never changes any course record.
"""
from sqlalchemy import select

from .models import TourProgress, now

VERSION = 2          # 2.11.6 (QW-6): new homes and menus, so everyone is offered the updated tour once
HOME = {'/student': 'student', '/teacher': 'faculty', '/admin': 'admin'}
TITLES = {'student': 'your learning workspace', 'faculty': 'your teaching workspace', 'admin': 'academic operations'}
WELCOME = {
    'student': 'Everything for your semester is here. A short tour shows your next activity, your courses and weeks, team formation, your progress and your notifications.',
    'faculty': 'A short tour shows what needs your attention, your quick actions, team formation, reflections and grading, and individual student analytics.',
    'admin': 'A short tour shows the operational alerts, the institution overview and where users, courses, terms, enrolment, email and the audit log are managed.',
}
STEPS = {
    'student': [
        ('[data-tour=home]', 'Your home', 'This is your personal learning workspace: your next step, one To-do list (overdue, this week, later), the latest announcements and feedback.'),
        ('[data-tour=next], [data-tour=team-card]', 'Your next activity', 'The single most useful next step, with the reason it is shown. Continue it with one click.'),
        ('[data-tour=todo]', 'To do', 'Everything waiting for you in one list: overdue first, then this week, then later. "new" marks what changed since your last visit.'),
        ('nav a[href="/timeline"]', 'To do', 'Every date from your course in one list, overdue first. Work that has closed is listed as missed, not overdue. On a phone it is the second button of the bottom bar.'),
        ('nav a[href="/materials"]', 'Weekly learning materials', 'Each week organises its materials, activities and required tasks in one place.'),
        ('nav a[href="/student/tasks"]', 'Assignments and quizzes', 'Instructions, deadlines, your submissions and quiz attempts.'),
        ('[data-tour=team-card], nav a[href="/student/team"]', 'Team formation', 'Choose a free place in a team, create a team, or invite classmates. Your team workspace (meetings, tasks, documents) lives here too.'),
        ('nav a[href="/student/feedback"]', 'Feedback', 'What your teachers and classmates said about your work. Reply to ask about it. Reflections & forms (under More) are the things you fill in.'),
        ('.tabs-more summary, nav a[href="/student/progress"]', 'More, in three groups', 'Communicate (Ask your teacher, Office hours, Discussions), My record (My progress, attendance, peer feedback) and Plan (Reflections & forms, Course info, Plan my week). A phone shows the same groups under More.'),
        ('.tb-lang', 'English or বাংলা', 'অ/EN switches every page between English and বাংলা, on a phone too.'),
        ('.tb-avatar', 'Light or dark', 'Your account menu has Theme: Light, Dark, or System to follow your device.'),
        ('[data-tour=bell]', 'Notifications', 'Team invitations, answers and reminders. Anything that still needs doing stays marked "Action required".'),
        ('[data-tour=search]', 'Search', 'Find a course page, an activity or an action quickly. Keyboard: Ctrl+K (Cmd+K on a Mac).'),
        ('[data-tour=help]', 'Help', 'Guidance, and this tour again whenever you want it. On a phone, Help and Feedback are the first items of More.'),
    ],
    'faculty': [
        ('[data-tour=home]', 'Your teaching workspace', 'Your course at a glance: students, teams, and what needs you.'),
        ('[data-tour=attention]', 'Needs you now', 'Only the exceptions: work to mark, unanswered questions and replies, students at risk or without a team. Each has one button: mark, answer or "Message these students".'),
        ('[data-tour=week]', 'This week', 'Deadlines and quiz windows in the next 7 days, and the Class overview (quizzes and every student, week by week).'),
        ('[data-tour=quick]', 'Create', 'Assignments, quizzes, announcements and learning material start here. Grade exports are on Grading.'),
        ('nav a[href="/teacher/students"]', 'Students', 'Enrolment, IDs and each student\'s full record.'),
        ('nav a[href="/teacher/teams"]', 'Team formation', 'Set the team rules once (sizes, deadline, invitations) and let students choose free places themselves; place the rest in one step.'),
        ('nav a[href="/teacher/forms"]', 'Reflections and feedback', 'Weekly reflections, templates and peer feedback: completion and your feedback.'),
        ('nav a[href="/teacher/grading"]', 'Grading', 'What waits for marking, counted and ordered (not marked and late first). Release provisional TA marks in one step: tick them, or release all from one marker.'),
        ('.tabs-more summary, nav a[href="/teacher/analysis"]', 'Individual student analytics', 'Under More › Class, open Analytics, choose "Individual student", and pick anyone, in a team or not, to see their progress, results, reflections and outstanding work.'),
        ('.tabs-more summary, nav a[href="/teacher/analysis"]', 'Team and course analytics', 'The same explorer with the scope set to Team, Course or Assessment. One view at a time.'),
        ('.tabs-more summary, nav a[href="/teacher/course"]', 'Course setup', 'Under More › Course: weeks, calendar, features and the course\'s rules.'),
        ('[data-tour=bell], [data-tour=help]', 'Notifications and help', 'Notices land in Notifications; Help replays this tour.'),
    ],
    'admin': [
        ('[data-tour=home]', 'Academic operations', 'The institution\'s current terms and offerings at a glance.'),
        ('[data-tour=attention]', 'Requires attention', 'Operational exceptions: sign-ups to approve, offerings without faculty, drafts in the current term, failed emails or jobs, missing backups.'),
        ('[data-tour=overview]', 'Institution overview', 'Active students, faculty and offerings, and whether email and the local AI are on.'),
        ('nav a[href="/admin/people"]', 'Users and roles', 'Everyone\'s account, roles and access; approve sign-ups; reset passwords.'),
        ('.tabs-more summary, nav a[href="/admin/terms"]', 'Academic terms', 'Term names and dates (the one source for every course\'s dates); archive a finished term.'),
        ('nav a[href="/admin/courses"]', 'Courses & terms', 'Add, clone and archive offerings, assign faculty and enrol students. Terms and Bulk setup are under More › Setup.'),
        ('[data-tour=quick]', 'Email and integrations', 'Email delivery and its log, the local AI, system health and backups are one click away here.'),
        ('nav a[href="/admin/audit"]', 'Audit records', 'Every sensitive action, filterable and exportable.'),
        ('nav a[href="/admin/system"]', 'System', 'Health, resources, uploaded-file storage and backups, plus Jobs, the Live grid, Architecture and the Demo Centre.'),
        ('[data-tour=help]', 'Help', 'Documentation, and this tour again whenever you want it.'),
    ],
}


# 2.14.2: the tour's own words (buttons, step counter, welcome) travel with the steps, translated on the server like every page
# string ({n}, {total} and {title} are filled in by tour.js), so tour.js holds no English of its own
UI = {'step': 'Step {n} of {total}', 'previous': 'Previous', 'next': 'Next', 'finish': 'Finish', 'skip': 'Skip tour', 'later': 'Resume later',
      'resume_q': 'Continue the guided tour?', 'paused': 'You paused the tour at step {n}.', 'welcome': 'Welcome to {title}',
      'continue': 'Continue the tour', 'start': 'Start guided tour', 'again': 'Start again', 'explore': 'Explore on my own'}


def texts():
    """Every English tour text, for the Bangla build check (i18n.extract)."""
    out = list(UI.values()) + list(TITLES.values()) + list(WELCOME.values())
    for steps in STEPS.values():
        for _, a, b in steps:
            out += [a, b]
    return out


def eligible(user, tour):
    return {'student': user.is_student, 'faculty': user.is_grader, 'admin': user.has('admin')}.get(tour, False)


def progress(db, user, tour):
    return db.scalar(select(TourProgress).where(TourProgress.user_id == user.id, TourProgress.tour == tour))


def offer(db, user, tour, ask=None):
    """What the home page should do: None, 'welcome' (first visit or a new version), 'resume', or 'start' (asked to replay)."""
    if not eligible(user, tour):
        return None
    if ask == 'start':
        return 'start'
    p = progress(db, user, tour)
    if p is None or p.version < VERSION:
        return 'welcome'
    if p.status == 'started':
        return 'resume'
    return None


def payload(db, user, tour, ask=None):
    o = offer(db, user, tour, ask)
    if not o:
        return None
    p = progress(db, user, tour)
    from .i18n import gettext as _t
    return {'tour': tour, 'offer': o, 'title': _t(TITLES[tour]), 'welcome': _t(WELCOME[tour]), 'version': VERSION,
            'step': p.step if (p and o == 'resume') else 0, 'ui': {k: _t(v) for k, v in UI.items()},
            'steps': [{'target': t, 'title': _t(a), 'text': _t(b)} for t, a, b in STEPS[tour]]}


def record(db, user, tour, action, step=0):
    """action: start | step | complete | skip | later | reset."""
    p = progress(db, user, tour)
    t = now()
    if action == 'reset':
        if p:
            db.delete(p)
        return None
    if p is None:                       # two quick saves from one page must not both insert: insert-or-keep, then lock the row
        from sqlalchemy.dialects.postgresql import insert
        db.execute(insert(TourProgress).values(user_id=user.id, tour=tour, version=VERSION, step=0, status='started', started_at=t,
                                               updated_at=t).on_conflict_do_nothing(constraint='uq_tour_progress_user_tour'))
        p = db.scalar(select(TourProgress).where(TourProgress.user_id == user.id, TourProgress.tour == tour).with_for_update())
    p.version, p.updated_at = VERSION, t
    p.step = max(0, min(int(step or 0), len(STEPS[tour]) - 1))
    if action == 'complete':
        p.status, p.completed_at = 'completed', t
    elif action == 'skip':
        p.status, p.skipped_at = 'skipped', t
    elif action in ('start', 'step', 'later'):
        p.status = 'started'
    return p
