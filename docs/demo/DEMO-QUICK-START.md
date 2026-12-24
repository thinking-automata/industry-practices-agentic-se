# Demo quick start (LMS 2.4)

The LMS has a permanent, built-in demonstration course: **DEMO-SE301 Software Engineering**, a 12-week semester with 60
students, 2 faculty, 3 teaching assistants and a demo administrator, 15 project teams, 5 assignments, 6 quizzes, weekly
reflections, meetings, peer feedback, discussions and notifications. Everything is synthetic and stored in the real database,
kept apart from real courses and people. Work done in the demo persists until you reset it.

## Open it

1. Sign in as an administrator.
2. Open **Demo Centre** in the admin navigation (`/admin/demo`). The first time, press **Create the demo course** (about a second).
3. Choose a persona under **Experience as**, a **featured scenario**, or one of the two **recording journeys** (student, teacher).

The Demo Centre is on only where the environment sets `DEMO_CENTRE=1` (2.12.10). The local `docker-compose.yml` sets it; on the
live server it is set in `/opt/agentic-se/.env` (on since 24 Dec 2026). Without it, the demo pages answer 404 and no link points at them.
4. A dark **DEMO MODE** banner stays on every page: switch persona, go to the next guided step, open the **demo inbox**, or
   **Return to Demo Centre**.

There are no demo passwords. Personas cannot sign in at the login page; only an administrator reaches them, through the Centre.

## Before a presentation

| You want | Do this in the Centre |
|---|---|
| The original Week 6 state | **Semester stage** → Week 6 → tick the confirm box → **Load stage** (this is the reset) |
| Another point of the semester | Load Week 1, 3, 10, 12 or Completed |
| Keep your own prepared state | **Snapshots** → name → **Save snapshot**; restore it later |
| Dates that look current again | **Demo clock** → **Refresh dates to today** |
| Show time passing | **Advance one day** / **Advance one week** (demo dates only) |
| Check the data | **Data validation report** (`/admin/demo/validate`) |

## Five-minute tour

| Time | Persona | Show |
|---|---|---|
| 0:00 | (Centre) | 60 students, 15 teams, the stage and validation report |
| 0:30 | Alex Morgan | Home: next activity, coming up, since your last visit; My progress |
| 1:30 | Sofia Ahmed | Team matrix: free, taken, locked places; join one |
| 2:30 | Olivia Hassan | Demo inbox → "Open the link as Olivia" → accept the invitation |
| 3:30 | Dr Amelia Rahman | Grading: provisional marks from the TAs → approve and release; Analytics → Individual student |
| 4:30 | (Centre) | Load Week 6 again: everything is back |

Longer scripts (15 and 30 minutes) are in [DEMO-SCENARIOS.md](DEMO-SCENARIOS.md).
