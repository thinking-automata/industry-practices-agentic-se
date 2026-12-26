"""The presenter's guided walkthrough: each step switches to a persona and opens a real page (no slides)."""
import re

# 2.12.10: two journeys for recording. The steps are not a list on an LMS page: while a journey runs, an overlay in a corner
# shows the current step with Back and Next, so the recorded page is the real LMS page.
# 2.12.13 (videos v2): full feature coverage, student S1-S26 and teacher T1-T23 (docs/demo/DEMO-SCENARIOS.md).
# 2.15.2 (videos v3): the course timeline added as S3 and T2: student S1-S27, teacher T1-T24. A path may
# name a demo item by key, filled in when the step opens (ids change with every stage load): {task:a1}, {quiz:3} (graded quiz
# number), {practice}, {practice-attempt} (Alex's), {charter} (the team charter form), {student:ethan}, {peer} (the open
# peer-feedback form). persona key, path, title, what to show. 2.15.2: T22 explains the class view (one student's record is restricted data: the course does not send it to an outside model).
JOURNEYS = {
    'student': ('Student journey: from first sign-in to a working semester', [
        # Ava: onboarding and team formation
        ('ava', '/student', 'S1 · First sign-in', 'Ava signs in for the first time: a welcome dialog offers a short guided tour of the course.'),
        ('ava', '/student', 'S2 · Home: what to do now', 'One next activity, the to-do list ordered by urgency, the latest announcements and recent feedback.'),
        ('ava', '/timeline', 'S3 · To do and the course timeline', 'Every deadline on one bar: drag the needle or use the arrow keys, and the card shows that week\'s milestones and what is due.'),
        ('ava', '/student/course', 'S4 · The course and its teachers', 'Course details and the teaching staff; with one account Ava can switch between all her courses.'),
        ('ava', '/student/week/6', 'S5 · A week, step by step', 'Objectives, files and links; each "Mark as done" tick moves the week\'s progress bar.'),
        ('ava', '/materials', 'S6 · Learning materials', 'Every week\'s files and links in one place; required items stay on the to-do list until marked done.'),
        ('ava', '/student/team#matrix', 'S7 · Find a team', 'The team matrix shows free, taken and locked places: Ava picks a free place and confirms.'),
        ('ava', '/student/team', 'S8 · Her team', 'Members and roles; Ava invites a classmate, who gets the invitation under Notifications.'),
        ('ava', '/team/meetings', 'S9 · Team workspace', 'Meetings with agenda, attendance and minutes that become tasks, the team task board and the team charter.'),
        # Alex: a mid-semester view
        ('alex', '/student/task/{task:a1}', 'S10 · Assignments and feedback', 'Alex submits work with a file; a marked assignment shows the scored rubric and the teacher\'s feedback, and he can reply.'),
        ('alex', '/student/task/{task:a2}', 'S11 · Returned for revision', 'The teacher returned Assignment 02 with a note and Alex\'s own new due date; the earlier version is kept.'),
        ('alex', '/student/quiz/{quiz:3}', 'S12 · A graded quiz', 'Alex takes this week\'s quiz and submits; results appear when the teacher releases them, as for Quiz 02.'),
        ('alex', '/student/attempt/{practice-attempt}', 'S13 · Practice and "Explain my mistake"', 'Practice sets can be retried freely; for a wrong answer the AI explains the mistake.'),
        ('alex', '/reflections', 'S14 · Weekly reflection', 'The reflection saves itself as Alex types and keeps versions; the check-in asks how the course is going.'),
        ('alex', '/feedback', 'S15 · Peer and team feedback', 'Alex rates each teammate; the recipient sees the feedback without knowing who wrote it.'),
        ('alex', '/discussions', 'S16 · Discussions', 'Questions by week, answered ones marked, and threads only Alex\'s team can see.'),
        ('alex', '/messages', 'S17 · Ask your teacher', 'A private question to the teaching team and the teacher\'s reply, with the expected reply time.'),
        ('alex', '/office-hours', 'S18 · Office hours', 'Alex books a published slot in one click; the calendar feed in My account adds bookings to his calendar.'),
        ('alex', '/attendance', 'S19 · Attendance', 'In class Alex types the 4-digit code the teacher shows; his attendance history is below.'),
        ('alex', '/student/progress', 'S20 · My progress', 'Results week by week next to the class median, and what is still missing.'),
        ('alex', '/record', 'S21 · Student record', 'The full record of marks and feedback, also as a PDF transcript.'),
        ('alex', '/assistant/settings', 'S22 · Set up the AI assistant', 'Connect a personal OpenRouter key: free models only, a $0 limit, consent, which features may use AI, and Automatic model choice.'),
        ('alex', '/assistant/summary', 'S23 · Summarise my day', 'The LMS lists the facts on its own; with AI on, the assistant words them as a short summary.'),
        ('alex', '/assistant/plan', 'S24 · Plan my week', 'The assistant turns deadlines and free time into a plan for the week.'),
        ('alex', '/assistant', 'S25 · Ask the LMS assistant', 'Questions in English or Bangla; the answer uses the page Alex is on and links to its sources.'),
        ('alex', '/notifications', 'S26 · Notifications', 'The bell collects everything new; email preferences can be set per category.'),
        ('alex', '/help', 'S27 · Search, help and language', 'Ctrl+K searches the whole LMS; Help, the বাংলা switch, the light or dark theme and the accessibility statement are one click away.'),
    ]),
    'teacher': ('Teacher journey: from course setup to insight', [
        ('coord', '/teacher', 'T1 · Teacher home', 'What needs Dr Rahman now, this week, quick create, the start-here checklist and the guided tour.'),
        ('coord', '/teacher/timeline', 'T2 · Course timeline', 'The same timeline for the class: each milestone shows its class totals, such as attempts, submissions and teams formed.'),
        ('coord', '/teacher/course/guided', 'T3 · Set up the course', 'Guided setup or an Excel import: weeks and holidays, outcomes, assessment weights, expected reply time.'),
        ('coord', '/teacher/course#defaults', 'T4 · AI for this course', 'One switch: Off, Teachers only, or Teachers and students; Advanced switches per feature.'),
        ('coord', '/assistant/settings', 'T5 · Her own AI connection', 'Her personal key, Automatic model choice and the $0 guarantee: only free models are ever used.'),
        ('coord', '/teacher/students', 'T6 · Students', 'The roster: add one student, import a CSV, share the join code; sign-ups wait for approval.'),
        ('coord', '/teacher/materials', 'T7 · Files and links', 'Add a file or a link to a week, required or optional; course repositories can be synced too.'),
        ('coord', '/teacher/announcements', 'T8 · Announcements', 'To everyone or one team, with an optional email.'),
        ('coord', '/teacher/task/{task:a3}/rubric', 'T9 · Assignments and rubrics', 'A structured rubric from a template, each criterion tagged with course outcomes.'),
        ('coord', '/teacher/quizzes', 'T10 · Quizzes', 'Write questions here or import Excel or JSON; lock and release; AI drafts quiz questions for review.'),
        ('ta1', '/teacher/grading', 'T11 · Teaching assistant marking', 'Sarah marks her tutorial group with rubric levels and her comment bank; marks stay provisional.'),
        ('coord', '/teacher/grading', 'T12 · Review and release', 'Dr Rahman releases the provisional marks; an AI feedback draft is advisory; work can be returned for revision.'),
        ('coord', '/teacher/student/{student:ethan}', 'T13 · Quiz attempts', 'Void an attempt with a reason, restore it, or grant an extra attempt.'),
        ('coord', '/teacher/overall', 'T14 · Gradebook', 'Weighted categories and the overall grade, with XLSX and CSV export.'),
        ('coord', '/teacher/teams', 'T15 · Teams', 'Formation rules, the matrix, students without a team, and exceptions: move a student or lock one team.'),
        ('coord', '/teacher/attendance', 'T16 · Attendance', 'Open a session and show the code; tap only the exceptions; totals per student.'),
        ('coord', '/teacher/office-hours', 'T17 · Office hours', 'Publish slots and see who booked.'),
        ('coord', '/teacher/messages', 'T18 · Messages', 'Unanswered questions first; reply, or message the students who match a condition.'),
        ('coord', '/discussions', 'T19 · Moderating discussions', 'Pin, lock and mark answered; the number of unanswered questions is always visible.'),
        ('coord', '/teacher/forms', 'T20 · Reflections and peer feedback', 'Feedback on reflections, the class check-in totals and the peer-feedback results.'),
        ('coord', '/teacher/analysis?scope=course', 'T21 · Analytics', 'The class, one team or one student; the at-risk list gives its reasons and exports as CSV.'),
        ('coord', '/teacher/analysis?scope=course', 'T22 · AI explains the numbers', '"Explain these results": the AI words the class figures; one student\'s record never goes to an outside model, and AI assessment stays advisory.'),
        ('coord', '/assistant/summary', 'T23 · Teaching summary and assistant', 'The LMS\'s own summary of the teaching week, and the assistant chat for teachers.'),
        ('coord', '/teacher/course#digest', 'T24 · Reminders and digest', 'Automatic reminders to students and the teacher\'s email digest.'),
    ]),
}

# 2.16.0: the first-time teacher builds a course from scratch (its own demo environment, app/demo/newcourse.py). "presenter"
# steps are the administrator's own (no persona); "teacher" is the new teacher once the administrator has added her; "late" the
# student who joins with the course code. Path keys: {nc-course} (the course id), {nc-code} (its join code), {nc-ann} (the
# latest emailed announcement). Way 1 (template, N4-N7) and way 2 (step by step, N8-N21, 2.16.1: with the CO-PO editor,
# quizzes and weekly materials) start from the same empty course:
# restore the snapshot "CSE-4105: teacher signed in" before way 2.
JOURNEYS['newcourse'] = ('New teacher: a course from scratch (CSE-4105)', [
    ('presenter', '/admin/courses/{nc-course}', 'N1 · The administrator assigns the course',
     'Admin › Courses › CSE-4105: type the new teacher\'s email and name, choose faculty and press Add or reassign. She has no account yet: the LMS makes one and emails her.'),
    ('presenter', '/demo/inbox', 'N2 · Her invitation arrives',
     'The email names the course, the term and her role. Open it and press "Choose the password": she sets her own password.'),
    ('teacher', '/teacher', 'N3 · First sign-in: an empty course',
     'Signed in with her new password: CSE-4105 is hers and empty. "Start here" points to the guided course setup.'),
    ('teacher', '/teacher/course/guided?step=0', 'N4 · Way 1: the course setup template',
     'Download the Excel template: one sheet each for the course, weeks, outcomes, assessment, assignments, rubrics, peer review, materials and the first announcement.'),
    ('teacher', '/teacher/course/guided?step=0', 'N5 · Upload the filled template',
     'Upload the filled file (CSE-4105-course-setup.xlsx from the Demo Centre). Nothing changes yet.'),
    ('teacher', '/teacher/course/import', 'N6 · Every change before it is applied',
     'The dry run lists what will be set up: weeks with notes, outcomes and the CO–PO matrix, weighting, 4 assignments, 2 rubrics, peer review windows, links and the welcome announcement. Apply.'),
    ('teacher', '/teacher/tasks', 'N7 · The course is designed',
     'Assignments with release and due dates, marks, team or individual work and rubrics; uploading the same file again changes nothing.'),
    ('teacher', '/teacher/course/guided?step=1', 'N8 · Way 2: step by step in the LMS',
     'The same course, built in the LMS block by block. First the code and title, then Save and continue.'),
    ('teacher', '/teacher/course/guided?step=2', 'N9 · Structure', 'Twelve weeks with their titles, which students see, and release dates.'),
    ('teacher', '/teacher/course/guided?step=3', 'N10 · About the course', 'Description, syllabus, schedule, reading list and policies.'),
    ('teacher', '/teacher/course/copo?next=/teacher/course/guided%3Fstep%3D4', 'N11 · Outcomes and the CO–PO matrix',
     'Course outcomes CO1 to CO4 and where each is assessed; the programme outcomes (the twelve standard POs to start); the matrix: 3 high, 2 medium, 1 low.'),
    ('teacher', '/teacher/course/guided?step=5', 'N12 · Assessment', 'The weighting: the components must add up to 100%.'),
    ('teacher', '/teacher/course/guided?step=6', 'N13 · Assignments', 'Add each assignment: release and due time, marks, individual or team, file or text.'),
    ('teacher', '/teacher/course/guided?step=7', 'N14 · Rubrics', 'A rubric per assignment, from a starter template: criteria, levels and the COs each criterion shows.'),
    ('teacher', '/teacher/author/new', 'N15 · Write a quiz',
     'Title, week, graded or practice, time limit; then the questions: choice, true/false, short answer and more, points and a CO for each.'),
    ('teacher', '/teacher/author-import', 'N16 · Import a question bank',
     'Upload CSE-4105-week1-question-bank.xlsx (from the Demo Centre): five questions of week 1, each tagged with its CO.'),
    ('teacher', '/teacher/quizzes', 'N17 · Open a quiz in a time window', 'A quiz starts locked: set when it opens and closes, then unlock it.'),
    ('teacher', '/teacher/course/guided?step=9', 'N18 · Peer review', 'A peer review window: who is rated, when it opens and closes, the questions.'),
    ('teacher', '/teacher/materials?next=/teacher/course/guided%3Fstep%3D10', 'N19 · Weekly materials',
     'Week 1: upload the slides (CSE-4105-week1-slides.pdf), add a link, and write a short note students see at the top of the week.'),
    ('teacher', '/teacher/course/guided?step=10', 'N20 · The welcome announcement', 'The first announcement students see when they join.'),
    ('teacher', '/teacher/course/guided?step=11', 'N21 · Finish', 'Download the course plan (outcomes, the CO–PO matrix, weeks, assessment), check it and publish it.'),
    ('teacher', '/teacher/students', 'N22 · The class from the administrator\'s Excel list',
     'Import CSE-4105-students.xlsx (10 students), or add a student by typing the ID, name and email. Each new student gets an invitation email.'),
    ('presenter', '/demo/inbox', 'N23 · The students\' invitations',
     'One email per student: a link to choose a password, the course name and the join code.'),
    ('presenter', '/signup?code={nc-code}', 'N24 · A late student joins with the course code',
     'Rafi Islam registered late: he signs up with rafi.islam@demo.example and the course join code.'),
    ('presenter', '/demo/inbox', 'N25 · He confirms his email', 'Open his confirmation email and confirm the address.'),
    ('teacher', '/teacher/students', 'N26 · The teacher approves him', 'He is waiting for approval at the top of Students: Approve.'),
    ('teacher', '/teacher/announcements', 'N27 · A welcome message to the class',
     'Write a short welcome, tick "Also email it to the students" and post it.'),
    ('teacher', '/teacher/announcements/{nc-ann}/delivery', 'N28 · Did it reach every student?',
     'Per student: delivered, failed or no email address, and the count, for example "11 of 11 delivered".'),
])
NEWCOURSE = ('newcourse',)
# 2.20.0: the P1 features in DEMO-SE301 (press "Open the central exam now" and "Set up the rules" in the Demo Centre first)
JOURNEYS['p1'] = ('Exams, release rules, late penalties and AI drafts (P1)', [
    ('coord', '/teacher/quiz/{exam}', 'P1 · Central exam and more time',
     'Exam time: a fixed window and 5 of 10 questions per student. More time for one student, with the integrity advisor.'),
    ('coord', '/teacher/quiz/{exam}/items', 'P2 · Item analysis',
     'Difficulty, discrimination (top third minus bottom third) and option counts. Question 1 is too easy; question 4 misleads the stronger students.'),
    ('coord', '/teacher/student/{student:mia}#accommodation', 'P3 · Course-wide extra time',
     'Mia has ×1.5 on every timed quiz of the course, with the reason; it also extends each quiz window for her.'),
    ('mia', '/student/quiz/{exam}', 'P4 · Mia sees her time', 'She is offered 75 minutes instead of 50, and the exam stays open for her.'),
    ('coord', '/teacher/release', 'P5 · Release rules', 'Each rule in words, and who has the item open.'),
    ('liam', '/student/tasks', 'P6 · "Opens after you submit …"', 'Liam sees the second assignment with what opens it, instead of not seeing it.'),
    ('ava', '/student/tasks', 'P7 · The late rule', 'Minus 10% for each day late, up to 3 days: shown before the deadline and on the result.'),
    ('coord', '/teacher/grading', 'P8 · Waive a late penalty', 'On a late submission: "Waive the late penalty" with the reason (audited).'),
    ('coord', '/teacher/course/ai-setup', 'P9 · Course setup from a syllabus (AI)',
     'Upload the sample syllabus: the free AI drafts weeks, outcomes, CO–PO, assessment, assignments and rubrics; every change goes to the review page.'),
    ('coord', '/teacher/announcements', 'P10 · English ↔ Bangla drafts', 'Translate an announcement: an editable draft to post as a new announcement.'),
    ('coord', '/discussions', 'P11 · Summarise a thread', 'Open a thread: "Summarise this thread (AI draft)"; names never go to the AI.'),
])

TOKEN = re.compile(r'\{([a-z-]+)(?::([a-z0-9.]+))?\}')


def resolve_newcourse(db, env, path):
    """Fill in {nc-course}, {nc-code} and {nc-ann} for the new-course journey; a missing item leads to its list page."""
    from sqlalchemy import select

    from ..models import Announcement
    from . import newcourse as NC
    c = NC.course(db, env) if env else None
    if '{' not in path:
        return path
    if c is None:
        return '/admin/demo#newcourse'
    if '{nc-ann}' in path:
        a = db.scalar(select(Announcement.id).where(Announcement.course_id == c.id, Announcement.send_email.is_(True))
                      .order_by(Announcement.id.desc()))
        if a is None:
            return '/teacher/announcements'
        path = path.replace('{nc-ann}', str(a))
    return path.replace('{nc-course}', str(c.id)).replace('{nc-code}', c.join_code or '')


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
        if kind == 'exam':
            return db.scalar(select(Quiz.id).where(Quiz.course_id == c.id, Quiz.key == D.EXAM_KEY))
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
    fallback = {'exam': '/teacher/quizzes', 'task': '/student/tasks', 'quiz': '/student', 'practice': '/student', 'practice-attempt': '/student', 'charter': '/team/members',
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
