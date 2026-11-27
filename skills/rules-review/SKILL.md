---
name: rules-review
description: Reviews code changes against a personal rule catalog split by level (idiom, design, architecture), area and technology, with a PASS/FAIL/N/A checklist and evidence per rule. Runs only when invoked as /rules-review.
version: 0.1.0
disable-model-invocation: true
argument-hint: "[quick|full] [MR <n>|base <ref>|path <p>|diff <file>] [--area a,b] [--level l]"
dependencies:
  - rules/accuracy.md
  - rules/environment-preflight.md
  - rules/requirements-interview.md
  - rules/uncertainty-handling.md
  - rules/output-quality.md
---

# Rules Review

## Purpose and scope

- **Purpose:** review a code change against the rules of this skill's own catalog, so that two reviews of the
  same change check the same named rules, each with a state and evidence.
- **In scope:** choosing the rules with `tools/select_rules.py`, a checklist pass over idiom and design rules,
  an architecture pass over the paths the change belongs to (full mode), verification of every FAIL, a Polish
  report in the chat; adding or naming a rule when asked ([rule format](references/rule-format.md)).
- **Out of scope:** changing code, committing, posting comments in GitLab or Jira (`gitlab-comment`,
  `jira-comment` do that), project rule files of the reviewed repository (`CLAUDE.md`, `.claude/`), a review
  from general knowledge without the catalog.

## Requirements

None from the preflight catalog. Outside it, step 1 checks `git` and `python3` (3.8 or newer) with `--version`,
because the selection script runs git and the Python standard library. Full mode uses a sub-agent tool when
there is one, and runs the architecture pass inline otherwise. An MR target needs the Comarch MCP
(GitLab); if it does not respond, say so and ask for a local branch instead.

| Capability | Why it is needed |
|------------|------------------|
| None | No capability of the preflight catalog is used. |

## Inputs

Every input has a default, so the interview asks only when the target cannot be resolved (exit code 3 of the
script) or an MR cannot be read.

| Input | Required | Default, or the question to ask when it cannot be resolved |
|-------|----------|-------------------------------------|
| `mode` | no | `quick`: idiom and design rules. `full` adds the architecture pass. |
| `target` | no | Uncommitted changes; when there are none, the branch since its merge base with the default branch. Also `MR <n>`, `base <ref>`, `path <p>`, `diff <file>`. Question when nothing is found: "Nie znalazłem zmian (<powód ze skryptu>). Co mam sprawdzić: numer MR, zmiany od innej gałęzi (podaj ją), konkretną ścieżkę czy plik diff?" |
| `--area`, `--level` | no | All areas and levels of the mode. |

## Steps

1. **Check requirements.** Follow the [environment preflight](_shared/rules/environment-preflight.md): `git`
   and `python3` (3.8+) answer `--version`. If one is missing or too old, report it and stop. When both pass,
   the report does not repeat it; its first line already shows that the run worked.
2. **Interview the user.** Follow the [requirements interview](_shared/rules/requirements-interview.md). Read
   the arguments; ask nothing yet, because every input has a default. The question from Inputs is asked only in
   step 4.
3. **Prepare the diff.** For `MR <n>`: read the changes with `comarch-mcp:gitlab_get_merge_request_changes`,
   write them as one unified diff to the scratchpad and use `--diff-file`; also check that the local repository
   is on the MR's source branch, else the architecture pass reads the wrong code (say so in the report).
   For `base <ref>` use `--base <ref>`, for `path <p>` use `--paths <p>`, for `diff <file>` use `--diff-file`.
4. **Select the rules.** Run from the reviewed repository's root, or pass it as `--repo`. A `--diff-file` with
   no repository at hand runs from any directory; then only the diff is reviewed, and the report says so.
   `python3 <skill-dir>/tools/select_rules.py --mode <mode> [--repo R] [--diff-file F | --base B | --paths P] [--area A] [--level L]`
   - Exit 3: no changes. Ask the question from Inputs, then stop and wait. Do not review the whole repository.
   - Exit 2: print the error. A catalog error is a bug of this skill; report it and stop.
   - Exit 0: the JSON lists `batches` (checklist rules), `architecture`, `linter`, `script`,
     `uncovered_languages`, `unclassified_files` and `rule_count`. Read only the `.rule` files at the listed
     `path`s.
   If `rule_count` is 0, skip steps 5 to 8 and write the short report (Output decision). Do not substitute a
   review from general knowledge.
5. **Read the change.** Read the diff and, for rules with `scope: module`, the classes around the changed code.
   The diff anchors the review: start from it and leave it only where a rule's steps say so.
6. **Checklist pass.** For each batch, go through its rules one by one, following each rule's "How to check".
   Give each rule a state, and evidence for every state:
   - `FAIL`: `file:line` and what is wrong;
   - `PASS`: where it was checked (`file:line` of the guard, the handler, the single log);
   - `N/A`: why the rule does not apply although its trigger matched.
   A row without evidence is not finished. Follow [accuracy](_shared/rules/accuracy.md): quote the code you
   judged, never a guess about code you did not open.
7. **Architecture pass (full mode only).** For each rule in `architecture`, follow the
   [architecture pass](references/architecture-pass.md): one sub-agent per rule with the full rule text, and a
   check of two matrix rows before its findings are used.
8. **Verify every FAIL.** Try to disprove it: is the code reachable, is there a guard elsewhere (caller,
   interceptor, configuration), does a comment or a parameter description say it is intended? Keep it as
   `CONFIRMED` (the code shows it) or `PLAUSIBLE` (likely, with the check that would confirm it); drop it when
   disproved and set the row to `PASS` or `N/A` with the reason. Code you cannot reach (callers in another
   repository, platform configuration) does not lower a finding the code itself shows to `PLAUSIBLE`; name it
   under "Niesprawdzone". When parts of one finding differ, the row is `FAIL` and the finding marks each part.
   Follow
   [uncertainty handling](_shared/rules/uncertainty-handling.md): never present a `PLAUSIBLE` finding as confirmed.
   While verifying, build each kept FAIL's evidence chain as the [finding format](references/finding-format.md)
   describes: open every file from the changed line to the line that produces the effect (the log call, the
   throw, the send), copy the lines verbatim and mark each claim line with `// ①`, `// ②`. A finding whose
   effect line you did not open stays `PLAUSIBLE`. Then work out the fix: "Po" when it is concrete and fits the
   change, else the reason there is none.
9. **Write the report.** In Polish, in the chat, in the order of the Output decision. Follow
   [output quality](_shared/rules/output-quality.md).

## Output decision

- **Template:** none; the order below is the structure.
- **Output format:** Markdown in the chat, in Polish; rule ids, names and code stay as they are.
  0. **First line, always, in bold:** the run in numbers, counted from the checklist table after verification,
     then mode and target, for example
     `Sprawdzono 7 reguł: 5 PASS, 1 FAIL, 1 N/A · tryb full · zmiany od develop (12 plików)`.
     `rule_count` from the script must equal the number of rows; say so when a pass did not finish.
  1. **Podsumowanie:** 2-3 sentences: what was reviewed, how many confirmed problems, the most severe one.
  2. **Znaleziska:** one card per finding in the [finding format](references/finding-format.md), ordered
     🔴, 🟡, ⚪: the effect as the heading, the rule with CONFIRMED or PLAUSIBLE and its origin, "Problem" as
     bullets that each end with a marker, "Skutek", the evidence chain before, then "Po" with "Dlaczego to
     naprawia" and "Test", or the reason there is no ready code.
  3. **Bez uwag:** one line with the ids of the PASS and N/A rules and, for each, the `file:line` it was
     checked at.
  4. **Szczegóły:** at the end, short and in this order:
     - **Lista kontrolna:** one table, `Id | Reguła | Stan | Dowód`, every selected rule including PASS and N/A,
       and the architecture rules with the state their pass returned. One row per rule.
     - **Architektura (full):** each rule's matrix from the architecture pass.
     - **Poza zakresem diffu:** observations from code the change did not touch, one line each, not judged.
     - **Niesprawdzone:** uncovered languages, unclassified files, `linter` and `script` rules (with "no
       checker yet" for `script`), an unreachable MR, a skipped sub-agent, a diff reviewed without its
       repository, a Problem sentence the quoted code could not show.
  - **Short report** when `rule_count` is 0: the first line (`Sprawdzono 0 reguł · tryb … · …`), one sentence
    that no rule of the catalog applies to this change, and "Niesprawdzone". No other sections.
- **Generator:** direct writing.

## Error handling and missing data

- **No changes found (exit 3):** ask the scope question and stop; never pick a scope yourself.
- **Not a repository and no diff file (exit 2):** say so and ask for a diff file or a repository path.
- **MCP or GitLab does not respond:** say so directly ("comarch-mcp: timeout") and ask for a local branch.
- **Invalid catalog (exit 2):** report the script's error lines; do not edit rules to get past them during a
  review.
- **Request to fix the code or post the review:** out of scope; offer the review first, then the normal coding
  flow or the comment skills.

## Expected output

- One Polish chat message in the order of the Output decision. No files are written, except the MR diff in the
  scratchpad.

## Quality checklist

- [ ] The first line gives the number of rules and their PASS, FAIL and N/A counts, and they match the table.
- [ ] The rules come from `tools/select_rules.py`; no rule was added from memory.
- [ ] Every checklist row has a state and evidence.
- [ ] Every FAIL was verified and is marked CONFIRMED or PLAUSIBLE.
- [ ] Every finding's chain reaches the line that produces the effect, each fragment is headed by `file:line`
      and copied from the file, not retyped.
- [ ] Every "Problem" sentence ends with a marker that appears in the quoted code, and every marker is used.
- [ ] Every card has "Po" with "Dlaczego to naprawia" and "Test", or the reason there is no ready code.
- [ ] Architecture rules ran only in full mode, each with its matrix.
- [ ] Observations outside the diff are separate from the checklist.
- [ ] Uncovered languages and skipped checks are listed under "Niesprawdzone".
- [ ] No file of the reviewed repository was changed.
