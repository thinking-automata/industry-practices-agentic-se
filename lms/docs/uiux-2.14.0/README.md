# 2.14.0: one token system and a dark theme (before and after)

Jahidul's pick from `docs/look-and-feel-preview.html`: "Small + Medium + dark". The layout, navigation, navy accent, dark top bar and
sign-in map stay as they were. Sans headings, Tiro Bangla headings and a sidebar shell were not picked and are not in this release.

Every page comes in three versions:

- `before-*`: 2.13.3-rc.1 (light only).
- `after-light-*`: 2.14.0-rc.1, light theme.
- `after-dark-*`: 2.14.0-rc.1, dark theme.

Captured on the local copy (demo personas, synthetic data) on 25 Dec 2026: desktop 1280 px, phone 390 px, and Bangla on a phone.

| Page | Files |
| --- | --- |
| Student home | `*-student-home-desktop.png`, `*-student-home-phone.png` |
| Teacher dashboard | `*-teacher-dashboard-desktop.png` |
| Grading | `*-teacher-grading-desktop.png` |
| My progress (chart) | `*-student-progress-chart-desktop.png` |
| Sign-in | `*-login-desktop.png`, `*-login-phone.png` |
| Bangla | `*-bangla-student-home-phone.png`, `*-bangla-login-phone.png` |

## What changed

**Tokens**
- A 12-step neutral ramp (`--n1` … `--n12`), one navy accent, orange only for waiting work, and ok, warn, bad and info status colours.
- There is no raw colour outside the token blocks.
- `charts.js`, the architecture diagram and the sign-in map read the same tokens.

**Type, space and shape**
- Type scale at about a 1.2 ratio on a 16 px body.
- Nothing under 12 px, except the notification dot and the seat-key glyph.
- 8 px spacing scale, 4-8 px radii, borders rather than shadows.
- Motion runs only when reduced motion is off.

**Bangla**
- 1.05× size and a 1.7 line height.
- No letter-spacing or capitals on text that may be Bangla.

**Dark theme**
- The same tokens, remapped. The choice is Light, Dark or System, under Theme in the account menu.
- The choice is kept in the browser. `theme.js` in `<head>` applies it before the page paints. The CSP allows it because it is a same-origin file.
- System follows `prefers-color-scheme`.
- E-mail previews and exported records stay light.

## Checks

- Tests: 633 passed. `test_v2140.py` checks every text token pair for WCAG AA (4.5:1) in both themes, and the status dots and chart series for 3:1.
- `tools/a11y_scan.py`: 26 pages × 2 widths × light and dark, 0 serious or critical.
- axe on 80 captures per theme (admin, teacher, student, public; 1280 and 390 px): no violations of any impact in light or dark.
