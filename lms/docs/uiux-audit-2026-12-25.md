# UI/UX audit of the LMS (25 Dec 2026, version 2.12.17-rc.1)

## Basis
- **Skills used** (vetted and installed in `.claude/skills`):
  - `impeccable-review`: pbakaus/impeccable, about 131k stars, reference playbooks only, no engine.
  - `ui-ux-pro-max`: nextlevelbuilder, about 171k stars; its quick-reference and 141 UX guidelines.
  - `web-design-guidelines` (Vercel), `accessibility` (WCAG 2.2) and `frontend-design` (Anthropic).
- **Standards:** Nielsen's 10 usability heuristics and WCAG 2.2 AA (target size, focus not obscured, consistent help).
- **Research on LMS usability:**
  - Students and instructors rank simple navigation highest.
  - Students need a clear "what's due next" list; Blackboard added a student to-do list for this reason.
  - Dashboards should keep cognitive load low (Harder & Drzyzga 2024, eye-tracking study of a Moodle dashboard).
  - Usability problems in system features and content design hinder students (Computers in Human Behavior Reports, 2025).
  - Instructors care most about grading efficiency.

## Method
- Local copy (127.0.0.1:8110) with a local test admin and the demo course personas: a teacher (Dr Daniel Carter) and a student (Alex Morgan). No live account was used.
- 80 full-page captures: 40 pages at 1280 px and 390 px, covering admin, teacher, student and the public pages.
- axe-core 4.14.1 (pinned, sha512-checked) run on every capture.
- Two independent read-only reviews, one for student and public pages, one for teacher and admin pages.
- Key findings re-checked by hand in the templates and CSS.

## Results

| Area | Impeccable audit | Nielsen heuristics |
|---|---|---|
| Student + public | 12/20 | 26/40 |
| Teacher | 12/20 | 25/40 |
| Admin | 11/20 | 24/40 |

All three are rated "Acceptable", with no P0 findings.

axe-core results:
- 1 critical: the demo persona select has no label on phones (`style.css:586`).
- Minor: empty table headers on 18 captures.
- Moderate: heading order on 4 captures.

## Implementation status
Releases 2.13.0-rc.1, 2.13.1-rc.1 and 2.13.2-rc.1. "Fixed" means changed, tested and deployed; "Planned" names the release that takes it.

**Student and public pages**

| Finding | Status |
|---|---|
| F1 overdue rule and count | Fixed in 2.13.0: one rule (`timeline.state`) for the dashboard, Timeline, Week and Team; the count is the length of the list; closed work is "Missed" on the Timeline only; "Full timeline" link under To do |
| F2 one navigation model | Fixed in 2.13.0: the phone bar is the first four desktop tabs; To do is a main tab; More is grouped with headings on both |
| F3 language | Fixed in 2.13.0: অ/EN switches the interface language everywhere (cookie before sign-in); public pages wrapped in `_()` with Bangla; shown on phones |
| F4 Help on phones | Fixed in 2.13.0: Help stays in the phone top bar and is the first item of the phone More menu; statement row updated |
| F5 overdue badges on Week and Team | Fixed in 2.13.0 |
| F6 graded work styled as an error | Fixed in 2.13.0: info callout, translated message |
| F7 result first on a marked task | Fixed in 2.13.0: result section under the title; brief and rubric folded |
| F8 touch targets | Fixed in 2.13.2: 44 px targets for buttons, fields, summaries and link buttons where the pointer is a finger (`pointer:coarse`); 40 px in the top bar |
| F9 Feedback tab and assistant button over content | Fixed in 2.13.2: on phones Feedback is in the bottom bar's More menu and the assistant opens from ✦ in the top bar; neither floats over the page |
| F10 button vocabulary | Fixed in 2.13.0 (global `.linkbtn`, danger and secondary) and 2.13.2 (one primary per dashboard, secondary Create buttons, Reply as a button) |
| F11 always-open reply forms | Fixed in 2.13.2: "Reply" opens the form (a disclosure, no script) |
| F12 status words and group labels | Fixed in 2.13.0: Timeline groups, filters and notes translated; a closed quiz reads "closed · not attempted" |
| F13 My progress denominators and chart | Partly fixed in 2.13.1: one denominator ("2/2 due so far · 5 in total") and the "assignments and quizzes" sub-label. Not done: the chart's no-data markers, future weeks and series emphasis (a follow-up) |
| F14 empty Week sections | Fixed in 2.13.2: one line when the week has no quiz, practice set or assignment; headings only over content |
| F15 team list after joining; empty `th` | Fixed: empty `th` in 2.13.0; the team list folds once you are in a team in 2.13.2. Locked seats' swatch not changed |
| F16 step state for screen readers | Fixed in 2.13.0 |
| F17 demo bar select name (axe critical) | Fixed in 2.13.0 |
| F18 email shown twice | Fixed in 2.13.0; "Copy link" for the calendar link in 2.13.2 |
| F19 unexplained codes | Partly fixed in 2.13.2: rubric tags read "Course outcomes: CO2, CO6". "LO" codes inside teacher-written briefs are the teacher's text and were left as written |
| F20 auth card position and fade-in | Fixed in 2.13.2: a fixed top offset on every sign-in page; no entrance animation |
| F21 decorative public patterns | Fixed in 2.13.2: no eyebrow label, solid card (no glass), no looping border, sentence-case stat labels, no "Signing in from" line; the map stays |
| F22 side bars and hero tiles | Fixed in 2.13.2: notes, explanations and announcements use a full hairline border and a tint; attendance reads "Attendance: 100%" |
| F23 typography and tabular numbers | Fixed: tabular numbers in 2.13.1; one `--sans` token (Inter, Noto Sans Bengali, system) for body and chrome in 2.13.2, Georgia for headings |
| F24 Team invite list | Fixed in 2.13.0: only classmates who can be invited; everyone else in a closed disclosure |

**Teacher and admin pages**

| Finding | Status |
|---|---|
| F1 wrong navigation on shared pages | Fixed in 2.13.0 |
| F2 bulk release | Fixed in 2.13.1: tick boxes with names, "Release the ticked marks" and "Release all from <marker> (n)"; faculty only, each release audited and the student told |
| F3 raw browser buttons | Fixed in 2.13.0 |
| F4 "None" join code | Fixed in 2.13.0 (admin course list and course page) |
| F5 one marking form | Fixed in 2.13.1: one form, marks pre-filled, `inputmode=decimal`, "Save changed marks" at top and bottom, only changed marks saved, bad values named; TA marks saved as provisional |
| F6 counts and ordering | Fixed in 2.13.1: counts in the Grading headings, not marked (late first) then provisional, a state filter; a "To mark" column on Assignments; Attendance lowest first. The count on More was not added (the dashboard's "Needs you now" already counts waiting work) |
| F7 phone tables | Fixed in 2.13.1: `table.stack` (one card per row, labelled cells) on Grading, Assignments, the task marking table, Students, Attendance, Quizzes, Courses and Audit; sticky first column on `.matrix`; `nowrap` on IDs and dates |
| F8 destructive actions | Fixed in 2.13.2: a confirmation before Remove material, Remove slot, Archive term (now a secondary button) and Reset the calendar link |
| F9 System warnings | Fixed in 2.13.2: a "Needs attention" warning box (no backups, disk 80%+, any unhealthy service) and a word badge on every health line ("asleep" is "idle", not green) |
| F10 audit log readability | Fixed in 2.13.2: readable action names with the code beneath, people named and linked, details as key/value in a disclosure, an action list for the filter, a "failed or refused" badge |
| F11 long tables | Fixed in 2.13.1: tabular numbers, right-aligned `.num`, sticky `thead` below the top bar, the duplicate username/email column merged on Teacher › Students. Sort links and a filter bar on Teacher › Students were not added |
| F12 paging | Fixed in 2.13.1: Audit and People in pages of 100, "Showing 1–100 of N", filters kept |
| F13 group-row tables | Fixed in 2.13.1: Quizzes and Courses are one table each with group rows; Edit sits with the actions; Lock and Unlock say what they do to screen readers |
| F14 lists before create forms | Fixed in 2.13.2 on Assignments and Materials ("Add …" opens the form; the Create menu still opens it) |
| F15 conditional fields | Fixed in 2.13.2: penalty %, team and student fields on a new assignment, file or link on Materials (CSS `:has()`); Notify's recipients unchanged |
| F16 course setup nav and unsaved notice | Fixed in 2.13.2: sticky section links and an unsaved-changes notice per section, with a leave-page warning |
| F17 floating widgets | Fixed in 2.13.2 (phones; see student F9) |
| F18 untranslated staff strings | Partly fixed in 2.13.2: Terms field names are per row and wrapped in `_()`. Teacher and admin pages are still English (a known exception in the accessibility statement) |
| F19 one primary button per dashboard | Fixed in 2.13.2: on both dashboards only the first "needs you" item is primary; Create buttons secondary; admin quick actions trimmed to four |
| F20 grammar | Fixed in 2.13.0; radio choices spaced in 2.13.2 |
| F21 empty `th` | Fixed in 2.13.0 (31 headers, sr-only "Actions") |
| F22 heading order | Fixed in 2.13.0 ("Add …" headings are h2) |
| F23 demo bar label | Fixed in 2.13.0 |
| F24 ZIP links | Fixed in 2.13.0 (name starts with the visible "ZIP") |
| F25 small details | Fixed in 2.13.2: SVG icons in place of ✨, 🔒, ⚠ and 👍/👎; the notification count in orange; Terms "Order" explained. Relative dates ("in 2 days") not added |

**Checks for 2.13.0-rc.1:** tools/a11y_scan.py, 26 pages at 1280 and 375 px: 0 serious or critical. The 80-capture axe run: before, 24 critical (select-name), 20 minor and 4 moderate; after, only 2 serious on Assignments (the ZIP link names), fixed and then re-checked by the a11y_scan.py run above. Bangla captures at 390 px: student home, To do, Team and the sign-in page.

**2.13.2-rc.2** applies the house look-and-feel rules (`.claude/skills/lms-look-and-feel`) to the 2.13.x changes: no raw hex in the header block or the new rules (all tokens), no new text under 13 px, More-menu headings without uppercase or letter-spacing (14 px in Bangla), two radius tokens and one shadow token. Before/after screenshots: docs/uiux-2.13.2/.

**Checks for 2.13.2-rc.1:** 618 tests; tools/a11y_scan.py 0 serious or critical; the 80-capture axe run found nothing at any level.

**Design system (2.13.2):** chrome colours are tokens (`--chrome-bg` and four more), with `--attn` (#B35200) only for counts of waiting work, `--radius` and a four-step spacing scale; one `--sans` font token.

**Checks for 2.13.1-rc.1:** 607 tests; tools/a11y_scan.py 0 serious or critical; the 80-capture axe run found only 2 moderate (two pager landmarks with the same name on Audit), fixed by naming the bottom one.

## Main themes
1. **Navigation consistency.**
   - Desktop and phone navigation differ.
   - Admins see teacher tabs on shared pages (`base.html:9-11`).
   - Help and the language toggle are hidden on phones.
2. **Language.**
   - The অ/EN button changes only the assistant and email language.
   - The public pages (login, sign-up, forgot, accessibility) have no translation hooks.
3. **What needs attention, first.**
   - The dashboard To do and the Timeline disagree about overdue work.
   - The grading and work pages give no counts and no ordering.
4. **Grading efficiency:** no bulk release; one Save per row; empty mark inputs.
5. **Tables on phones and long lists:** actions sit off-screen, no paging, no sticky headers, no tabular numbers.
6. **Design-system drift:**
   - 188 hard-coded hex values; three font stacks.
   - Raw browser `.linkbtn` buttons.
   - Orange has no job.
   - 13 equal primary buttons on the teacher dashboard.
7. **Touch and overlays:**
   - `.btn.small` is about 26 px tall.
   - The Feedback tab and the assistant button cover content.
8. **Safety:** destructive actions happen with no confirmation or undo.

Both detailed reports follow: student and public pages first, then teacher and admin.

---


Scope: 32 captures (`student_*`, `public_*`, 1280 px `_desk` and 390 px `_mob`) in `/private/tmp/claude-501/s/642705361130/scratchpad/uiux/shots/`, plus axe results in `summary.json`, `app/templates/**` and `app/static/style.css` (701 lines) in the `course-lms-d3eb69` worktree (version 2.12.17-rc.1, commit bdf949d).
Method: the impeccable-review audit and critique playbooks, run by hand as a single-context read-only pass. No `impeccable` engine was run (per SKILL.md), so the detector scan is unavailable. Also used: the ui-ux-pro-max quick-reference and ux-guidelines.csv, web-design-guidelines command.md, the accessibility skill, Nielsen's 10 heuristics and WCAG 2.2 AA.
Nothing was edited.

## 0. Evidence note (revised after re-capture)
The first capture set deleted every `[data-tour]` element, so the greeting, next activity, To do list, progress controls and top-bar Search, bell and Help were missing. That set is now in `shots-v1-broken/`. This report is re-checked against the fresh captures in `shots/`.

Full-page captures draw the fixed elements (phone bottom bar, the সহায়ক button, the Feedback tab) mid-page. That is a capture artefact. Overlap is judged at the 390x844 viewport only.

**Changes in this revision:**
- Old F1 ("no To do on dashboard") removed.
- New F1 (dashboard and Timeline disagree on overdue work).
- F3 widened: public pages are not translatable at all.
- F4 narrowed to phones only.
- F9 lowered to P2.
- New F24 (60-row invite list on Team).
- F15 and F20 updated.
- "Keep" list extended.
- Scores re-checked; the totals stay the same.

---

## 1. Scores

### Impeccable audit health (technical)
| # | Dimension | Score | Key finding |
|---|---|---|---|
| 1 | Accessibility | 3 | Good base: skip link, 3 px `:focus-visible` ring (style.css l.10), sr-only labels, `lang`, scroll-padding. Gaps: the language toggle and Help are removed on phones; public pages cannot be translated; the done/not-done state on week steps is hidden from screen readers; axe "select-name" is **critical** on every student mobile page; axe "empty-table-header" (minor) on Team. |
| 2 | Performance | 3 | Lean server-rendered pages with self-hosted `font-display:swap` fonts. Costs on public pages only: backdrop-filter glass, a 0.5 s entrance animation, an infinite gradient-border animation on focus, and the canvas map. |
| 3 | Theming | 2 | `:root` tokens exist (l.2) but there are 188 hard-coded hex values. The top bar, tabs, guide, callouts and feedback tab each carry their own palette. Three text stacks (Georgia, system/Arial, Inter) are mixed in the same viewport. |
| 4 | Responsive | 2 | The bottom bar and table scrolling are good. But phones lose the language toggle and Help, the Feedback tab sits over the right edge of scrolling tables, chart text shrinks to about 5 px, `.btn.small` is about 26 px tall, and Team runs to 7,783 px on a phone. |
| 5 | Implementation integrity | 2 | Verified drift: desktop and phone navigation disagree; graded work uses the warning (red) callout; the email shows twice; one-sided accent bars; hero-metric tiles; an eyebrow kicker plus decorative glass on login. |
| **Total** | | **12/20** | **Acceptable (significant work needed)** |

### Critique: Nielsen heuristics (Operate mode)
| # | Heuristic | Score | Key issue → next point |
|---|---|---|---|
| 1 | Visibility of system status | 2 | The dashboard To do shows no overdue group while Timeline lists 3 overdue items, and the "9 things" count does not match the 11 rows (F1). Week and Team show overdue work as normal (F5). Fixing F1 and F5 gets this to 3. |
| 2 | Match with the real world | 3 | Mostly plain, friendly copy. "LO2, LO6" and "CO2, CO6" are shown on one page with no explanation (F19). |
| 3 | User control and freedom | 3 | "Explore on my own", Leave team behind a disclosure, and booking cancel with a cutoff all work well. |
| 4 | Consistency and standards | 2 | Different navigation on desktop and phone (F2), two language controls with different scopes (F3), button sizes vary (F10), status words vary (F12). Fixing F2, F3 and F10 gets this to 3. |
| 5 | Error prevention | 3 | Booking cutoff, graded lock and the 4-digit attendance pattern are all good. |
| 6 | Recognition rather than recall | 2 | Timeline, My progress, Ask your teacher, Office hours and Attendance are buried in an 11-item "More" menu on desktop (F2). |
| 7 | Flexibility and efficiency | 3 | ⌘K and ⌘I shortcuts, calendar feed, timeline filter. |
| 8 | Aesthetic and minimalist design | 2 | The dashboard is clean now. Elsewhere: the rubric shown three times, three always-open reply forms, empty week sections, and a Team page with a 60-row invite list plus a 15-team list (F7, F11, F14, F15, F24). |
| 9 | Error recovery | 3 | Messages name the cause. Graded work is styled as an error (F6). |
| 10 | Help and documentation | 3 | Tour, Help (?) in the desktop top bar, and an accessibility statement. Help is hidden on phones (F4). |
| **Total** | | **26/40 (65 %)** | **Acceptable** |

**Cognitive load: moderate (3 checklist failures).** The failures are minimal choices (the 11-item More menu), progressive disclosure (Team invite and team lists, reply boxes, rubric) and visual hierarchy (grade buried at the bottom of the task page). The dashboard passes single focus: next activity, then one grouped To do list.

**Design specificity verdict:** the product feels authored, not like a template. Its strengths are the course-specific copy ("Friday and Saturday are not counted", Asia/Dhaka course time), the dashboard's next activity plus To do, and the seat-map team picker. The public pages are the exception: they lean on decoration (Bangladesh stats map, glass card, eyebrow label) that does not help anyone sign in.

---

## 2. Findings (P0-P3)

There are no P0s.

### P1: major

**F1 · P1 · The dashboard To do and the Timeline disagree about overdue work, and the count is off.** Screens: `student_student_desk/mob.png` vs `student_timeline_*`.
- **What's wrong:**
  - The dashboard To do has only "This week" (8 rows) and "Later" (3 rows), with no Overdue group.
  - The Timeline lists 3 overdue items for the same student: Weekly reflection week 1, Quiz 01, and Weekly reflection week 5 (not started).
  - The summary line says "9 things on your list" while the list shows 11 rows.
  - A student who trusts the home page misses overdue work.
- **Probable cause (a guess):** the count at `dashboard.html` l.4 and the `todo_groups` list are built separately in `routes/student.py`, and `todo_groups` leaves out closed or late items.
- **Fix:**
  - Build the count from the same `todo_groups` the list renders.
  - Add an "Overdue" group (already styled: `.todohead.late`, `.badge.late`) for items the Timeline treats as overdue but that can still be submitted. Items that are closed (a past quiz) stay on the Timeline only, labelled "missed".
  - Add a "Full timeline" link under the To do list.
  - Optionally clamp the three announcements to two lines each (`.announce .prewrap{display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}`), because they push "Recent feedback" below the fold.
- **Cites:** Nielsen 1 and 4; LMS dashboard research ("what's due next").

**F2 · P1 · Desktop and phone navigation disagree, and key student pages are buried.** Screens: every student `_desk` and `_mob` capture. Code: `base.html` l.62-66 vs l.74.
- **What's wrong:**
  - Desktop tabs are Home, Materials, Assignments, Team, Feedback, plus More with **11 items**.
  - The phone bar is Home, **To do** (= /timeline), **Discussions**, Feedback, More.
  - So the same page is a main tab on one device and buried on the other. Timeline is "To do" on phone but "Timeline" inside More on desktop.
  - On desktop, More is marked active for 9 different pages, so the student cannot tell where they are.
- **Fix:**
  - Use one label and one destination set on both devices.
  - Desktop tabs: Home · To do (/timeline) · Materials · Assignments · Team · Feedback.
  - Group More under subheads (Communicate: Ask your teacher, Office hours, Discussions · My record: My progress, My attendance, Peer feedback · Plan: Reflections & forms, Course info, AI planners). Use `.tb-mh` headings, which already exist in style.css.
- **Cites:** critique-rubric "Working memory ≤4/5–7"; Nielsen 4 and 6; ux-guidelines Navigation #3 "Active State"; WCAG 3.2.3 Consistent Navigation (similar intent).

**F3 · P1 · The visible অ/EN button does not change the page language, phones cannot switch language at all, and public pages are English-only.** Screens: every `_desk` top bar; the `_mob` top bars (Search, ✦, bell, avatar only); `student_account_desk.png`; all `public_*`.
- **What's wrong:**
  - `topbar.js` l.2 and 13-19: the top-bar অ/EN only sets the *assistant's and emails'* language (stored in localStorage).
  - Its accessible name is "Language: বাংলা / English" (`base.html` l.30), and the account page has to explain the split ("The অ/EN button in the top bar sets the assistant's language").
  - The real interface language switch is hidden in the avatar menu (`base.html` l.41-42) and on the Account page.
  - On ≤600 px, style.css l.576 sets `.tb-lang{display:none}`. The fresh mobile captures confirm it is missing on every page.
  - `login.html`, `signup.html`, `forgot.html`, `accessibility.html` and `_signin_footer.html` contain no `_()` calls at all (for example `<h1>Log in</h1>`, `{% set title = 'Sign up' %}`). These pages cannot render in Bangla whatever the setting. On them the অ/EN button only sets the assistant and email language, and there is no assistant on a public page, so the button does nothing visible.
- **Fix:**
  - Wrap all public-page strings in `_()` and add the Bangla strings to `app/i18n/bn.json`.
  - Make the top-bar অ/EN switch the interface language: post to `/account/ui-language` (signed in) or set a cookie (public). Keep assistant language as a setting inside the assistant panel.
  - Remove `.tb-lang` from the l.576 hide list. It is 30 px wide and fits next to the avatar.
  - Drop the explanatory note on `account.html`.
- **Cites:** Nielsen 2 and 4; clarify.md "Keep screen-reader names aligned with visible labels and outcomes"; adapt.md (mobile-first context).

**F4 · P1 · Help disappears on phones, so the accessibility statement is true on desktop only.** Screens: every `_mob` capture; `public_accessibility_*`.
- **What's wrong:** style.css l.576 hides `.topbar a[href="/help"]` on phones. The statement claims "Help (?) and the Feedback tab are in the same place on every page" (3.2.6). Desktop now shows Help (?) in the top bar. Phones show Search, ✦, bell and avatar only, and the bottom-bar More menu has no Help entry.
- **Fix:** keep Help in the phone top bar, or put "Help" as a fixed first item in the bottom-bar More menu (`base.html` l.77). Update the statement row to match.
- **Cites:** WCAG 3.2.6 Consistent Help; ux quick-reference `consistent-help`.

**F5 · P1 · Overdue work is not flagged where students actually see it.**
- **Screens and what's wrong:**
  - `student_student-week-1_*`: "Weekly reflection · due 23 Nov 2026" shows plain grey while today is about 25 Dec.
  - `student_student-team_*`: "Coming up" lists team tasks due 15 and 22 Dec as upcoming.
  - `student_timeline_*`: Timeline *does* group them as Overdue. So the status disagrees between screens.
- **Fix:**
  - `student/week.html` l.8: add a "late" or "overdue" badge (`.badge.late`, already in style.css l.54) when `x.due < now and not x.done`.
  - Do the same in `student/team.html` l.13-14 and split that list into "Overdue" and "Coming up". Reuse the `.todohead.late` pattern from the dashboard.
- **Cites:** Nielsen 1; ux-guidelines Accessibility #37 (use text, not colour alone).

**F6 · P1 · Graded work is shown as an error.** Screen: `student_student-task-203_*` (red box with warning triangle: "This work has been graded, so it cannot be changed.").
- **What's wrong:** `student/task.html` l.34 wraps every `blocked` reason in `callout('warning')`. A good grade (18/20) therefore ends in an alarm-red box, which is the wrong emotional end for the page (critique "peak-end").
- **Fix:**
  - Pick the callout kind from the reason, for example `callout('info' if sub.graded_at else 'warning')`.
  - Also wrap the message for translation (`{{ _(blocked) }}`); it is English-only today (logic.py l.335).
- **Cites:** clarify.md "Errors and permissions"; Nielsen 9.

**F7 · P1 · Grade and feedback sit at the bottom of a long task page, and the rubric repeats three times.** Screen: `student_student-task-203_mob.png` (3,634 px tall).
- **What's wrong:** after marking, the student's question is "what did I get and why". The answer (18/20 plus feedback) starts about 1,600 px down on desktop and about 2,000 px on mobile. Above it are the brief, a criteria table, an *expanded* rubric, then "Your scored rubric", which is the same criteria a third time.
- **Fix:** in `student/task.html`, when `sub.graded_at` is set:
  1. Render the score and feedback block (l.19 onward) directly under the h1 meta line.
  2. Close the "How this is marked (rubric)" `<details>` by default (remove `open`).
  3. Collapse the brief into `<details>` called "Assignment brief".
  4. Hide the plain criteria table when a rubric exists.
- **Cites:** critique-rubric "Visual hierarchy" and "Progressive disclosure"; layout.md "hierarchy follows product priority"; repetition (Nielsen 8).

**F8 · P1 · Touch targets on mobile are below comfortable size, and some sit near 24 px.**
- **Screens:** `student_office-hours_mob` (Book), `student_student-feedback_mob` (Reply), `student_account_*` (Open, Reset the link, Sign out everywhere), the demo bar, and the `public_login_desk` division chips.
- **What's wrong:** `.btn.small{padding:4px 10px;font-size:14px}` (style.css l.30) renders about 26-28 px high. It passes WCAG 2.5.8 (24 px) narrowly but misses the 44 px touch guidance. The demobar overrides it to `padding:2px 8px; font-size:12.5px` (l.571), which is about 22-24 px and borderline.
- **Fix:** in style.css add `@media (pointer:coarse){.btn,.btn.small,button,summary,select,input:not([type=checkbox]):not([type=radio]){min-height:44px}}`. Office hours and feedback forms also stack their Book/Reply buttons full-width under the field on ≤600 px.
- **Cites:** audit.md Responsive "Touch targets"; ux-guidelines Touch #22 and #23, Responsive #66; WCAG 2.5.8.

**F9 · P2 · The fixed Feedback tab and সহায়ক button sit over content at 390x844.** Judged at the viewport, not from the full-page captures, which draw these elements mid-page.
- **What's wrong:**
  - The Feedback tab (`.fbtab`, l.460, `right:0; top:38%`, about 30x80 px) stays over the right edge. Wide tables (Assignments: Grade; Ask your teacher: Last message; Team: Cancel) are `display:block; overflow-x:auto` and scroll underneath it. l.670's `main{padding-right:30px}` reserves space for text, not for the scroll area.
  - The সহায়ক button sits just above the 56 px bottom bar on the right, over the last visible list line.
  - It duplicates the ✦ button already in the phone top bar.
- **Fix:**
  - On ≤600 px, move the Feedback entry into the bottom-bar More menu or the avatar menu and drop `.fbtab` there.
  - Turn the সহায়ক FAB into an icon button in the top bar (the ✦ button already exists in the `_mob` top bar, so the FAB duplicates it).
  - For narrow tables, either stack rows as cards with `data-label` (CSS only), or drop non-essential columns (Week on Assignments, About on Messages) at ≤600 px.
- **Cites:** ux-guidelines Layout #17 "Fixed Positioning", Responsive #69 and #71; WCAG 2.4.11 (focus could land under the tab).

**F24 · P1 · The Team page lists every classmate to invite, about 60 rows, to surface 5 who are available.** Screens: `student_student-team_desk.png` (4,462 px), `student_student-team_mob.png` (7,783 px).
- **What's wrong:**
  - "Invite classmates" renders the whole course roster. About 54 rows say "Already in a team"; the 5 "Available" people with an Invite button are scattered alphabetically.
  - On a phone the student scrolls through about 2,500 px to find them, then the 15-team list follows.
  - The roster also exposes which classmates are or are not in a team. That is acceptable in-course, but it is more information than the task needs.
- **Fix:** in `student/team.html` l.33:
  - List only available classmates by default ("5 classmates can be invited").
  - Put the rest behind a closed `<details>` ("Show everyone (60)"). The search box stays.
  - On ≤600 px, stack the Invitations-sent table, whose Cancel button is clipped.
- **Cites:** critique-rubric "Wall of Options" and "Progressive disclosure"; distill.md; Nielsen 8.

### P2: minor

**F10 · P2 · Button vocabulary is inconsistent.**
- **What's wrong:** "New question" is a 42 px solid button; "Book" and "Reply" are 26 px; Account mixes solid (Change password, Set up, Choose) with outline (Open, Reset the link). The rule for which style means what is unclear. "I am here" is top-aligned against the label instead of the input (`student_attendance_*`).
- **Fix:**
  - One primary per region; secondary = `.btn.secondary`; one size scale (default and small, small only in dense tables).
  - Attendance (`attendance/student.html` l.4-6): align the row with `align-items:flex-end` on `.card.row`.
- **Cites:** operate.md "Same button shape"; Nielsen 4.

**F11 · P2 · The Feedback page shows three always-open reply forms.** Screen: `student_student-feedback_*`.
- **What's wrong:** each feedback item carries a large textarea and button. The page reads as three forms rather than three messages.
- **Fix:** in `student/feedback.html` l.3-4, render a "Reply" link or button that opens the form inside a `<details>` (no JS, CSP-safe). Keep the sr-only label.
- **Cites:** distill.md and quieter.md; critique-rubric "Progressive disclosure".

**F12 · P2 · Status words and timeline groups are inconsistent or wrong.**
- **What's wrong:**
  - `student_timeline_*`: under **Overdue**, "Quiz 01 … closes" is wrong for a past quiz; it should say "closed · not attempted".
  - Assignments use "to do" and "submitted"; the week page uses `'submitted'` (untranslated, `week.html` l.40) and "not submitted".
  - Timeline group headings render `{{ g }}` without `_()` (`me/timeline.html` l.9), so they stay English in Bangla mode. Likely; Bangla captures were not available.
- **Fix:** keep one status glossary (to do · submitted · late · missed · graded) and wrap every status and group label in `_()`.
- **Cites:** clarify.md "same noun and verb"; harden.md i18n.

**F13 · P2 · My progress mixes denominators and draws missing data like zeros.** Screen: `student_student-progress_*`.
- **What's wrong:**
  - The KPI "Submitted 2/2 (already due)" sits next to "Assignments submitted: 2 of 5".
  - The chart draws "–" no-data markers on the 0 % baseline. Weeks 8, 10 and 12 are joined by a line at 0 %, which reads as zero even though the caption says "a gap means no data, not zero".
  - The student's own graded-quiz series (navy) is hard to find next to the green class median.
  - The "Still open for me" tile has no sub-label.
  - At 390 px the SVG axis text scales to about 5 px.
- **Fix:**
  - Use one denominator (state "2 of 2 due so far · 5 in total").
  - In `teacher/analytics/_chart.html`, stop plotting future weeks and put no-data markers outside the plot.
  - Give the student's own series the strongest mark.
  - Give the SVG a `min-width` inside an `overflow-x:auto` wrapper, or switch to the data table under 600 px.
  - Add the sub-label "assignments and quizzes".
- **Cites:** ux quick-reference §10 Charts; Nielsen 2.

**F14 · P2 · Week page stacks empty sections.** Screen: `student_student-week-1_*`.
- **What's wrong:** "No graded quiz…", "No practice sets…" plus the practice rules text, and "No assignments…" take about 350 px of nothing.
- **Fix:** in `student/week.html` l.24, 36 and 41, collapse empty sections into one line ("No quiz, practice set or assignment this week."). Keep the headings only when there is content.
- **Cites:** onboard.md "Empty states", distill.md.

**F15 · P2 · The team list stays long after the student has joined a team.** Screen: `student_student-team_*` (15 rows after the invite list).
- **Fix:** in `student/team.html`, when `my_team` is set, wrap "All teams in this course" in a closed `<details>`. Show Team 06's locked seats with the hatched "Locked" swatch so they match the legend; they currently look like "Taken". Also give the empty action `<th>` (`team.html` l.33, `.invitelist`) a visually hidden "Action" label, which clears the axe "empty-table-header" result.
- **Cites:** critique-rubric "Progressive disclosure"; Nielsen 4.

**F16 · P2 · The step done/not-done state is visual only.** Screen: `student_student-week-1_*`.
- **What's wrong:** `week.html` l.8 renders ✓/○ with `aria-hidden="true"`, and the `done` state is only a class. A screen reader hears two plain links.
- **Fix:** add `<span class="sr-only">{{ _('Done:') if x.done else _('To do:') }}</span>` before the link. Optionally replace the Unicode glyphs with the SVG check used elsewhere.
- **Cites:** WCAG 1.3.1; craft-floor "Unicode glyphs … standing in for icons".

**F17 · P2 · Demo bar select loses its name on phones (axe critical on all 12 student `_mob` captures).**
- **What's wrong:** style.css l.586 `.demobar label{display:none}` overrides the `.sr-only` label (`base.html` l.80). The accessibility statement claims "no serious or critical violations".
- **Fix:** remove `.demobar label` from that rule, or add `aria-label` to `#demo-p`. Demo-only, but it is a real false claim.
- **Cites:** WCAG 4.1.2; the axe `select-name` result in summary.json.

**F18 · P2 · Account shows the email twice.** Screen: `student_account_*` ("alex.morgan@demo.example · alex.morgan@demo.example").
- **Fix:** in `account.html` l.4, render `user.email` only when it differs from `user.username`. Also add a "Copy link" button next to the calendar URL; a small `forms.js` handler is CSP-safe.
- **Cites:** Nielsen 8.

**F19 · P2 · Unexplained codes on the task page.** Screen: `student_student-task-203_*`.
- **What's wrong:** "Learning outcomes: LO2, LO6" in the brief, then "CO2, CO6" under each criterion. Two code systems, neither expanded.
- **Fix:** use one term and give the full text in `<abbr title>` or a tooltip-free inline "(CO2: …)" on first use.
- **Cites:** clarify.md "jargon"; critique-rubric "Jargon Barrier".

**F20 · P2 · Public auth card position shifts between pages, and the form fades in.** Screens: `public_login_desk`, `public_forgot_desk`, `public_signup_desk`.
- **What's wrong:**
  - style.css l.187 `margin:auto 0 16px …` anchors the card to the bottom. Login sits mid-left, Forgot sits at the bottom with about 450 px of empty space above, and Signup sits at the top.
  - The sign-up form is washed out in **both** capture runs. Most likely the 0.5 s `signin-in` animation (l.190) is caught at the same moment each time (a guess); check in a real browser that it settles to full opacity.
  - Product sign-in should load straight into the task.
- **Fix:** use a fixed top offset (`margin:clamp(24px,10vh,96px) 0 16px clamp(16px,4vw,56px)`) so every auth page starts in the same place. Drop or shorten the entrance animation (≤150 ms, opacity only).
- **Cites:** operate.md "No orchestrated page-load sequences", "Motion conveys state, not decoration".

### P3: polish

**F21 · P3 · Decorative patterns on public pages.**
- **What's wrong:**
  - "ACROSS THE COUNTRY" eyebrow above the stats heading (craft-floor bans eyebrow labels).
  - Glass/backdrop-blur card (l.188).
  - Infinite animated gradient border while the form has focus (l.196).
  - All-caps stat labels.
  - "Signing in from Chicago (America)" (the visitor's own timezone, computed locally, not sent anywhere, but surprising).
- **Fix:** delete the eyebrow, use a solid `--paper` card with a soft shadow, show the gradient border once on focus without looping, use sentence-case labels. Consider dropping the "Signing in from" line.
- **Cites:** craft-floor "Refuse" list.

**F22 · P3 · One-sided accent bars and hero-metric tiles.**
- **What's wrong:** `.announce`, `.note`, `.expl`, `.card.nextact`, `.card.teamneed` and `.card.invite` all use `border-left:3-4px` (l.33, 47, 64, 170, 229, 249). The progress and attendance pages lead with "big number + small label" tiles ("85.2%", a bare "100%").
- **Fix:** swap the side bars for a full 1 px border plus a tint or a leading label. Label the attendance figure ("Attendance: 100 %") and keep it in body hierarchy.
- **Cites:** craft-floor "A bar down one side…", "Hero-metric template".

**F23 · P3 · Typography drift.**
- **What's wrong:** the body uses `-apple-system, "Segoe UI", Arial` (l.3), the top bar and tabs use Inter (l.528, 562), and headings use Georgia. Bangla glyphs therefore fall back inside Georgia headings. Number columns lack `tabular-nums`.
- **Fix:** add one `--sans` token: Inter, then Noto Sans Bengali, then system. Apply it to body and chrome, and keep Georgia for h1-h3 only. Add `font-variant-numeric:tabular-nums` to `td`, `.an-num` and `.stat b`.
- **Cites:** typeset.md; operate.md "One family is often right"; web-design-guidelines (tabular-nums).

---

## 3. Keep: what already works
- **Dashboard** (`student_student_*`): the greeting with "9 things on your list", one "Your next activity" callout with a single clear button ("Open tasks"), and a To do list grouped This week / Later with type badges (Team task, Meeting, Quiz, Draft, Revise). This is the LMS-research pattern. Fix only the overdue and count gaps (F1).
- **Top bar (desktop):** Search with a ⌘K hint, Ask AI (⌘I), a bell with an unread count, অ/EN, Help (?) and the avatar, all in one calm dark bar. The phone bar keeps Search, ✦, bell and avatar.
- **Timeline** (`student_timeline_*`): Overdue / Tomorrow / Next week / Later / Completed grouping, with dates in course time (Asia/Dhaka) and a status per row. This is the "what's due next" list the research asks for; promote it (F1, F2).
- **Copy voice:** short, honest, concrete ("Expected reply: within 2 working days (Friday and Saturday are not counted)", "A gap means no data, not zero", "only you and your course staff can read it"). Keep this tone.
- **Accessibility base:** skip link, 3 px navy `:focus-visible` ring, sr-only labels on every reply and booking field, `lang` switching, `scroll-padding` for the sticky bars (l.658), `prefers-reduced-motion` handling, a 24 px minimum (l.660), and an honest public accessibility statement with known exceptions.
- **The phone bottom bar** with an `aria-current` indicator and safe-area padding; tables that scroll instead of breaking.
- **Seat-map team picker** with legend, "only teams with free places" filter, your-team outline, and Leave team behind a disclosure (good error prevention).
- **Week "What you need to do"** checklist with "1 of 2 done" progress, and the **progress page's** "Do the next open item" call to action.
- **CSP-safe, no-JS-first patterns:** `<details>` disclosures, plain forms, JSON data in `<script type="application/json">`. Keep building on these.
- **Restrained navy palette** with semantic ok/bad/warn tokens and good contrast (muted #5C636B on #F8F9FA is about 5.8:1).

---

## 4. Modernisation plan: refinement only
Keeps the navy/orange identity, Georgia headings, current behaviour, copy meaning, server rendering and CSP (no inline scripts or styles; CSS in style.css; any JS in existing static files). Ordered by impact per effort.

1. **Overdue consistency (F1, F5).** One overdue rule shared by dashboard, Week, Team and Timeline, and a count that matches the list.
2. **One navigation model (F2, F4).** Same destinations and labels on desktop and phone, To do as a main tab, grouped More menu with `.tb-mh` subheads, Help kept on phones. Templates touched: `base.html` l.62-77 and style.css l.576.
3. **Language that works on phones and public pages (F3).** Wrap the public templates in `_()`; অ/EN switches the interface language everywhere; assistant language moves into the assistant. Files: `login.html`, `signup.html`, `forgot.html`, `accessibility.html`, `i18n/bn.json`, `base.html` l.30, `topbar.js`, style.css l.576, `account.html`.
4. **Team page diet (F24, F15).** Show only available classmates, collapse the full roster and the team list once the student has a team.
5. **Touch and overlay pass (F8, F9, F10).** A `pointer:coarse` 44 px rule, a single button scale, the Feedback tab and FAB folded into existing menus on phones, stacked narrow tables.
6. **Result-first task page and quieter pages (F6, F7, F11, F14, F15).** Score and feedback on top when graded, info-styled lock message, rubric closed by default, reply forms behind `<details>`, empty sections merged, team list collapsed after joining.
7. **Token and type tidy (F22, F23, Theming score).**
   - Add `--sans`, `--chrome-bg` (#11151C), `--chrome-fg`, `--radius` and a 4-step spacing scale to `:root`.
   - Replace the topbar, guide and callout hex values with tokens.
   - Swap the side bars for tint plus full border.
   - Add tabular numerals.
   - Use orange only as a highlight for the current step or next action (one place), so the palette reads as navy/orange without new loud surfaces.
8. **Public pages calm-down (F20, F21).** Fixed card offset, no fade-in, no glass or eyebrow. Keep the map, which supports the identity, but behind and quieter.
9. **i18n hardening (F12, F6).** Wrap status words, group headings and `blocked` messages in `_()`; replace string-built plurals (`dashboard.html` l.14 "have/has", `en_s`) with whole translatable sentences. Then capture the student pages in Bangla at 390 px to check overflow.

Expected effect, an estimate: audit total about 16/20 (A11y 4, Responsive 3, Theming 3, Integrity 3) and heuristics about 31/40.

Run notes: revision 2 is checked against the fresh captures in `shots/`; the first set is in `shots-v1-broken/`. Degraded single-context, delegated read-only run. The detector and live overlay were not run (engine not installed by design). Evidence comes from the provided captures, axe results and source reading. No Bangla-mode captures existed, so the i18n findings come from reading the templates. Questions skipped: delegated run.

---

# Teacher and admin areas

Scores (Impeccable audit, 0–4 per dimension; Nielsen 0–4 per heuristic):

| | Teacher | Admin |
|---|---|---|
| Accessibility | 3 | 3 |
| Performance | 3 | 2 |
| Theming | 2 | 2 |
| Responsive | 2 | 2 |
| Implementation integrity | 2 | 2 |
| Audit total | 12/20 | 11/20 |
| Nielsen | 25/40 | 24/40 |

Cognitive load: moderate. Design is authored, not generic: restraint and clear copy. The dark header uses raw hex values outside the tokens, and orange is almost unused.

## P1
- **F1. Shared pages show the wrong navigation.** An admin-only user sees teacher tabs and a Create menu on /courses, /account, /help and /notifications.
  - Where: `templates/base.html:9-11`. The portal fallback picks `teacher` when `last_portal in ('teacher','admin') and user.is_grader`.
  - Fix: resolve `admin` first when last_portal is admin and the user has the admin role. Show teacher tabs only for a course the user actually teaches. (WCAG 3.2.3, H4)
- **F2. Grading has no batch path.** 17 provisional marks each need their own link.
  - Fix in `teacher/grading.html`: a checkbox column with accessible names, plus one server-side "Release selected (n)" / "Release all from <marker>" form. Show the TA mark inline.
- **F3. 24 buttons render as raw browser buttons.** "Remove" looks the same as "Make optional" in office hours and materials.
  - Cause: only `nav .linkbtn` is styled (`style.css:15`).
  - Fix: make `.linkbtn` global. Use `btn small danger` for removals and `btn small secondary` for toggles (`officehours/staff.html:12`, `teacher/materials.html`).
- **F4. An empty join code prints "None"** (`admin/courses.html:13`).
  - Fix: `{{ c.join_code or '–' }}`. Grep for other nullable values printed raw.
- **F5. The task page's marking column has empty inputs and one Save per row** (60 forms).
  - Fix: pre-fill `value`; one form with "Save changed marks" at the top and bottom; `inputmode=decimal`; translate the label and placeholder (`teacher/task.html:17`); two-line rows on phones.
- **F6. The work pages don't count or order what needs attention.**
  - Fix:
    - Grading: counts in the headings; order not marked → late → provisional; add a filter.
    - Tasks: a "To mark" column.
    - Attendance: lowest attendance first, or a "below 75%" badge.
    - Navigation: a count on More, e.g. "More (1)".
- **F7. Phone tables lose context and push actions off-screen.** IDs and headers break mid-word, and Save/Review sit past the edge.
  - Fix: a `table.stack` variant at ≤700 px with `td::before{content:attr(data-label)}`, a sticky first column on `.matrix`, and `nowrap` on headers, IDs and dates.

## P2
- **F8. Destructive actions happen at once.**
  - Where: Remove material, Remove slot, Archive term (styled as a solid primary button), Reset link.
  - Fix: a confirmation page or a 30-second Undo flash; Archive as a secondary button.
- **F9. The System page reports problems in plain text.** "No backups" and "80% disk" look like any other line, and "asleep" is green.
  - Fix: a warning callout with "Run a backup now", plus text badges.
- **F10. The audit log reads like machine output:** raw action codes, JSON details, "user:2180".
  - Fix: translated labels, targets linked by name, key/value details inside `<details>`, an Action select, and a failed badge.
- **F11. Long tables are hard to scan.**
  - Fix: `font-variant-numeric:tabular-nums`, right-aligned `.num`, sticky `th` below the header, sort links, the People filter bar copied to Teacher › Students, and the duplicate username/email column dropped.
- **F12. No paging** on the audit log (2,885+ rows, 40,000 px) or People.
  - Fix: pages of 100 rows with "Showing 1–100 of N".
- **F13. One table per week means columns don't line up** (Quizzes, Courses).
  - Fix: one table with group rows. Move edit into the actions column, and label Lock by its effect.
- **F14. Create forms crowd out the lists.**
  - Fix: list first, an "Add …" button next to the h1, and the form inside `<details id="new">`.
- **F15. Conditional fields are always visible** (penalty %, team, file vs link, Notify recipients).
  - Fix: hide them with CSS `:has()` or the existing forms.js.
- **F16. Course setup is a 7,163 px page with five separate Saves.**
  - Fix: a section nav at the top and an unsaved-changes notice (course_setup.js).
- **F17. Floating widgets cover content.** The assistant button overlaps the column, and on phones the Feedback tab covers table columns.
  - Fix: move Feedback into More on phones, add `scroll-padding-bottom`, and move the assistant button outside the column.
- **F18. Untranslated accessible names and strings** (`admin/terms.html:8-13`, `teacher/task.html:17`, `admin/dashboard.html`).
- **F19. The dashboards have too many equal-weight primary buttons** (13 on the teacher dashboard).
  - Fix: order the items by consequence and group them; one primary button, the rest secondary; trim the admin quick actions to about 4.

## P3
- **F20.** Fix the grammar ("1 teams have not submitted") and the missing spaces; space out the Notify radios.
- **F21.** Fill empty `<th>` with sr-only "Actions" (axe, 11 pages).
- **F22.** Make the "Add …" headings h2 (axe heading-order).
- **F23.** `style.css:586` `.demobar label{display:none}` causes the axe critical select-name error. Use sr-only instead.
- **F24.** "ZIP" ×5 (`teacher/tasks.html:7`): add an aria-label naming the assignment.
- **F25.** Small details:
  - Replace the ✨ emoji with the sparkle SVG.
  - Make the grey notification dot stand out.
  - Add relative dates ("in 2 days").
  - Explain Terms "Order".

## Keep
- The teacher dashboard's "Needs you now", and the admin "Requires attention" panel.
- The calm copy that states consequences.
- Badges that use word + colour + border.
- The messages queue with waiting time.
- The People filter bar.
- The overview matrix legend.
- Notify's preview and test send.
- The skip link, focus ring and reduced-motion support.
- The phone bottom bar.
- The header: Search ⌘K, Ask AI, bell, Help, Create.

## Plan (refinement, CSP-safe)
1. **Correctness:** F1, F3, F4, F21–F24.
2. **Grading efficiency:** F2, F5, F6.
3. **Table system:** tabular numbers, sticky headers, `table.stack`, sticky first column, paging, group rows.
4. **Orange gets a job:** `--attn:#B35200` only for counts of waiting work; navy stays the action colour; one primary button per dashboard (F19).
5. **Tokenise the header:** hex values into `:root`; Inter for the body, Georgia for headings; no emoji.
6. **Disclosure and safety:** F14, F15, F8, F16, F17.
7. **Admin readability:** F9, F10, F18.
