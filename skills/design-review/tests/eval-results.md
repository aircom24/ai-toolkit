# Evaluation results

Scenarios: `evals.json`. Each run was done by a fresh sub-agent that had only the skill files, on 2026-11-11.

| Scenario | Round | Result | Misses that changed the skill |
|---|---|---|---|
| S1 audit of `fixtures/report-before.html` | 1 | pass | same problem listed per width (29 findings); measured and judged findings in two tables; English text in a Polish report; first-screen screenshots only; unclear saving of `metrics.json`; preflight rule did not cover agent tools |
| S1 | 2 | pass | 8 KB metrics copied by hand; report written before the fresh-eyes pass; Polish plurals; small-page duplicate noise |
| S2 design of a household expense dashboard | 1 | pass (no critical or important finding left after two fix rounds) | design-mode order unclear; fixed judged findings stayed in the table; `measure_page.py` printed an outdated next step; rows in a closed `<details>` were measured; fresh eyes saw no dark screenshots |
| S3 native app from screenshots, none attached | 1 | pass (asked and stopped, invented nothing) | device and screen purpose were asked only in the type checklist (second interview round); no web-or-native question |
| S4 must not trigger | 1 | pass (5 of 5 requests classified correctly) | none |
