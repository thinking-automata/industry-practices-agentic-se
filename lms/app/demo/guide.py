"""The presenter's guided walkthrough: each step switches to a persona and opens a real page (no slides)."""
# 2.12.10: two journeys for recording, each told by one person from a blank start. The steps are not a list on an LMS page:
# while a journey runs, a small overlay in the bottom-left corner shows the current step with Back and Next, so the recorded
# page is the real LMS page. persona key, path, title, what to show
JOURNEYS = {
    'student': ('Student journey: from first sign-in to a working team', [
        ('ava', '/student', 'First sign-in', 'Ava was enrolled by her teacher and signs in for the first time: the welcome dialog offers a short tour.'),
        ('ava', '/student', 'Home: what to do now', 'One next activity, the to-do list by urgency, announcements and recent feedback.'),
        ('ava', '/student/course', 'The course and its teachers', 'Course details and the teaching staff.'),
        ('ava', '/student/week/1', 'Week 1 step by step', 'What you need to do this week, files and links, the practice sets and the assignment.'),
        ('ava', '/materials', 'Learning materials', 'Every week\'s files and links; required items stay in To-do until marked done.'),
        ('ava', '/student/team#matrix', 'Find a team', 'Free, taken and locked places: Ava picks a free place and confirms.'),
        ('ava', '/student/team', 'Her team', 'Members, roles and what is coming up for the team.'),
        ('ava', '/team/meetings', 'Team meetings', 'Meetings with an agenda, minutes and action items.'),
        ('ava', '/team/tasks', 'Team tasks', 'Who does what, and by when.'),
        ('ava', '/student/tasks', 'Assignments', 'Due dates and status; open one and submit work.'),
        ('ava', '/reflections', 'Weekly reflection and check-in', 'The reflection, with the optional "How is the course going?" check-in.'),
        ('ava', '/messages/new', 'Ask the teacher privately', 'A private question to the teaching team, with the expected reply time.'),
        ('ava', '/office-hours', 'Book a meeting', 'Office-hour slots the teachers publish; book one in a click.'),
        ('ava', '/attendance', 'Attendance', 'Type the 4-digit code the teacher shows in class.'),
        ('ava', '/student/feedback', 'Feedback', 'Teacher feedback and the scored rubric, with a reply box.'),
        ('ava', '/student/progress', 'My progress', 'Her own results week by week; nothing compares her with a named classmate.'),
        ('ava', '/account', 'বাংলা or English', 'The language switch keeps the page; the course content stays as the teachers wrote it.'),
    ]),
    'teacher': ('Teacher journey: from course setup to feedback', [
        ('coord', '/teacher', 'Teacher home', 'What needs the teacher now, this week, and quick ways to create.'),
        ('coord', '/teacher/course/guided', 'Set up the course', 'Code and title, weeks, outcomes and assessment, step by step or from Excel.'),
        ('coord', '/teacher/students', 'Students', 'The roster; add one student or import a CSV.'),
        ('coord', '/teacher/materials', 'Files and links', 'Add a file or link to a week and mark it required.'),
        ('coord', '/teacher/tasks', 'Assignments and rubrics', 'Create an assignment and give it a rubric.'),
        ('coord', '/teacher/teams', 'Teams', 'Team rules, the formation matrix and students without a team.'),
        ('coord', '/teacher/attendance', 'Attendance', 'Open a class session, show the code, correct a few marks.'),
        ('coord', '/teacher/office-hours', 'Office hours', 'Publish slots and see who booked.'),
        ('coord', '/teacher/messages', 'Messages from students', 'The queue, with what is waiting longest first.'),
        ('ta1', '/teacher/grading', 'Teaching assistant marking', 'Sarah marks her tutorial group with the rubric; marks stay provisional.'),
        ('coord', '/teacher/grading', 'Review and release', 'Dr Rahman checks the provisional marks and releases them with feedback.'),
        ('coord', '/teacher/forms', 'Reflections and check-ins', 'Reflections waiting for feedback and the class check-in summary.'),
        ('coord', '/teacher/analysis?scope=course', 'Analytics', 'The whole class, one team or one student, one view at a time.'),
        ('coord', '/assistant/summary', 'Teaching summary', 'Marking queue, approvals and exceptions, calculated by the LMS without any AI.'),
    ]),
}


def step(journey, n):
    """(persona key, path, title, text) of step n (1-based), or None."""
    j = JOURNEYS.get(journey)
    return j[1][n - 1] if j and 1 <= n <= len(j[1]) else None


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
