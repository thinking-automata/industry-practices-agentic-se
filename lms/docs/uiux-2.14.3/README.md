# 2.14.3: one sign-in box (before and after)

Jahidul asked for one box instead of two. The login sits at the top of the "Eight divisions" box, so there is no separate login
panel: one vertical box on the right, with the map on the left. The figures should also change by themselves.

**Layout**
- Wide screens: the pencil sketch of Bangladesh stays the page backdrop, with the map on the left. One vertical box on the right holds:
  - a compact sign-in form at the top (same content: heading, intro line, fields, button, forgot and sign-up links, teacher-account note);
  - under one hairline, the "Eight divisions" figures: six tiles, the division buttons and the source line.
- The box is transparent: the page colour shows through, with one hairline border, no second card and no shadow.
- The flag disc, the globe disc and the tilt of the box are gone.
- Phone: the same box, form first, so sign-in stays above the fold. The tiles go two across and the buttons wrap.
- Sign-up, forgotten password, reset, two-step and verify pages use the same box.

**Behaviour**
- Clicking a division on the map or a division button updates the figures, as before.
- The figures also move to the next division every 10 seconds (whole country, then the eight divisions), and a click restarts the count.
- Pause:
  - a Pause / Play button stops it (WCAG 2.2.2);
  - it also holds while the pointer or keyboard focus is in the box;
  - it starts paused under reduced motion.
- Automatic changes are not announced to screen readers; a click still announces the new figures.

**Files**
- `before-*` is 2.14.2 as it was live on 25 Dec 2026; `after-*` is the local copy.
- Each name gives the page, the language (en or bn), the theme (light or dark) and the width (desk = 1280 px, mob = 390 px).

**Checks**
- axe on login, sign-up and forgotten password, in EN and BN, light and dark, at 1280 and 390 px: 0 violations, no overflow, no sideways scroll.
- Tests: 647 passed.
