# Rule format and adding a rule

Read this when the user asks to add, change or name a rule. A review itself never needs it.

## Contents

- Where a rule lives
- Header fields
- Body sections
- When a rule may be added
- Checks after a change

## Where a rule lives

One rule per file, `<ID>.rule`, under `catalog/`. The file is Markdown with a header; the `.rule` suffix marks it
as catalog data that `tools/select_rules.py` reads, not a document of the skill.

| Folder | What goes there | Id prefix |
|---|---|---|
| `catalog/universal/architecture/<area>/` | Components, layers, paths between services; independent of the language | `ARCH-<AREA>-` |
| `catalog/universal/design/<area>/` | Classes and methods: responsibilities, coupling, error handling | `DES-<AREA>-` |
| `catalog/universal/concerns/<area>/` | Cross-cutting concerns at any level: logging, security, performance, persistence | `LOG-`, `SEC-`, `PERF-`, `DATA-` |
| `catalog/languages/<language>/` | Idioms of one language (`java`, `python`, `typescript`, `sql`) | `JAVA-`, `PY-`, `TS-`, `SQL-` |
| `catalog/frameworks/<framework>/` | One framework or library (`spring`, `jpa`, `kafka`, `jms`, `flyway`, `angular`) | `SPRING-`, `JPA-`, `KAFKA-`, `JMS-`, `FLYWAY-`, `NG-` |

A concept that holds in every language (N+1 queries, one decision point per switch) goes to `universal`; its
language-specific detection goes into its `content` patterns and examples, not into a copy under `languages/`.

## Header fields

| Field | Required | Values and meaning |
|---|---|---|
| `id` | yes | Equal to the file name without `.rule`; never reused |
| `name` | yes | The rule as a short statement |
| `aliases` | no | Known names (Shotgun Surgery, Log and Throw) so the same rule is not added twice |
| `level` | yes | `idiom`, `design` or `architecture`; `architecture` runs only in full mode, in the architecture pass |
| `area` | yes | `integration`, `messaging`, `layering`, `error-handling`, `logging`, `persistence`, `security`, … |
| `scope` | yes | How far the check reads: `diff`, `module` (neighbouring classes) or `system` (all paths) |
| `enforcement` | yes | `llm`, `llm+context` (needs code outside the diff), `script` (a deterministic check), `linter` (left to Sonar, ESLint, …) |
| `severity` | yes | `blocker`, `major` or `minor` |
| `applies_to` | yes | `universal` or the languages and frameworks it holds for |
| `detect` | no | Languages its `content` patterns are written for; a diff language missing from every selected rule is reported as not covered |
| `paths` | no | Globs of changed files that trigger the rule |
| `content` | no | Regular expressions matched against the diff hunks; no `paths` and no `content` means the rule fires on every change of its technologies |
| `related` | no | Ids of rules that describe the same problem from another level |
| `sources` | no | Where the rule comes from, as plain text |

Lists are written one item per line as `  - item`; values are not quoted.

## Body sections

`## Rule` (what must hold), `## How to check` (numbered steps ending in what makes PASS and FAIL), `## Bad`,
`## Good` (short code), `## Why` (the cost, and the case it came from).

## When a rule may be added

Only after a case where a review without the rule missed the problem. Add that case as a scenario in
`tests/evals.json` with a fixture under `tests/fixtures/`, run it without the rule (it must miss), add the rule,
run it again (it must find it). A rule that a linter or the compiler enforces is not added; at most it is listed
with `enforcement: linter` so the review knows not to spend time on it.

## Checks after a change

Run `python3 tools/select_rules.py --diff-file <fixture diff>` (it fails on an invalid catalog) and the skill's
tests, `python3 -m unittest discover -s tests`.
