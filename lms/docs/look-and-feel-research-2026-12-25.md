# Look and feel: research and change options (25 Dec 2026)

This document is research and recommendations only; nothing is decided or built yet. It goes with `docs/uiux-audit-2026-12-25.md`. The house rules for anyone doing this work are in `.claude/skills/lms-look-and-feel`.

## 1. Where the look stands today (2.13.0)

The LMS reads as authored, not templated: an ash canvas, white paper, Georgia headings, hairline tables, a navy accent, a dark top bar and plain copy. Keep that identity.

What holds it back:
- **Colour lives in many places.** `style.css` has 182 raw hex values and only 10 tokens in `:root`. The top bar, tabs, guide, callouts and feedback tab each carry their own colours.
- **Too many sizes.** There are 19 different font sizes (11, 11.5, 12, 12.5, 13, 14, 15 … 26 px), and 19 rules use sizes under 12 px. That is too small for Bangla, whose conjuncts need room.
- **Three font stacks are mixed in one view:** Georgia, the system font or Arial, and Inter.
- **Bangla headings don't match.** Georgia has no Bengali letters, so Bangla headings fall back to Noto Sans Bengali, a sans font, while English headings stay serif.
- **Corners and depth are inconsistent:** radii of 4, 6, 8, 9, 10 px and 50%. There are shadows from 6 px up to 48 px; the login card uses `0 18px 48px`. The sign-in page has a glass card, a fade-in and an animated border.
- **Orange (the brand) has no job.** It appears only on the "AI Assessment" button.

## 2. What the evidence says

- **A calm, consistent look raises trust and perceived usability** (Kurosu & Kashimura, CHI 1995; Tractinsky et al., 2000).
- **Readable size and spacing matter more than which font.**
  - Readability and comprehension kept improving up to 18 pt (Rello et al., CHI 2016).
  - Each reader's best font differs, and no single font is best for everyone (Wallace et al., TOCHI 2022).
  - Line length of 50–75 characters works best (Baymard).
- **Decoration hurts learning; mild warmth helps.**
  - Decorative "seductive details" lower retention and transfer (Rey, 2012 meta-analysis).
  - Pleasant colour helps retention (d≈0.39) and comprehension (d≈0.32) (Brom et al., 2018).
- **Dark mode:** light reads better for most people. Offer dark as an option for low vision and for people who prefer it (NN/g, 2020).
- **LMS redesigns go for less cognitive load, not trendier looks.**
  - Moodle 4.0 rebuilt its navigation after usability testing.
  - Canvas simplifies one workflow at a time.
  - Open edX moved to design tokens (Ulmo, Jan 2026).
- **Durable trends:**
  - neutral palette plus one accent;
  - colour tokens in CSS variables, OKLCH colour;
  - 8 px grid, tabular numbers, container queries;
  - optional dark mode.
- **Fads to avoid in an LMS:** glassmorphism (NN/g warns about it), neumorphism, claymorphism, heavy gradients, large "expressive" radii.
- **Bangla:** no authority publishes a line-height figure. The W3C Bengali layout draft (2026) leaves it open. Practice is 1.6–1.75 for body text. Bangla looks smaller than Latin at the same px, so size it about 1.05–1.1× larger. Fonts (all OFL): Noto Sans Bengali (variable), Tiro Bangla (serif, pairs with Georgia), Hind Siliguri, Anek Bangla.

## 3. Projects to learn from (stars checked 25 Dec 2026)

| Project | Stars | What to borrow |
|---|---|---|
| shadcn/ui | 131.6k | Neutral token set, hairline borders, 6–8 px radius, a small set of semantic tokens. Copies straight into plain CSS. |
| Tailwind CSS v4 | 99.2k | OKLCH neutral ramp and the 4/8 px spacing scale, as plain variables. |
| Tabler | 42.3k | The closest match to the teacher and admin dashboards: dense tables, small badges, card plus hairline. Plain CSS. |
| Radix Themes / Colors | 8.9k | The 12-step colour scale: which step is for backgrounds, borders or text, in light and dark pairs. |
| Primer (GitHub) | 13.1k | Restrained borders, a strong focus ring, data tables built for long work sessions. |
| Carbon (IBM) | 9.7k | Table density modes (compact, short, tall), productive type scale. Fits the grading screens. |
| GOV.UK Frontend | 1.5k | The most researched accessible forms: focus state, error summary, 19 px body text. |
| Open Props | 5.6k | Ready-made CSS variables: sizes, easings, OKLCH ramps. |
| Moodle 4/5, Canvas (Instructure UI), Open edX Paragon, Frappe LMS | 7.7k / 0.5k / 0.1k / 3.5k | How LMSs are modernising: navigation, tokens, a grey UI with one accent. |

## 4. Skills (vetted; installed in `.claude/skills`)

| Skill | Source and stars | Used for |
|---|---|---|
| `interface-design` | Dammyjay93, 6.3k, MIT | Built for dashboards and tools: type ratio, text levels, depth strategy, tokens, states. |
| `make-interfaces-feel-better` | jakubkrehel, 4.7k, MIT | Small polish that reuses the existing tokens: states, steady layouts, radii, tabular numbers. |
| `hallmark-craft` | Nutlope/hallmark, 72.7k, MIT, reference files only | Exact numbers: OKLCH layers, spacing, surface ladder, one shadow, z-index, durations, tables, dark mode. |
| `motion-and-delight` | emilkowalski 68k + impeccable, reference files only | When not to animate, durations, reduced motion, caring empty and error states. |
| `impeccable-review`, `ui-ux-pro-max`, `web-design-guidelines`, `accessibility`, `frontend-design` | installed earlier | Audit, critique and checklists. |
| `lms-look-and-feel` | local | House rules: Bangla, tokens, calm style. These win over the others. |

Not installed:
- taste-skill: runs a node hook; built for marketing pages.
- Hallmark's scripts and fonts: install hooks, call an external image API, use CDN fonts.
- theme-factory and brand-guidelines: off-task.

Warning: ui-ux-pro-max recommends **Claymorphism** for "Educational App" and "E-learning". That suits children's or consumer apps, not a university LMS.

None of these skills cover Bangla typography, so the local house rules fill that gap.

## 5. Change options

### Small (low risk, about 1 day; the look stays the same, only cleaner)
1. Move every raw hex into `:root` tokens, using a 12-step neutral ramp with semantic names. The look doesn't change, but the code becomes manageable and dark mode becomes possible.
2. Cut the type scale to 5 sizes (13, 14, 16, 20, 26 px; about a 1.2 ratio). No text under 13 px; Bangla text at least 14 px.
3. Use tabular numbers in every table, and set `nowrap` on IDs and dates.
4. Settle on two radii (6 px for controls, 8 px for cards) and one shadow, for popovers and dialogs only.
5. One focus ring everywhere (3 px navy with a white offset), never hidden under the sticky bars.
6. Give orange its job: counts of waiting work (bell, badges, "More (n)").

### Medium (visible polish, 2–4 days; same layout)
1. **Bangla typography.**
   - Self-host Tiro Bangla for headings, paired with Georgia, so Bangla headings are serif too.
   - Bangla body line-height 1.7, and Bangla about 1.08× larger.
   - Subset fonts with `unicode-range`, so English-only pages don't download Bangla fonts.
2. **One body font.** Either keep the system sans (the fastest option) or use Inter, which is already self-hosted. Georgia stays for headings.
3. **Two densities:** comfortable for students (44 px touch rows), compact for teacher tables (32–36 px rows, sticky header).
4. **Calmer sign-in page:** keep the map and card; remove the glass, the fade-in and the animated border; one soft shadow.
5. **States everywhere:** hover, active, disabled, loading and error states for buttons and fields, plus empty states with a next step.
6. **Motion:** 150–200 ms colour and opacity changes only, and nothing on grading pages.

### Large (more effort, 1–2 weeks; changes the feel, so it needs your decision)
1. **Dark mode:** follows the device setting, with a manual toggle. Built from the tokens in step S1, not by inverting colours.
2. **Navigation shell:**
   - Teachers and admins on wide screens get a left sidebar instead of top tabs (the Moodle 4 / Frappe LMS pattern).
   - Students keep top tabs and the phone bottom bar.
3. **Headings in sans:** drop Georgia for a single modern sans (Inter plus Noto Sans Bengali). This is the biggest identity change. Research does not say serif or sans is better on screen, so this is a brand choice.
4. **Fresher palette in OKLCH:** the same navy, but a refined neutral ramp and a defined accent for each state, all checked for AA.
5. **Data views:** styled charts with the shared palette, accessible chart colours and text alternatives.

## 6. Recommendation
- Do all of **Small** and **Medium**. They follow the evidence, keep the identity and fix the real gaps (Bangla, consistency, density).
- From **Large**, the dark mode is a good next step once the tokens exist.
- The sidebar shell and the switch to sans headings change the look most. Decide on those only after you have seen a side-by-side preview.
