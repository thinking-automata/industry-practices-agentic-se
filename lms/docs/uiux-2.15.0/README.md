# 2.15.0: the interactive course timeline

Built like Jahidul's reference timeline (the "DSCC AI Rollout Timeline" artifact), for students (at the top of To do) and teachers
(Teacher › Timeline, linked from the dashboard and More › Class). Screenshots are of the local copy with demo data on 25 Dec 2026,
covering student and teacher, EN and BN, light and dark:

- `*-desktop.png`: the timeline panel at 1280 px;
- `*-phone.png`: the whole page at 390 px.

## What it shows

**Legend and bar**
- The legend shows the teaching weeks, the exam period, the holiday and exam bands, and the deadline dots.
- The bar has one segment per course week, coloured from nine muted phase tokens with light and dark values.
- Clicking a segment moves the marker there.

**Bands**
- Striped bands mark the exam period after the teaching weeks and any course holidays (Course setup › Calendar).

**Milestones**
- Each milestone has a dot button with an aria-label of name and date, a line and a label.
- Students see the same items as their To do list: assignments, quizzes, reflections, peer feedback, meetings, team deadline and invitations. They come from `timeline._course_items`, so the list and the bar never disagree.
- Teachers see every course deadline: assignments, graded quiz windows, team deadline, peer-feedback forms and reflection or document deadlines.

**Ticks and spans**
- Week ticks show the date and "Week n", in mono with tabular numerals.
- Span brackets mark "Teaching weeks" and "Exams / final project".

**Needle**
- The needle has a flag ("Week 6 · 25 Dec"), role=slider and aria-valuetext.
- Keys: ← / → move half a week, Page Up / Page Down a week, Home / End the ends. It can also be dragged.
- It starts at today, and today also has a dashed "Today" line.

**Card**
- The card has a phase-coloured stripe and a pointer that follows the needle, a heading with the date range, a chip and numbered points.
  - Students: what is due that week, with its state (done, due, overdue, missed, revise) and a link to each item.
  - Teachers: per task, submitted out of expected, late, waiting to grade and provisional marks waiting for release; graded-quiz attempts; the check-in count (shown only from 3 answers).
- Tags list the week's materials and quizzes, plus open questions for teachers. A link goes to the week (students) or to Grading (teachers).
- The card fades in when the week changes; the fade is off under reduced motion.

**Hint line**
- A hint line with keyboard keys sits under the card.

## Changes from the reference

- **Phases.** Phases are course weeks; units are not grouped, because courses have no unit groups. The legend therefore shows kinds (teaching weeks, exam period, bands, dots) instead of one swatch per phase, and the bar segments carry the week number.
- **Label overlap.** The reference cycles three label levels. Here each label takes the first level with room, and a label that would overlap is left out. Its dot keeps the name for screen readers and as a tooltip, and the card lists the item.
- **Touch dragging.** touch-action is set on the needle, not the whole track. Dragging the needle by touch never scrolls the page, and a swipe on the rest of the track still scrolls the timeline sideways on a phone.
- **House style.** Fonts and sizes follow the house rules: Inter, Georgia and JetBrains Mono, no text under 13 px, and no Google fonts.
- **Without JavaScript.** The panel stays hidden and the grouped To do list (students) or the week-by-week list (teachers) is the page.

## Checks

- Tests: 657 passed. `tests/test_v2150.py` checks:
  - the builder against the To do items and states;
  - that no student sees another student's work;
  - the teacher counts and the check-in rule;
  - EN and BN rendering;
  - CSP safety;
  - AA contrast of the phase colours in both themes.
- axe on the student and teacher timeline pages, EN and BN, light and dark, 1280 and 390 px: no violations, and no sideways page scroll.
- Keyboard-only check: ←/→, Home/End and a milestone dot with Enter all move the marker and change the card.
