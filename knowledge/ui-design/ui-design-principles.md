---
name: ui-design-principles
description: Catalogue of UI design principles with stable ids (H, D, S, L, R, T, C, M, I, W, V, X) for auditing or designing web pages, data reports, dashboards, mobile apps and tool landing pages; consult it when a finding or a design decision needs its principle.
version: 0.1.0
---

# UI design principles

Each principle has an id, the rule, and how to check it. Findings cite the id. Thresholds marked "measured" are
checked by `design-review`'s `check_metrics.py`; the rest are judged from screenshots and the code.

## Contents

- H — Purpose and hierarchy
- D — Density and progressive disclosure
- S — State encoded in form
- L — Layout and grid
- R — Responsive
- T — Typography and numbers
- C — Colour and themes
- M — Media
- I — Interaction and accessibility
- W — Words
- V — Data integrity
- X — Technical
- Measured thresholds

## H — Purpose and hierarchy

- **H1 One job.** Name the one thing the screen is for before designing. Check: after five seconds a viewer can say
  what the screen tells them.
- **H2 Summary, then detail, then evidence.** Answer first, then the list or table, then method, sources and
  rejected data.
- **H3 The answer is in the first screen.** The opening block is sized by content, never by the viewport.
  Measured: opening block ≤ 40 % of the first screen height.
- **H4 One primary number per element.** Each card or row has one value the eye lands on; the rest is smaller.
- **H5 Show the value that drives the decision.** Total cost rather than list price, time left rather than a
  timestamp, change rather than two raw numbers.

## D — Density and progressive disclosure

- **D1 Decide what is always visible.** Every field is assigned to always visible, on demand, or a separate section.
  Long text is never "always visible".
- **D2 Unbounded text never sits in a fixed slot.** Notes, reasons and logs go to an expandable row, a dialog or a
  side panel, not into a table column or a card face.
- **D3 Predictable item height.** Titles clamp to one or two lines with the full text on demand. Measured: in a
  list or table, the tallest row ≤ 1.6 × the median row and the median ≤ 120 px.
- **D4 Few columns.** Five to seven columns in a human-facing table. Measured: ≤ 7 columns.
- **D5 Missing values are a visible state**, never an empty cell.

## S — State encoded in form

- **S1 Important state is visible without reading**: chip, stripe, icon or row tint.
- **S2 Semantic colours are separate from the brand accent**, and colour is never the only signal.
- **S3 Labels are generated from data**, so one state always looks the same.
- **S4 Conditions sit next to the value they qualify**, not in a footnote.
- **S5 Make comparison visual**: a proportion bar, the gap to the best, a sparkline.

## L — Layout and grid

- **L1 Fixed skeleton, variable content.** Fixed column widths and one flexible column; content never widens the
  layout.
- **L2 Spacing comes from layout** (`gap`), with the same inner padding on every element of a kind.
- **L3 Borders, fills and shadows only set off a separate object.**
- **L4 One strong visual accent per page**, taken from the subject; everything around it stays quiet.
- **L5 The column count fits the items**: no lone card in the last row, no stretched empty boxes.

## R — Responsive

- **R1 The page never scrolls sideways.** Only tables, code and diagrams may be wider, each in its own scroll
  container. Measured: document overflow 0 px at 390, 768 and 1366 px.
- **R2 Narrow screens restructure**: tables become cards, side columns move below, secondary fields hide.
- **R3 Side gutter ≥ 16 px, plus the safe-area insets.**
- **R4 Grid and flex children holding text have `min-width: 0`.**
- **R5 Touch targets are at least 32 px, 44 px for primary actions.** Measured at 390 px: no interactive element
  smaller than 32 px in either dimension.

## T — Typography and numbers

- **T1 Typefaces have roles** (display, text, data) and real fallbacks.
- **T2 A fixed type scale** of five or six sizes; hierarchy by size and weight, not colour.
- **T3 Numbers in columns use tabular figures**, align right and do not wrap.
- **T4 Locale formats**: decimal separator, currency, unit, dates; every number has its unit.
- **T5 Readable text.** Running text 60–75 characters per line; balanced headings. Measured: no visible text under
  12 px.

## C — Colour and themes

- **C1 Every colour is a token** defined in one place; components use only tokens.
- **C2 Light and dark themes**, from the system setting and from an explicit choice; dark values are designed, not
  inverted. Measured: the background changes under `prefers-color-scheme: dark` unless the design is deliberately
  single-theme.
- **C3 Neutrals chosen on purpose**, tinted toward the palette.
- **C4 Contrast.** Measured: text contrast ≥ 4.5:1, ≥ 3:1 for text ≥ 24 px or ≥ 18.66 px bold, in both themes.

## M — Media

- **M1 Fixed boxes and proportions**; the subject fits whole or is cropped on purpose; a missing image leaves a
  neutral box.
- **M2 Size by role**: list thumbnails 56–72 px, a lead image 150–200 px, full size on click. Measured: content
  thumbnails ≥ 48 px.
- **M3 The image shows the subject**, cropped to it, not its whole source page.
- **M4 Each asset embedded once and resized before embedding.** Measured: page weight ≤ 5 MB important, ≤ 15 MB
  critical; no duplicate data URIs.

## I — Interaction and accessibility

- **I1 Interactive elements look interactive.**
- **I2 Native elements first**: `details`, `dialog`, `button`, `table`.
- **I3 State for assistive technology**: `aria-expanded`, tab roles, labelled sections, names for icon buttons.
  Measured: images have `alt`, buttons and links have an accessible name, inputs have a label.
- **I4 Visible keyboard focus; motion only when the user allows it.**
- **I5 Operations keep related parts together**: sorting moves a row with its detail row.
- **I6 Complete at rest**: nothing waits for scrolling or animation to appear.

## W — Words

- **W1 The user's words, not the system's.**
- **W2 Metric names say their unit and basis.**
- **W3 Scope and assumptions are on the page**: data date, sources, what is included and what was not checked.
- **W4 A short title that is a name**, without an explanation after a dash or colon. Measured: a `<title>` exists.

## V — Data integrity

- **V1 Pages render only data verified by a tool**; sums, conversions and promotions are computed in code.
- **V2 Certain and uncertain data are separated** and labelled.
- **V3 Every figure is one click from its source.**

## X — Technical

- **X1 Self-contained page**: inline styles and scripts; external resources only where the environment allows
  them and they do real work.
- **X2 A framework only when it does substantial work** and the environment can load it.
- **X3 External data is escaped**: text escaped, links limited to http(s), images checked by content.

## Measured thresholds

| Id | Measurement | Important | Critical |
|---|---|---|---|
| R1 | document overflow at any width | > 0 px | > 0 px at 390 px |
| H3 | opening block height / first screen height | > 0.4 | > 0.8 |
| D3 | tallest row / median row; median row height | > 1.6; > 120 px | — |
| D4 | columns in a table | > 7 | — |
| R5 | interactive elements under 32 px at 390 px | ≥ 1 | — |
| T5 | visible text elements under 12 px | ≥ 1 (minor) | — |
| C4 | text elements under the contrast minimum | ≥ 1 | — |
| C2 | background unchanged in dark scheme | minor | — |
| M2 | content images under 48 px | ≥ 1 (minor) | — |
| M4 | page weight | > 5 MB | > 15 MB |
| I3 | images without alt, unnamed buttons or links, unlabelled inputs | ≥ 1 | — |
| W4 | missing `<title>` | — | missing |
