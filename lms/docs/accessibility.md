# Accessibility (WCAG 2.2 AA): how it is checked

The statement for users is at `/accessibility` (linked in every page footer).

## Automated scan (every release)

There is no CI pipeline in this repository, so the scan is a release-checklist step, run against a local stack with two
temporary accounts (a student and a teacher in course 1), deleted afterwards:

```bash
A11Y_BASE=http://127.0.0.1:8110 A11Y_STUDENT=... A11Y_TEACHER=... A11Y_PASSWORD=... python tools/a11y_scan.py report.json
```

- axe-core 4.14.1 from the npm registry, pinned by its sha512 integrity; the script refuses to run on a mismatch.
- Rules: WCAG 2.0, 2.1, 2.2, levels A and AA (`wcag2a wcag2aa wcag21a wcag21aa wcag22aa`).
- Pages: 16 student pages (including sign-in, My account, notifications, timeline and this statement) and 10 teacher pages, each at
  1280 px and 375 px. Exit code 1 on any serious or critical violation.

## Results, 2.12.9 (22 December 2026)

| Run | Serious or critical | Moderate or minor |
|---|---|---|
| Before (2.12.8) | 4 rules on 26 pages: language button name, logo link name on phones, unlabelled CSV input, a sideways-scrolling table not reachable by keyboard | none |
| After, English | 0 | 0 |
| After, student in Bangla | 0 | 0 |

## Not automated (left for a person)

- A full NVDA (Windows) and TalkBack (Android) pass of the main tasks.
- Teacher and admin pages beyond the 10 scanned; the demo centre; the architecture and live-grid showcase pages.
- Teacher-supplied files and repository week pages (their authors' responsibility; the statement says so).
