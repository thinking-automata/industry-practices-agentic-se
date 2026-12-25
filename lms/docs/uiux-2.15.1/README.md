# 2.15.1: course timeline fixes (after shots)

Three fixes from the 2.15.0 review. Shots are of the local copy with demo data on 25 Dec 2026: student and teacher, EN and BN,
light and dark. `*-desktop.png` is the timeline panel at 1280 px and `*-phone.png` the whole page at 390 px.

1. **Labels never collide.**
   - Each label is placed from its real rendered box (name and date together, at the real font size; Bangla is taller).
   - The three levels are spaced by the tallest label, and the ticks, brackets and track height move down with it.
   - A label that has no room on any level is left out; its dot keeps the name, and the card lists the item.
   - Placement runs again after the fonts load (`document.fonts.ready`) and on resize.
2. **Labels stay readable over the needle and the Today line.** Labels sit above them on the paper colour.
3. **The teacher card lists every milestone of the week with class totals:**
   - assignments: submitted / expected, late, to mark, provisional;
   - graded quizzes: attempted / class;
   - reflections and documents: submitted / expected;
   - peer feedback: completed / expected;
   - team formation: teams formed and students without a team;
   - meetings: team, with meetings at the same time grouped into one line ("12 team meetings: Team 01, Team 02, …");
   - check-ins: shown only from 3 answers.

   No student is named.

**Also changed.** Dots closer than 24 px now share one dot (WCAG 2.5.8 target size). Its accessible name lists every item, and its label shows the first with "+N".

**Checks**
- Tests: 660 passed.
- axe on 16 combinations (student/teacher × EN/BN × light/dark × 1280/390): no violations.
- Overlapping label boxes: 0 in all 16 combinations.
