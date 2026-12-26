# Demo scenarios and presentation scripts

Every scenario uses the real pages and the real rules; nothing is a slide. Start each from the Demo Centre (`/admin/demo`).

## Recording journeys (2.12.13, in the Centre; 2.15.2 for videos v3)

Two journeys with full feature coverage (videos v3: student S1-S27, teacher T1-T24; 2.15.2 added the course timeline as S3 and
T2). Videos v3 open on the sign-in page: the presenter signs in (local presenter account, password and two-step code), opens the
Demo Centre from the administrator overview and starts a journey. Each step opens the real page as that person, with an overlay in
the bottom-left corner (step, what to show, Back, Next, End the journey), twice the size of 2.12.10's so it reads in a 1920 px
video; it folds to one line. Load the **Week 6** stage: Ava is still unplaced and team formation is open until Sunday of week 6, so
she must take a free place in S7 for S8 and S9 to show her team. Steps that open one item (Alex's Assignment 01, his practice
attempt, Ethan's attempts) find it when they open. For AI (S13, S22-S25, T5, T10, T12, T22, T23) the persona needs an AI
connection: it survives a stage load or snapshot restore. T22 explains the class view: one student's record is restricted data and
the course does not send it to an outside model. In S25, questions that the demo material answers: "What is due this week?",
"What are the learning objectives for software design?", "এই সপ্তাহে কী জমা দিতে হবে?", "Scrum-এর ভূমিকাগুলো কী কী?".
S19 needs an open session: open one as the teacher (Attendance) and type its code as Alex. The approval queue (T6) is empty: sign-ups
waiting for approval are site-wide, so the demo seeds none. Team "exceptions" (T15) are moving a student and locking one team; the
"grading lock" (T14) is the administrator's weights lock (Admin, Grading).

### Student journey: from first sign-in to a working semester

| Step | Person | Page | What to show |
|---|---|---|---|
| S1 | Ava Rahman | `/student` | First sign-in: Ava signs in for the first time: a welcome dialog offers a short guided tour of the course. |
| S2 | Ava Rahman | `/student` | Home: what to do now: One next activity, the to-do list ordered by urgency, the latest announcements and recent feedback. |
| S3 | Ava Rahman | `/timeline` | To do and the course timeline: Every deadline on one bar: drag the needle or use the arrow keys, and the card shows that week's milestones and what is due. |
| S4 | Ava Rahman | `/student/course` | The course and its teachers: Course details and the teaching staff; with one account Ava can switch between all her courses. |
| S5 | Ava Rahman | `/student/week/6` | A week, step by step: Objectives, files and links; each "Mark as done" tick moves the week's progress bar. |
| S6 | Ava Rahman | `/materials` | Learning materials: Every week's files and links in one place; required items stay on the to-do list until marked done. |
| S7 | Ava Rahman | `/student/team#matrix` | Find a team: The team matrix shows free, taken and locked places: Ava picks a free place and confirms. |
| S8 | Ava Rahman | `/student/team` | Her team: Members and roles; Ava invites a classmate, who gets the invitation under Notifications. |
| S9 | Ava Rahman | `/team/meetings` | Team workspace: Meetings with agenda, attendance and minutes that become tasks, the team task board and the team charter. |
| S10 | Alex Morgan | `/student/task/{task:a1}` | Assignments and feedback: Alex submits work with a file; a marked assignment shows the scored rubric and the teacher's feedback, and he can reply. |
| S11 | Alex Morgan | `/student/task/{task:a2}` | Returned for revision: The teacher returned Assignment 02 with a note and Alex's own new due date; the earlier version is kept. |
| S12 | Alex Morgan | `/student/quiz/{quiz:3}` | A graded quiz: Alex takes this week's quiz and submits; results appear when the teacher releases them, as for Quiz 02. |
| S13 | Alex Morgan | `/student/attempt/{practice-attempt}` | Practice and "Explain my mistake": Practice sets can be retried freely; for a wrong answer the AI explains the mistake. |
| S14 | Alex Morgan | `/reflections` | Weekly reflection: The reflection saves itself as Alex types and keeps versions; the check-in asks how the course is going. |
| S15 | Alex Morgan | `/feedback` | Peer and team feedback: Alex rates each teammate; the recipient sees the feedback without knowing who wrote it. |
| S16 | Alex Morgan | `/discussions` | Discussions: Questions by week, answered ones marked, and threads only Alex's team can see. |
| S17 | Alex Morgan | `/messages` | Ask your teacher: A private question to the teaching team and the teacher's reply, with the expected reply time. |
| S18 | Alex Morgan | `/office-hours` | Office hours: Alex books a published slot in one click; the calendar feed in My account adds bookings to his calendar. |
| S19 | Alex Morgan | `/attendance` | Attendance: In class Alex types the 4-digit code the teacher shows; his attendance history is below. |
| S20 | Alex Morgan | `/student/progress` | My progress: Results week by week next to the class median, and what is still missing. |
| S21 | Alex Morgan | `/record` | Student record: The full record of marks and feedback, also as a PDF transcript. |
| S22 | Alex Morgan | `/assistant/settings` | Set up the AI assistant: Connect a personal OpenRouter key: free models only, a $0 limit, consent, which features may use AI, and Automatic model choice. |
| S23 | Alex Morgan | `/assistant/summary` | Summarise my day: The LMS lists the facts on its own; with AI on, the assistant words them as a short summary. |
| S24 | Alex Morgan | `/assistant/plan` | Plan my week: The assistant turns deadlines and free time into a plan for the week. |
| S25 | Alex Morgan | `/assistant` | Ask the LMS assistant: Questions in English or Bangla; the answer uses the page Alex is on and links to its sources. |
| S26 | Alex Morgan | `/notifications` | Notifications: The bell collects everything new; email preferences can be set per category. |
| S27 | Alex Morgan | `/help` | Search, help and language: Ctrl+K searches the whole LMS; Help, the বাংলা switch, the light or dark theme and the accessibility statement are one click away. |

### Teacher journey: from course setup to insight

| Step | Person | Page | What to show |
|---|---|---|---|
| T1 | Dr Amelia Rahman | `/teacher` | Teacher home: What needs Dr Rahman now, this week, quick create, the start-here checklist and the guided tour. |
| T2 | Dr Amelia Rahman | `/teacher/timeline` | Course timeline: The same timeline for the class: each milestone shows its class totals, such as attempts, submissions and teams formed. |
| T3 | Dr Amelia Rahman | `/teacher/course/guided` | Set up the course: Guided setup or an Excel import: weeks and holidays, outcomes, assessment weights, expected reply time. |
| T4 | Dr Amelia Rahman | `/teacher/course#defaults` | AI for this course: One switch: Off, Teachers only, or Teachers and students; Advanced switches per feature. |
| T5 | Dr Amelia Rahman | `/assistant/settings` | Her own AI connection: Her personal key, Automatic model choice and the $0 guarantee: only free models are ever used. |
| T6 | Dr Amelia Rahman | `/teacher/students` | Students: The roster: add one student, import a CSV, share the join code; sign-ups wait for approval. |
| T7 | Dr Amelia Rahman | `/teacher/materials` | Files and links: Add a file or a link to a week, required or optional; course repositories can be synced too. |
| T8 | Dr Amelia Rahman | `/teacher/announcements` | Announcements: To everyone or one team, with an optional email. |
| T9 | Dr Amelia Rahman | `/teacher/task/{task:a3}/rubric` | Assignments and rubrics: A structured rubric from a template, each criterion tagged with course outcomes. |
| T10 | Dr Amelia Rahman | `/teacher/quizzes` | Quizzes: Write questions here or import Excel or JSON; lock and release; AI drafts quiz questions for review. |
| T11 | Sarah Ahmed (TA) | `/teacher/grading` | Teaching assistant marking: Sarah marks her tutorial group with rubric levels and her comment bank; marks stay provisional. |
| T12 | Dr Amelia Rahman | `/teacher/grading` | Review and release: Dr Rahman releases the provisional marks; an AI feedback draft is advisory; work can be returned for revision. |
| T13 | Dr Amelia Rahman | `/teacher/student/{student:ethan}` | Quiz attempts: Void an attempt with a reason, restore it, or grant an extra attempt. |
| T14 | Dr Amelia Rahman | `/teacher/overall` | Gradebook: Weighted categories and the overall grade, with XLSX and CSV export. |
| T15 | Dr Amelia Rahman | `/teacher/teams` | Teams: Formation rules, the matrix, students without a team, and exceptions: move a student or lock one team. |
| T16 | Dr Amelia Rahman | `/teacher/attendance` | Attendance: Open a session and show the code; tap only the exceptions; totals per student. |
| T17 | Dr Amelia Rahman | `/teacher/office-hours` | Office hours: Publish slots and see who booked. |
| T18 | Dr Amelia Rahman | `/teacher/messages` | Messages: Unanswered questions first; reply, or message the students who match a condition. |
| T19 | Dr Amelia Rahman | `/discussions` | Moderating discussions: Pin, lock and mark answered; the number of unanswered questions is always visible. |
| T20 | Dr Amelia Rahman | `/teacher/forms` | Reflections and peer feedback: Feedback on reflections, the class check-in totals and the peer-feedback results. |
| T21 | Dr Amelia Rahman | `/teacher/analysis?scope=course` | Analytics: The class, one team or one student; the at-risk list gives its reasons and exports as CSV. |
| T22 | Dr Amelia Rahman | `/teacher/analysis?scope=course` | AI explains the numbers: "Explain these results": the AI words the class figures; one student's record never goes to an outside model, and AI assessment stays advisory. |
| T23 | Dr Amelia Rahman | `/assistant/summary` | Teaching summary and assistant: The LMS's own summary of the teaching week, and the assistant chat for teachers. |
| T24 | Dr Amelia Rahman | `/teacher/course#digest` | Reminders and digest: Automatic reminders to students and the teacher's email digest. |

## New teacher: a course from scratch (2.16.0, CSE-4105)

Its own demo environment in the Demo Centre ("New course from scratch", anchor `#newcourse`), apart from DEMO-SE301: an empty course
CSE-4105 Software Project Management in Spring 2027 (demo), no teacher, no students. Restoring or rebuilding it never touches the
Software Engineering demo or its snapshots.

- **People:** the teacher Dilruba Khanam (`dilruba.khanam@demo.example`) has no account until the administrator adds her (N1). The late
  student Rafi Islam (`rafi.islam@demo.example`, ID 2027-4111) signs up himself with the join code (N20).
- **Files (Demo Centre):** `CSE-4105-students.xlsx`, the administrator's list (10 students), and `CSE-4105-course-setup.xlsx`, the
  filled course template (12 weeks with notes, 4 outcomes, the 12 POs and the CO–PO matrix, weighting, 4 assignments, 2 rubrics, peer review, 5 links,
  the welcome announcement), `CSE-4105-week1-question-bank.xlsx` (a 5-question quiz to import) and `CSE-4105-week1-slides.pdf` (slides to upload).
- **Emails:** every email (her invitation, the students' invitations, Rafi's confirmation, the welcome announcement) lands in the demo
  inbox; nothing is sent. The inbox opens the "Choose the password" and "Confirm" links on this site.
- **Snapshots:** "CSE-4105: start (empty course, no teacher yet)" for N1, and "CSE-4105: teacher signed in (course still empty)" for way 2
  (N8). Restore between takes.
- **Admin step (short path):** N1 opens Admin › Courses › CSE-4105 directly as the presenter: type the email and name, choose
  faculty, press Add or reassign.
- Way 1 (template) is N4-N7; way 2 (step by step) is N8-N21 and starts from the "teacher signed in" snapshot: it covers the CO–PO editor (N11),
  writing a quiz and importing the question bank (N15-N17) and weekly materials with a note (N19). The class and the welcome message are N22-N28.

| Step | As | Title | Opens | What to show |
|---|---|---|---|---|
| N1 | presenter (admin) | The administrator assigns the course | `/admin/courses/{nc-course}` | Admin › Courses › CSE-4105: type the new teacher's email and name, choose faculty and press Add or reassign. She has no account yet: the LMS makes one and emails her. |
| N2 | presenter (admin) | Her invitation arrives | `/demo/inbox` | The email names the course, the term and her role. Open it and press "Choose the password": she sets her own password. |
| N3 | teacher | First sign-in: an empty course | `/teacher` | Signed in with her new password: CSE-4105 is hers and empty. "Start here" points to the guided course setup. |
| N4 | teacher | Way 1: the course setup template | `/teacher/course/guided?step=0` | Download the Excel template: one sheet each for the course, weeks, outcomes, assessment, assignments, rubrics, peer review, materials and the first announcement. |
| N5 | teacher | Upload the filled template | `/teacher/course/guided?step=0` | Upload the filled file (CSE-4105-course-setup.xlsx from the Demo Centre). Nothing changes yet. |
| N6 | teacher | Every change before it is applied | `/teacher/course/import` | The dry run lists what will be set up: weeks with notes, outcomes and the CO–PO matrix, weighting, 4 assignments, 2 rubrics, peer review windows, links and the welcome announcement. Apply. |
| N7 | teacher | The course is designed | `/teacher/tasks` | Assignments with release and due dates, marks, team or individual work and rubrics; uploading the same file again changes nothing. |
| N8 | teacher | Way 2: step by step in the LMS | `/teacher/course/guided?step=1` | Restore the snapshot "CSE-4105: teacher signed in" first. Code and title, then Save and continue. |
| N9 | teacher | Structure | `/teacher/course/guided?step=2` | Twelve weeks with their titles, which students see, and release dates. |
| N10 | teacher | About the course | `/teacher/course/guided?step=3` | Description, syllabus, schedule, reading list and policies. |
| N11 | teacher | Outcomes and the CO–PO matrix | `/teacher/course/copo?next=/teacher/course/guided%3Fstep%3D4` | Course outcomes CO1 to CO4 and where each is assessed; the programme outcomes (the twelve standard POs to start); the matrix: 3 high, 2 medium, 1 low. |
| N12 | teacher | Assessment | `/teacher/course/guided?step=5` | The weighting: the components must add up to 100%. |
| N13 | teacher | Assignments | `/teacher/course/guided?step=6` | Add each assignment: release and due time, marks, individual or team, file or text. |
| N14 | teacher | Rubrics | `/teacher/course/guided?step=7` | A rubric per assignment, from a starter template: criteria, levels and the COs each criterion shows. |
| N15 | teacher | Write a quiz | `/teacher/author/new` | Title, week, graded or practice, time limit; then the questions: choice, true/false, short answer and more, points and a CO for each. |
| N16 | teacher | Import a question bank | `/teacher/author-import` | Upload CSE-4105-week1-question-bank.xlsx (from the Demo Centre): five questions of week 1, each tagged with its CO. |
| N17 | teacher | Open a quiz in a time window | `/teacher/quizzes` | A quiz starts locked: set when it opens and closes, then unlock it. |
| N18 | teacher | Peer review | `/teacher/course/guided?step=9` | A peer review window: who is rated, when it opens and closes, the questions. |
| N19 | teacher | Weekly materials | `/teacher/materials?next=/teacher/course/guided%3Fstep%3D10` | Week 1: upload the slides (CSE-4105-week1-slides.pdf), add a link, and write a short note students see at the top of the week. |
| N20 | teacher | The welcome announcement | `/teacher/course/guided?step=10` | The first announcement students see when they join. |
| N21 | teacher | Finish | `/teacher/course/guided?step=11` | Download the course plan (outcomes, the CO–PO matrix, weeks, assessment), check it and publish it. |
| N22 | teacher | The class from the administrator's Excel list | `/teacher/students` | Import CSE-4105-students.xlsx (10 students), or add a student by typing the ID, name and email. Each new student gets an invitation email. |
| N23 | presenter (admin) | The students' invitations | `/demo/inbox` | One email per student: a link to choose a password, the course name and the join code. |
| N24 | presenter (admin) | A late student joins with the course code | `/signup?code={nc-code}` | Rafi Islam registered late: he signs up with rafi.islam@demo.example and the course join code. |
| N25 | presenter (admin) | He confirms his email | `/demo/inbox` | Open his confirmation email and confirm the address. |
| N26 | teacher | The teacher approves him | `/teacher/students` | He is waiting for approval at the top of Students: Approve. |
| N27 | teacher | A welcome message to the class | `/teacher/announcements` | Write a short welcome, tick "Also email it to the students" and post it. |
| N28 | teacher | Did it reach every student? | `/teacher/announcements/{nc-ann}/delivery` | Per student: delivered, failed or no email address, and the count, for example "11 of 11 delivered". |

## Timed quizzes and a central exam (2.17.0, DEMO-SE301)

In the Demo Centre, "Open the central exam now" adds "Week 6 central exam" to DEMO-SE301. It is open now for 50 minutes as a central
exam (fixed window), each new attempt draws 5 of 10 questions, 6 students have already finished with varied answers, and Mia has
a course-wide ×1.5. Press it again just before recording;
it is rebuilt each time and does not change the stage snapshots.

1. **Late starter:** as Ava, open the exam. She sees "You will have N minutes; the quiz closes at …". After Start, the countdown ends at
   the close, and then the saved answers are submitted.
2. **More time:** as the coordinator, open the exam and use "More time for one student": Liam, +15 minutes, a reason. The integrity
   advisor shows "6 students have already finished this quiz" and three choices.
3. **Different set:** "Make a different set from the question bank" opens a make-up that only Liam sees. It counts in place of the exam
   for him.
4. **Missed it:** from the exam page, "Make a make-up" for Sofia, with a set drawn by course outcome.
5. **Item analysis (2.18):** on the exam page, open "Item analysis and regrade". It shows difficulty, discrimination and option counts per
   question: question 1 is flagged too easy and question 4 negative discrimination. Fix question 4's key in the editor, then use "Mark this
   question again".
6. **Course-wide time (2.18):** Mia's student page shows "Exam accommodation in this course: ×1.5". As Mia, the exam offers 75 minutes, and
   the window is extended for her.

## Release rules and late penalties (2.19.0, DEMO-SE301)

"Set up the rules" in the Demo Centre does three things: the second assignment opens only after the first is submitted, Week 8 opens in
two days, and the first assignment loses 10% for each day late (up to 3 days, then it is not accepted).

1. As the coordinator, open More › Release rules: each rule is written out in words, with "N of 60 have it open" and the names.
2. As Liam (missing work), the second assignment says "Opens after you submit …" and Week 8 says "Opens on …".
3. As Ava, the first assignment shows the late rule before the deadline. A late result shows "Includes the 20% late penalty · 2 day(s) late".
4. As the coordinator, on a late submission, use "Waive the late penalty" with a reason (this is audited).

## AI drafts for teachers (2.20.0) and the P1 journey

These are drafts only. The teacher reviews and edits everything; nothing is applied or posted without them, and no AI marks anything.
Each draft uses the teacher's own free AI (the coordinator persona has one), the course AI switch and the usage log.

- **Course setup from a syllabus:** go to Course setup › Guided setup › "Or draft it from a syllabus with AI" and upload
  `CSE-4105-syllabus.docx` (the Demo Centre has it). After a minute or two the review page lists every change.
- **Rubric draft:** on an assignment's rubric page, "Draft a rubric with AI" opens the editor with a draft. Nothing is saved until
  the teacher saves.
- **Thread summary:** on a discussion thread, "Summarise this thread (AI draft)". No names are sent to the AI.
- **Translation:** on Announcements, "Translate EN ↔ BN (AI draft)" gives an editable draft to post as a new announcement.

The journey "Exams, release rules, late penalties and AI drafts (P1)" covers 2.17 to 2.20. Press "Open the central exam now" and "Set up the rules" first.

| Step | As | Title | Opens | What to show |
|---|---|---|---|---|
| P1 | coord | Central exam and more time | `/teacher/quiz/{exam}` | Exam time: a fixed window and 5 of 10 questions per student. More time for one student, with the integrity advisor. |
| P2 | coord | Item analysis | `/teacher/quiz/{exam}/items` | Difficulty, discrimination (top third minus bottom third) and option counts. Question 1 is too easy; question 4 misleads the stronger students. |
| P3 | coord | Course-wide extra time | `/teacher/student/{student:mia}#accommodation` | Mia has ×1.5 on every timed quiz of the course, with the reason; it also extends each quiz window for her. |
| P4 | mia | Mia sees her time | `/student/quiz/{exam}` | She is offered 75 minutes instead of 50, and the exam stays open for her. |
| P5 | coord | Release rules | `/teacher/release` | Each rule in words, and who has the item open. |
| P6 | liam | "Opens after you submit …" | `/student/tasks` | Liam sees the second assignment with what opens it, instead of not seeing it. |
| P7 | ava | The late rule | `/student/tasks` | Minus 10% for each day late, up to 3 days: shown before the deadline and on the result. |
| P8 | coord | Waive a late penalty | `/teacher/grading` | On a late submission: "Waive the late penalty" with the reason (audited). |
| P9 | coord | Course setup from a syllabus (AI) | `/teacher/course/ai-setup` | Upload the sample syllabus: the free AI drafts weeks, outcomes, CO–PO, assessment, assignments and rubrics; every change goes to the review page. |
| P10 | coord | English ↔ Bangla drafts | `/teacher/announcements` | Translate an announcement: an editable draft to post as a new announcement. |
| P11 | coord | Summarise a thread | `/discussions` | Open a thread: "Summarise this thread (AI draft)"; names never go to the AI. |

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
