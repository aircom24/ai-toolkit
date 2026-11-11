---
name: ui-design-core
description: Core UI design rules that every audited or designed screen must meet (hierarchy, bounded rows, visible state, no sideways scroll, tokens and themes, contrast, accessible controls, verified data); applies whenever a skill audits or builds a page, dashboard or app screen.
version: 0.1.0
---

# UI design core

## Purpose

Give every screen a skill audits or designs the same minimum quality bar. The full catalogue with the reasoning and
the measured thresholds is `knowledge/ui-design/ui-design-principles.md`; the ids below refer to it.

## Rules

1. **One job, answer first (H1–H3).** Name the screen's one job; put the answer in the first screen; summary before
   detail before evidence. The opening block is sized by content.
2. **Decision value, one per element (H4, H5).** Each card or row shows one primary value, in the unit the user
   decides with.
3. **Bounded items (D1–D4).** Long or unbounded text never sits in a table column or on a card face; titles clamp to
   two lines; tables have at most seven columns.
4. **State without reading (S1–S4).** State is a chip, stripe, icon or tint generated from data; semantic colours are
   separate from the accent; conditions sit next to their value.
5. **Fixed skeleton (L1, L2).** Fixed column widths with one flexible column; spacing through layout gaps.
6. **No sideways scroll (R1–R4).** The page body never scrolls horizontally at any width; narrow screens restructure;
   side gutter at least 16 px plus safe-area insets.
7. **Touch and type minimums (R5, T5).** Interactive targets at least 32 px; no visible text under 12 px.
8. **Tokens and both themes (C1, C2, C4).** Every colour is a token; light and dark are designed; text contrast at
   least 4.5:1 (3:1 for large text) in both.
9. **Media by role (M1–M4).** Fixed image boxes, the subject shown whole or cropped on purpose, each asset embedded
   once and resized.
10. **Accessible and native (I1–I4).** Native controls, names for every control and image, visible focus, motion only
    when allowed.
11. **Verified data (V1–V3).** Figures come from tool-verified data, uncertain data is labelled, sources are one click
    away.

## Why

A screen fails its user when the answer is below the fold, rows grow without limit, state hides in prose, the page
scrolls sideways on a phone or text is unreadable. These rules catch the failures seen most often in practice, and
most of them can be measured, so an audit reports numbers instead of taste.

## How to apply

- When auditing, check every rule; report a broken rule with its id, the measurement and a fix.
- When designing, write the plan against these rules before building, then measure the result the same way.
- A user's explicit instruction or an existing design system overrides a rule; record the override in the report.
