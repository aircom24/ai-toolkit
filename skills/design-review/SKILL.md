---
name: design-review
description: Audits an existing interface or designs a new one (web pages, data reports, dashboards, mobile apps, tool landing pages) against shared UI design principles, measuring layout in an isolated browser, and returns prioritized findings with fixes or a design plan. Use when the user asks for a design audit, UI or UX review, layout or visual fixes, or a new page, dashboard or app screen design.
version: 0.1.0
dependencies:
  - rules/accuracy.md
  - rules/environment-preflight.md
  - rules/requirements-interview.md
  - rules/uncertainty-handling.md
  - rules/output-quality.md
  - rules/ui-design-core.md
  - knowledge/ui-design/ui-design-principles.md
---

# Design Review

Two modes share one bar: [the UI design core rules](_shared/rules/ui-design-core.md), backed by
[the principles catalogue](_shared/knowledge/ui-design/ui-design-principles.md) with stable ids (H1, D3, R1…).
Measurable rules are checked by scripts; the rest are judged from screenshots and code, and every finding cites its id.

## Purpose and scope

- **Purpose:** an audit report with prioritized, measured findings and fixes, or a design plan and a built screen
  that passes the same measurements.
- **In scope:** web pages, data pages and reports, dashboards, web and native mobile app screens, tool landing pages;
  measuring in an isolated browser; applying accepted fixes to files the user owns.
- **Out of scope:** business logic and back-end code, user testing, SEO and server performance, logging in to
  accounts or passing access controls, rebranding the user did not ask for.

## Requirements

No capability from the preflight catalog. The skill needs these agent tools:

- **Isolated browser** (Playwright MCP server `playwright`, tool `browser_run_code_unsafe`; in Claude Code
  `mcp__playwright__browser_run_code_unsafe`): required to measure web pages. Never a browser with the user's own
  profile. Without it, audit from screenshots only and say that nothing was measured.
- **Python 3** for the tools, standard library only.
- **Sub-agent tool** (`Agent`): optional, for the fresh-eyes pass in step 5.

## Inputs

| Input | Required | Question to ask the user if missing |
|-------|----------|-------------------------------------|
| `target` | yes | "Co mam ocenić lub zaprojektować? (link, plik, zrzuty ekranu albo opis)" |
| `mode` | yes | "Audyt istniejącej rzeczy czy projekt nowej?" |
| `type` | yes | "Jaki to typ: strona z danymi lub raport, dashboard, aplikacja mobilna, strona prezentacji narzędzia, inne?" |
| `job` | yes | "Kto tego używa i jaką jedną rzecz ma szybko zrobić lub zrozumieć?" |
| `platform` | for mobile apps | "To aplikacja webowa (podaj link) czy natywna (iOS, Android)?" |
| `screens` | for screenshots | "Na jakim urządzeniu zrobiono zrzuty i do czego służy każdy ekran?" |
| `constraints` | no | "Czy jest system projektowy lub marka, technologia albo coś nienaruszalnego? (pomiń = brak)" |

A value the request states or clearly implies ("audyt tej strony z raportem" gives mode and type) counts as the
answer; name the values taken from it in the report header. When only optional inputs are missing, do not send a
message for them; use the default.

## Steps

Copy this checklist and tick it off:

```
- [ ] 1 preflight   - [ ] 2 interview   - [ ] 3 measure   - [ ] 4 judge   - [ ] 5 fresh-eyes pass
- [ ] 6 report or plan   - [ ] 7 apply and re-measure (after acceptance)
```

Audit order: 1 → 7. Design order: 1, 2, then the plan and build of step 6, then 3, 4 and 5 on the built page, fix,
and repeat 3–5 until no critical or important finding is left; then present it.

1. **Check requirements.** Follow the [environment preflight](_shared/rules/environment-preflight.md) with agent
   tools instead of the catalog: run `python3 --version`, then load the Playwright tool and run
   `async (page) => 'ok'` with `browser_run_code_unsafe`. Report both in one short list, and whether a sub-agent tool
   exists (optional, no question needed). Without the browser, continue only for screenshot reviews.
2. **Interview the user.** Follow the [requirements interview](_shared/rules/requirements-interview.md): ask every
   missing input from `Inputs` in one numbered message and wait, including `platform` for mobile apps and `screens`
   when the target is screenshots, so no second round of questions is needed. In design mode also ask the domain
   facts the screen shows (currency, units, data source) unless the request gives them. Ask optional inputs only
   in a message that is sent anyway. A target that is mentioned but not attached is missing. Resolve ambiguity with
   [uncertainty handling](_shared/rules/uncertainty-handling.md).
3. **Measure** (web targets; in design mode, the built page). Run exactly:

   ```bash
   python3 <skill-dir>/tools/measure_page.py <url-or-file> --out-dir <browser-output-dir>/design-review/<run-id>
   ```

   `<browser-output-dir>` is a folder the Playwright server may read (its output directory or its working folder);
   `<run-id>` is the date, time and a short name, e.g. `20261111-1530-report`. Run the printed `measure.js` with
   `browser_run_code_unsafe` and `filename` set to its absolute path. When the tool answers "File access denied …
   Allowed roots: …", rerun `measure_page.py` with `--out-dir` under one of the listed roots. The snippet returns a
   one-line summary; save the full result with `browser_evaluate`, function `() => window.__designMetrics` and
   `filename` set to `<out-dir>/metrics.json` (never copy the JSON by hand). The run leaves a first-screen
   screenshot per width and scheme and a full-page screenshot per width; look at all of them.
   Native apps have no measurement: review the screenshots instead.
4. **Judge what scripts cannot measure.** Read the checklist for the type and check every item:
   [data page or report](references/data-page.md), [dashboard](references/dashboard.md),
   [mobile app](references/mobile-app.md), [tool landing page](references/tool-landing.md). For "other", use the
   core rules alone. A checklist item that applies to this page but is missing (no method section, no source links)
   is a finding. Write each judged finding to `judged.json` in the run folder as
   `{"severity", "principle", "where", "evidence", "fix"}`; evidence names the screenshot and the element, and any
   size not taken from `metrics.json` is marked as an estimate. Severity: **critical** blocks the job or breaks the
   page on a phone; **important** slows the job or hides information; **minor** is polish. Then build the one
   findings table, measured and judged together in severity order:

   ```bash
   python3 <skill-dir>/tools/check_metrics.py <out-dir>/metrics.json --judged <out-dir>/judged.json --lang <pl|en>
   ```

   For a screenshot-only review, list the judged findings in the same columns yourself.
5. **Fresh-eyes pass.** Give a sub-agent the absolute paths of the full-page screenshots and the dark first-screen
   screenshots, the `job` and the path of the core rules, and ask it to read the images and name the three biggest problems with a principle id. A problem
   it names that is not yet in the table, or that the table rates lower, goes into `judged.json`; then rebuild the
   table. Wait for its answer before going on. Without a sub-agent, say the pass was skipped.
6. **Write the result.**
   - **Audit:** follow `Output decision`. Do not change any file yet.
   - **Design:** write the plan first (job, hierarchy summary → detail → evidence, grid and column widths, colour
     tokens for light and dark, type roles, state chips, phone layout), build the screen from it with example data
     marked as examples, then measure it as in step 3 and fix every critical and important finding before
     presenting it.
7. **Apply and re-measure.** Only after the user accepts fixes (all or chosen numbers): move the run folder's
   `metrics.json`, `judged.json` and screenshots into `round-<n>/` so the history stays, change the files, run step 3
   again, keep in `judged.json` only the judged findings that are still open, and report each finding as fixed or still open with the new measurement. Repeat until the accepted
   findings pass.

Follow [accuracy](_shared/rules/accuracy.md): every measurement comes from `metrics.json` or a screenshot; never
state a number that was not measured.

## Output decision

- **Template:** the report below; the findings table comes from `check_metrics.py` with `--judged`, as is.

  ```markdown
  # Design audit: <target>
  Job: <job> · Type: <type> · From the request: <inputs taken from it>
  Measured: <widths, schemes, date> · Not measured: <checks no script or screenshot could cover (focus, motion,
  data truth…) and why>
  ## Summary
  <three sentences: the biggest problem, the most valuable fix, overall state>
  <findings, measurements and screenshots from check_metrics.py, unchanged>
  ## Next step
  <ask which findings to apply>
  ```

- **Output format:** Markdown in the chat for up to about 12 findings; otherwise write `design-audit.md` next to
  `metrics.json` and give the header, summary, path and the Next step question in the chat. Design mode: the plan in the chat, the built files where
  the user wants them, and the report template with the plan in place of the summary.
- **Generator:** `tools/check_metrics.py` merges measured and judged findings into one ordered table; the header,
  summary and next step are written directly. Follow [output quality](_shared/rules/output-quality.md).

## Error handling and missing data

- **Missing required input:** ask in the interview step; never audit a guessed target or job.
- **Browser missing or page blocked (login, CAPTCHA, HTTP error):** audit from screenshots the user provides; say
  which checks were skipped. Never bypass the barrier.
- **`check_metrics.py` exits 2:** it names the problem: `metrics.json` was not the tool's result text, or a judged
  finding misses a field or has another severity; fix that file and run it again.
- **A rule conflicts with a design system or explicit instruction:** follow the instruction and record the override.
- **Unsupported request** (back-end code, copy editing unrelated to the interface): say it is outside this skill.

## Expected output

- Audit: the report with findings in severity order, each with principle id, evidence and a concrete fix, the
  measurement table, the list of unmeasured checks, and a question about which fixes to apply.
- Design: the plan, the built screen, and a measurement table with no critical or important finding left.
- After applied fixes: each finding marked fixed or open with its new measurement.

## Quality checklist

- [ ] Preflight and interview ran first; inputs taken from the request are named.
- [ ] Web targets were measured at 390, 768 and 1366 px in light and dark, and every screenshot was looked at.
- [ ] Every finding has severity, principle id, evidence and a concrete fix; findings are in severity order.
- [ ] Unmeasured checks are listed, and estimates are labelled.
- [ ] No file was changed before the user accepted the fixes.
- [ ] Design mode: the built screen passes the measured thresholds with no critical or important finding.
