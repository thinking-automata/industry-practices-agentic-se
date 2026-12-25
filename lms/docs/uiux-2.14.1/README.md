# 2.14.1: the Bangla student pages, in Bangla words (after shots)

Phone (390 px) captures of the local copy with demo data, 25 Dec 2026, in Bangla, in the light and dark themes. For the before state,
compare `before-bangla-light-student-phone.png` (2.14.0) with `bangla-light-student-phone.png`.

**Glossary.** One Bangla word for each idea, recorded in `app/i18n/bn.json` and pinned by `tests/test_v2141.py`:

| English | Bangla |
| --- | --- |
| Team | দল |
| Teacher | শিক্ষক |
| Student | শিক্ষার্থী |
| Submit | জমা দিন |
| Deadline / due | শেষ সময় |
| Overdue | সময় পেরিয়েছে |
| Feedback | মতামত |
| Quiz | কুইজ |
| Assignment | অ্যাসাইনমেন্ট |
| Draft | খসড়া |
| Reflection | রিফ্লেকশন |
| Meeting | মিটিং |
| Material | পাঠ উপকরণ |
| Grade | গ্রেড |
| Mark | নম্বর |
| Practice set | অনুশীলন সেট |
| Attempt | চেষ্টা |

**Kept in Latin letters.** Content teachers write, Latin digits, product names (LMS, AI, GitHub, Google Calendar), and the English
labels of other apps' own menus (for example "Other calendars → From URL").

**Team names.** A team name that already starts with "Team" or "দল" is shown alone, so "Team Team 02" no longer appears.

**Checks.**
- axe on 88 captures per theme, including the eight Bangla student pages: no violations of any impact in light or dark.
- Tests: 643 passed.
