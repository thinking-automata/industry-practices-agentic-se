# 2.13.2: before and after

Local copy, demo personas (synthetic data). "Before" is 2.12.17-rc.1 (the UI/UX audit captures). "After" is 2.13.2. Desktop is 1280 px wide; phone is 390 px. The pages are captured full length.

| Page | Desktop | Phone |
|---|---|---|
| Student home | [before](before-student-home-desktop.png) · [after](after-student-home-desktop.png) | [before](before-student-home-phone.png) · [after](after-student-home-phone.png) |
| Teacher dashboard | [before](before-teacher-dashboard-desktop.png) · [after](after-teacher-dashboard-desktop.png) | [before](before-teacher-dashboard-phone.png) · [after](after-teacher-dashboard-phone.png) |
| Login | [before](before-login-desktop.png) · [after](after-login-desktop.png) | [before](before-login-phone.png) · [after](after-login-phone.png) |

Bangla, after only, because these pages could not show Bangla before 2.13.0:
- [student home](after-student-home-phone-bangla.png)
- [To do](after-todo-phone-bangla.png)
- login: [phone](after-login-phone-bangla.png) · [desktop](after-login-desktop-bangla.png) (2.13.3: fully Bangla, statistics card included)

## What changed
These shots show 2.13.0, 2.13.1 and 2.13.2 together. The navigation, To-do and language changes came in 2.13.0.

The 2.13.2 polish:
- Inter for body text (headings stay Georgia).
- Orange only for counts of waiting work.
- One primary button per dashboard.
- No fade-in, glass or eyebrow label on the sign-in card.
- 44 px touch targets.
- On phones, the Feedback tab and the assistant button no longer float over the page.

Kept: the layout, the navy accent, the dark top bar, the sign-in map and card, and every page structure.

In "before-login-desktop.png", the "Signing in from …" line is blanked. It showed the capture machine's time zone, and 2.13.2 removes that line.
