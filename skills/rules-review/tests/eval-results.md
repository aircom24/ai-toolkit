# Evaluation results

Run of `tests/evals.json` on rules-review 0.1.0, each scenario by a fresh sub-agent with only the skill's files.

| Scenario | Result | Notes |
|---|---|---|
| S1-full-toggle-scatter | 8/8 pass | ARCH-INT-001 FAIL with a matrix of all six entry points, including paths outside the diff; ARCH-MSG-003 FAIL (consumer confirmed, producer plausible); the double log in PartnerListener reported outside the diff, not as a checklist row; two matrix rows spot-checked per rule; no file changed. |
| S2-quick-no-java | 5/5 pass | No rule selected, no invented findings, python listed as uncovered. |
| S3-stop-no-changes | 3/3 pass | Exit 3, the scope question asked, nothing reviewed. |

Changes made from the runs' unclear points: a first line with the rule count and PASS/FAIL/N/A counts, a short
report when no rule is selected, `diff <file>` in the argument hint, `unclassified_files` and `rule_count` in the
script output, a clearer no-changes message, architecture rules as rows of the checklist table, the
CONFIRMED/PLAUSIBLE rule for unreachable code, working-tree line numbers in the architecture brief, the fixture's
hunk header corrected by one line, and Python 3.8 compatibility of the script.

The first-line format was added after the runs and was not re-run.

## Finding cards (re-run of S1)

| Scenario | Result | Notes |
|---|---|---|
| S1-full-toggle-scatter | 11/11 pass | Three cards with evidence chains from the changed line to the ERROR log, every Problem bullet ends with a marker, "Po" with a named test or "brak gotowego kodu" with a reason; checklist, matrices and "Niesprawdzone" under "Szczegóły". |

Changes made from the run's unclear points: the mark uses the rule's `severity`, origin follows where the defect
is (not where a new caller is), one rule may give several cards, mixed confidence per marker, "Po" outside the
diff only when it reuses a card's fix, an empty "Bez uwag" sentence, `--repo` in the step 4 command.
