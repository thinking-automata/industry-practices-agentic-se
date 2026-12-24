"""The presenter's guided walkthrough: each step switches to a persona and opens a real page (no slides)."""
import re

# 2.12.10: two journeys for recording. The steps are not a list on an LMS page: while a journey runs, an overlay in a corner
# shows the current step with Back and Next, so the recorded page is the real LMS page.
# 2.12.13 (videos v2): full feature coverage, student S1-S26 and teacher T1-T23 (docs/demo/DEMO-SCENARIOS.md). A path may
# name a demo item by key, filled in when the step opens (ids change with every stage load): {task:a1}, {quiz:3} (graded quiz
# number), {practice}, {practice-attempt} (Alex's), {charter} (the team charter form), {student:ethan}, {peer} (the open
# peer-feedback form). persona key, path, title, what to show
JOURNEYS = {
    'student': ('Student journey: from first sign-in to a working semester', [
        # Ava: onboarding and team formation
        ('ava', '/student', 'S1 · First sign-in', 'Ava signs in for the first time: a welcome dialog offers a short guided tour of the course.'),
        ('ava', '/student', 'S2 · Home: what to do now', 'One next activity, the to-do list ordered by urgency, the latest announcements and recent feedback.'),
        ('ava', '/student/course', 'S3 · The course and its teachers', 'Course details and the teaching staff; with one account Ava can switch between all her courses.'),
        ('ava', '/student/week/6', 'S4 · A week, step by step', 'Objectives, files and links; each "Mark as done" tick moves the week\'s progress bar.'),
        ('ava', '/materials', 'S5 · Learning materials', 'Every week\'s files and links in one place; required items stay on the to-do list until marked done.'),
        ('ava', '/student/team#matrix', 'S6 · Find a team', 'The team matrix shows free, taken and locked places: Ava picks a free place and confirms.'),
        ('ava', '/student/team', 'S7 · Her team', 'Members and roles; Ava invites a classmate, who gets the invitation under Notifications.'),
        ('ava', '/team/meetings', 'S8 · Team workspace', 'Meetings with agenda, attendance and minutes that become tasks, the team task board and the team charter.'),
        # Alex: a mid-semester view
        ('alex', '/student/task/{task:a1}', 'S9 · Assignments and feedback', 'Alex submits work with a file; a marked assignment shows the scored rubric and the teacher\'s feedback, and he can reply.'),
        ('alex', '/student/task/{task:a2}', 'S10 · Returned for revision', 'The teacher returned Assignment 02 with a note and Alex\'s own new due date; the earlier version is kept.'),
        ('alex', '/student/quiz/{quiz:3}', 'S11 · A graded quiz', 'Alex takes this week\'s quiz and submits; results appear when the teacher releases them, as for Quiz 02.'),
        ('alex', '/student/attempt/{practice-attempt}', 'S12 · Practice and "Explain my mistake"', 'Practice sets can be retried freely; for a wrong answer the AI explains the mistake.'),
        ('alex', '/reflections', 'S13 · Weekly reflection', 'The reflection saves itself as Alex types and keeps versions; the check-in asks how the course is going.'),
        ('alex', '/feedback', 'S14 · Peer and team feedback', 'Alex rates each teammate; the recipient sees the feedback without knowing who wrote it.'),
        ('alex', '/discussions', 'S15 · Discussions', 'Questions by week, answered ones marked, and threads only Alex\'s team can see.'),
        ('alex', '/messages', 'S16 · Ask your teacher', 'A private question to the teaching team and the teacher\'s reply, with the expected reply time.'),
        ('alex', '/office-hours', 'S17 · Office hours', 'Alex books a published slot in one click; the calendar feed in My account adds bookings to his calendar.'),
        ('alex', '/attendance', 'S18 · Attendance', 'In class Alex types the 4-digit code the teacher shows; his attendance history is below.'),
        ('alex', '/student/progress', 'S19 · My progress', 'Results week by week next to the class median, and what is still missing.'),
        ('alex', '/record', 'S20 · Student record', 'The full record of marks and feedback, also as a PDF transcript.'),
        ('alex', '/assistant/settings', 'S21 · Set up the AI assistant', 'Connect a personal OpenRouter key: free models only, a $0 limit, consent, which features may use AI, and Automatic model choice.'),
        ('alex', '/assistant/summary', 'S22 · Summarise my day', 'The LMS lists the facts on its own; with AI on, the assistant words them as a short summary.'),
        ('alex', '/assistant/plan', 'S23 · Plan my week', 'The assistant turns deadlines and free time into a plan for the week.'),
        ('alex', '/assistant', 'S24 · Ask the LMS assistant', 'Questions in English or Bangla; the answer uses the page Alex is on and links to its sources.'),
        ('alex', '/notifications', 'S25 · Notifications', 'The bell collects everything new; email preferences can be set per category.'),
        ('alex', '/help', 'S26 · Search, help and language', 'Ctrl+K searches the whole LMS; Help, the বাংলা switch and the accessibility statement are always one click away.'),
    ]),
    'teacher': ('Teacher journey: from course setup to insight', [
        ('coord', '/teacher', 'T1 · Teacher home', 'What needs Dr Rahman now, this week, quick create, the start-here checklist and the guided tour.'),
        ('coord', '/teacher/course/guided', 'T2 · Set up the course', 'Guided setup or an Excel import: weeks and holidays, outcomes, assessment weights, expected reply time.'),
        ('coord', '/teacher/course#defaults', 'T3 · AI for this course', 'One switch: Off, Teachers only, or Teachers and students; Advanced switches per feature.'),
        ('coord', '/assistant/settings', 'T4 · Her own AI connection', 'Her personal key, Automatic model choice and the $0 guarantee: only free models are ever used.'),
        ('coord', '/teacher/students', 'T5 · Students', 'The roster: add one student, import a CSV, share the join code; sign-ups wait for approval.'),
        ('coord', '/teacher/materials', 'T6 · Files and links', 'Add a file or a link to a week, required or optional; course repositories can be synced too.'),
        ('coord', '/teacher/announcements', 'T7 · Announcements', 'To everyone or one team, with an optional email.'),
        ('coord', '/teacher/task/{task:a3}/rubric', 'T8 · Assignments and rubrics', 'A structured rubric from a template, each criterion tagged with course outcomes.'),
        ('coord', '/teacher/quizzes', 'T9 · Quizzes', 'Write questions here or import Excel or JSON; lock and release; AI drafts quiz questions for review.'),
        ('ta1', '/teacher/grading', 'T10 · Teaching assistant marking', 'Sarah marks her tutorial group with rubric levels and her comment bank; marks stay provisional.'),
        ('coord', '/teacher/grading', 'T11 · Review and release', 'Dr Rahman releases the provisional marks; an AI feedback draft is advisory; work can be returned for revision.'),
        ('coord', '/teacher/student/{student:ethan}', 'T12 · Quiz attempts', 'Void an attempt with a reason, restore it, or grant an extra attempt.'),
        ('coord', '/teacher/overall', 'T13 · Gradebook', 'Weighted categories and the overall grade, with XLSX and CSV export.'),
        ('coord', '/teacher/teams', 'T14 · Teams', 'Formation rules, the matrix, students without a team, and exceptions: move a student or lock one team.'),
        ('coord', '/teacher/attendance', 'T15 · Attendance', 'Open a session and show the code; tap only the exceptions; totals per student.'),
        ('coord', '/teacher/office-hours', 'T16 · Office hours', 'Publish slots and see who booked.'),
        ('coord', '/teacher/messages', 'T17 · Messages', 'Unanswered questions first; reply, or message the students who match a condition.'),
        ('coord', '/discussions', 'T18 · Moderating discussions', 'Pin, lock and mark answered; the number of unanswered questions is always visible.'),
        ('coord', '/teacher/forms', 'T19 · Reflections and peer feedback', 'Feedback on reflections, the class check-in totals and the peer-feedback results.'),
        ('coord', '/teacher/analysis?scope=course', 'T20 · Analytics', 'The class, one team or one student; the at-risk list gives its reasons and exports as CSV.'),
        ('coord', '/teacher/analysis?scope=student', 'T21 · AI explains the numbers', 'The AI words an explanation of the analytics; similarity checks and AI assessment stay advisory.'),
        ('coord', '/assistant/summary', 'T22 · Teaching summary and assistant', 'The LMS\'s own summary of the teaching week, and the assistant chat for teachers.'),
        ('coord', '/teacher/course#digest', 'T23 · Reminders and digest', 'Automatic reminders to students and the teacher\'s email digest.'),
    ]),
}

TOKEN = re.compile(r'\{([a-z-]+)(?::([a-z0-9.]+))?\}')


def step(journey, n):
    """(persona key, path, title, text) of step n (1-based), or None."""
    j = JOURNEYS.get(journey)
    return j[1][n - 1] if j and 1 <= n <= len(j[1]) else None


def resolve(db, env, path):
    """Fill in the item keys of a step's path from the current demo data; an item that does not exist leads to its list page."""
    from sqlalchemy import select

    from ..models import Attempt, FormTemplate, PeerForm, Quiz, Task, User, now
    from . import content as C, service as D
    from .seed import slug
    c = D.course(db, env)
    if c is None or '{' not in path:
        return path

    def one(kind, key):
        if kind == 'task':
            return db.scalar(select(Task.id).where(Task.course_id == c.id, Task.category == key))
        if kind == 'quiz':
            return db.scalar(select(Quiz.id).where(Quiz.course_id == c.id, Quiz.key == f'demo/quiz-{int(key):02d}'))
        if kind == 'practice':
            return db.scalar(select(Quiz.id).where(Quiz.course_id == c.id, Quiz.kind == 'practice').order_by(Quiz.id))
        if kind == 'practice-attempt':
            alex = D.persona_by_key(db, env, 'alex')
            return alex and db.scalar(select(Attempt.id).join(Quiz, Quiz.id == Attempt.quiz_id).where(
                Quiz.course_id == c.id, Quiz.kind == 'practice', Attempt.user_id == alex.id).order_by(Attempt.id.desc()))
        if kind == 'charter':
            return db.scalar(select(FormTemplate.id).where(FormTemplate.course_id == c.id, FormTemplate.kind == 'document'))
        if kind == 'peer':
            t = now()
            return next((f.id for f in db.scalars(select(PeerForm).where(PeerForm.course_id == c.id).order_by(PeerForm.id))
                         if f.opens_at and f.closes_at and f.opens_at <= t < f.closes_at), None)
        if kind == 'student':
            name = next((n for k, n, _ in C.FEATURED if k == key), None)
            return name and db.scalar(select(User.id).where(User.demo_env_id == env.id, User.email == f'{slug(name)}@{C.DOMAIN}'))
        return None
    fallback = {'task': '/student/tasks', 'quiz': '/student', 'practice': '/student', 'practice-attempt': '/student', 'charter': '/team/members',
                'peer': '/feedback', 'student': '/teacher/students'}
    missing = []

    def sub(m):
        v = one(m.group(1), m.group(2))
        if v is None:
            missing.append(m.group(1))
            return '0'
        return str(v)
    out = TOKEN.sub(sub, path)
    if missing:
        fb = fallback.get(missing[0], '/')
        return fb.replace('/student', '/teacher') if path.startswith('/teacher') and fb.startswith('/student') else fb
    return out


SCENARIOS = [  # label, persona key, path
    ('New student onboarding', 'ava', '/student'), ('Student without a team', 'sofia', '/student/team#matrix'),
    ('Student receiving an invitation', 'olivia', '/student'), ('Student needing support', 'liam', '/student'),
    ('Faculty grading submissions', 'coord', '/teacher/grading'), ('Teaching assistant reviewing work', 'ta1', '/teacher/grading'),
    ('Individual student analytics', 'coord', '/teacher/analysis?scope=student'), ('Team formation matrix', 'noah', '/student/team#allteams'),
    ('Quiz attempt management', 'coord', '/teacher/analysis?scope=student'), ('Reflection and feedback', 'alex', '/reflections'),
    ('AI: student summary', 'alex', '/assistant/summary'), ('AI: faculty summary', 'coord', '/assistant/summary'),
    ('AI: grading suggestion', 'coord', '/teacher/grading'), ('AI: analytics explanation', 'coord', '/teacher/analysis?scope=student'),
    ('AI: without any provider', 'emma', '/assistant/settings'),
]
