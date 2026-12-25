# 2.14.2: the guided tours in Bangla

Screenshots of the local copy (demo data), 25 Dec 2026, with the interface in Bangla. They cover the student, teacher and admin tours,
light and dark, desktop (1280 px) and phone (390 px). Each shot is one of these states:

- step 1;
- step 3;
- the "পরিচিতি চালিয়ে যাবেন?" screen shown after pausing.

**What is translated**
- Every step title and text.
- The buttons: আগের, পরের ধাপ, শেষ, পরিচিতি বাদ দিন, পরে চালিয়ে যান, নিজে ঘুরে দেখব.
- The step counter ("ধাপ 3 / 14") and the welcome and resume screens.

**How it works**
- The words are translated on the server through `_()` and `bn.json`, and they reach `tour.js` in the page's JSON data block.
- `tour.js` has no English text of its own, and the strict CSP is unchanged.
- Teacher and admin pages themselves stay in English in this release; only their tour steps are translated.

**Checks**
- 36 tour states (3 roles × 3 states × 2 themes × 2 widths):
  - axe found no violations;
  - no tour box overflows on a 390 px phone;
  - no Latin words in the tour boxes.
- `tests/test_v2141.py` fails if a tour string in Bangla contains English.
