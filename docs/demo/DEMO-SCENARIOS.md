# Demo scenarios and presentation scripts

Every scenario uses the real pages and the real rules; nothing is a slide. Start each from the Demo Centre (`/admin/demo`).

## Recording journeys (2.12.10, in the Centre)

Two journeys, each told by one person from a blank start. They are not a list on an LMS page: press a journey in the Centre and each
step opens the real page as that person, with a small overlay in the bottom-left corner (step number, what to show, Back, Next,
End the journey). The overlay folds to one line while you record. For the student journey load the **Week 1** stage first:
in later stages the team deadline has passed, so Ava cannot choose a team.

### Student journey: from first sign-in to a working team

| # | Persona | Page | What to show |
|---|---|---|---|
| 1 | Ava Rahman | `/student` | First sign-in: Ava was enrolled by her teacher and signs in for the first time: the welcome dialog offers a short tour. |
| 2 | Ava Rahman | `/student` | Home: what to do now: One next activity, the to-do list by urgency, announcements and recent feedback. |
| 3 | Ava Rahman | `/student/course` | The course and its teachers: Course details and the teaching staff. |
| 4 | Ava Rahman | `/student/week/1` | Week 1 step by step: What you need to do this week, files and links, the practice sets and the assignment. |
| 5 | Ava Rahman | `/materials` | Learning materials: Every week's files and links; required items stay in To-do until marked done. |
| 6 | Ava Rahman | `/student/team#matrix` | Find a team: Free, taken and locked places: Ava picks a free place and confirms. |
| 7 | Ava Rahman | `/student/team` | Her team: Members, roles and what is coming up for the team. |
| 8 | Ava Rahman | `/team/meetings` | Team meetings: Meetings with an agenda, minutes and action items. |
| 9 | Ava Rahman | `/team/tasks` | Team tasks: Who does what, and by when. |
| 10 | Ava Rahman | `/student/tasks` | Assignments: Due dates and status; open one and submit work. |
| 11 | Ava Rahman | `/reflections` | Weekly reflection and check-in: The reflection, with the optional "How is the course going?" check-in. |
| 12 | Ava Rahman | `/messages/new` | Ask the teacher privately: A private question to the teaching team, with the expected reply time. |
| 13 | Ava Rahman | `/office-hours` | Book a meeting: Office-hour slots the teachers publish; book one in a click. |
| 14 | Ava Rahman | `/attendance` | Attendance: Type the 4-digit code the teacher shows in class. |
| 15 | Ava Rahman | `/student/feedback` | Feedback: Teacher feedback and the scored rubric, with a reply box. |
| 16 | Ava Rahman | `/student/progress` | My progress: Her own results week by week; nothing compares her with a named classmate. |
| 17 | Ava Rahman | `/account` | বাংলা or English: The language switch keeps the page; the course content stays as the teachers wrote it. |

### Teacher journey: from course setup to feedback

| # | Persona | Page | What to show |
|---|---|---|---|
| 1 | Dr Amelia Rahman | `/teacher` | Teacher home: What needs the teacher now, this week, and quick ways to create. |
| 2 | Dr Amelia Rahman | `/teacher/course/guided` | Set up the course: Code and title, weeks, outcomes and assessment, step by step or from Excel. |
| 3 | Dr Amelia Rahman | `/teacher/students` | Students: The roster; add one student or import a CSV. |
| 4 | Dr Amelia Rahman | `/teacher/materials` | Files and links: Add a file or link to a week and mark it required. |
| 5 | Dr Amelia Rahman | `/teacher/tasks` | Assignments and rubrics: Create an assignment and give it a rubric. |
| 6 | Dr Amelia Rahman | `/teacher/teams` | Teams: Team rules, the formation matrix and students without a team. |
| 7 | Dr Amelia Rahman | `/teacher/attendance` | Attendance: Open a class session, show the code, correct a few marks. |
| 8 | Dr Amelia Rahman | `/teacher/office-hours` | Office hours: Publish slots and see who booked. |
| 9 | Dr Amelia Rahman | `/teacher/messages` | Messages from students: The queue, with what is waiting longest first. |
| 10 | Sarah Ahmed (TA) | `/teacher/grading` | Teaching assistant marking: Sarah marks her tutorial group with the rubric; marks stay provisional. |
| 11 | Dr Amelia Rahman | `/teacher/grading` | Review and release: Dr Rahman checks the provisional marks and releases them with feedback. |
| 12 | Dr Amelia Rahman | `/teacher/forms` | Reflections and check-ins: Reflections waiting for feedback and the class check-in summary. |
| 13 | Dr Amelia Rahman | `/teacher/analysis?scope=course` | Analytics: The whole class, one team or one student, one view at a time. |
| 14 | Dr Amelia Rahman | `/assistant/summary` | Teaching summary: Marking queue, approvals and exceptions, calculated by the LMS without any AI. |

## Featured scenarios (one click each)

New student onboarding (Ava) · Student without a team (Sofia) · Student receiving an invitation (Olivia) · Student needing
support (Liam) · Faculty grading submissions · Teaching assistant reviewing work · Individual student analytics · Team
formation matrix (Noah) · Quiz attempt management · Reflection and feedback (Alex) · 2.5 assistant (Master Prompt 05 §33): student summary,
faculty summary, grading suggestion, analytics explanation, and the experience without any AI provider.

## Where things are (Week 6)

| Looking for | Where |
|---|---|
| A team with free places | Team 02 (2 of 4), Team 04, 07, 10, 15 (3 of 4); Team 06 is locked |
| A pending invitation | Olivia Hassan (from Noah, Team 02); one student has two (Team 04, Team 07) |
| An assignment waiting for marking | Assignment 02: about a third not marked, a third provisional (TA), a third released |
| A quiz attempt to void | Ethan Lee, Quiz 03 (Students → Ethan Lee → Quiz attempts → Void…); after voiding he may try again |
| An attempt in progress | Olivia Hassan, Quiz 03 |
| Meaningful individual analytics | Emma Chen (strong), Liam Patel (missing work), Alex Morgan (typical) |
| Overdue peer feedback | "Early team check-in" (closed); "Mid-semester peer feedback" is open |
| Demo emails | Demo inbox (banner or Centre): Olivia's invitation, Emma's feedback notice; new invitations land here |

## Journeys (Master Prompt 04, §29)

1. **Student → TA → faculty → student**: a Tutorial A student submits Assignment 03; Sarah Ahmed saves a provisional mark
   (the student sees nothing); Dr Rahman approves and releases; the student sees mark, feedback and a notification;
   analytics update.
2. **Team invitation**: Noah invites Sofia; the email is captured in the demo inbox; Sofia accepts; the matrix and faculty
   pages update.
3. **Quiz attempt management**: void Ethan's Quiz 03 attempt with a reason; it no longer counts; he takes a new attempt.
4. **Reflection lifecycle**: Alex edits his draft, leaves, returns (draft kept), submits; a TA gives feedback; Alex reads it.
5. **Persistence**: everything above survives sign-out, a browser restart and an application restart.
6. **Reset**: load Week 6 again: the original counts come back; real courses are untouched.
7. **Stages**: Week 1 (teams forming, nothing graded), 3, 6, 10, 12 and Completed (all marks released, course read-only).

## 15-minute script

| Min | Role | Show |
|---|---|---|
| 0–1 | Admin | Demo Centre: populated course, 60 students, staff |
| 1–2 | Student (Ava) | First sign-in and guided tour |
| 2–3 | Student (Alex) | Home: next action |
| 3–4 | Student (Alex) | Week 6 learning page |
| 4–5 | Student (Sofia) | Team matrix |
| 5–6 | Student (Noah) | Invitation and the demo inbox |
| 6–7 | Student (Olivia) | Accept the invitation |
| 7–8 | Student (Emma/Alex) | Assignment and reflection submission |
| 8–9 | TA (Sarah) | Provisional marking |
| 9–10 | Faculty (Dr Rahman) | Approve and release feedback |
| 10–11 | Student | Grade and feedback, notification |
| 11–12 | Faculty | Void Ethan's attempt |
| 12–13 | Faculty | Individual student analytics |
| 13–14 | Faculty | Team and course analytics |
| 14–15 | Admin | Stage switching and reset |

## 30-minute version

The 15-minute script, plus: My progress (one view at a time), Timeline, Notifications and Search (Ctrl/Cmd+K); peer
feedback and team meetings; the demo administrator page; a snapshot saved before and restored after; the demo clock
("advance one week") to show deadlines passing; and the validation report.
