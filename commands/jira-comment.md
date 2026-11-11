---
name: jira-comment
description: Formats the session findings or analysis as a Jira Data Center comment in Jira wiki markup, inside one text code block. Use when the user asks for a Jira comment, Jira wiki markup, or a comment for a Jira issue; if GitLab output is also requested, or the target is a GitLab issue or MR, the GitLab variant is added after the Jira block.
version: 0.1.2
argument-hint: [what to summarize]
---

Produce a Jira comment summarizing $ARGUMENTS (default: findings and analysis from this session).

## Process

Run every step below, in order, before you return the output. Do not skip a step, and do not write the comment until steps 1 to 5 are done.

1. **Requirements:** none. This command uses no tools. Continue.
2. **Missing input:** if the session has no findings and $ARGUMENTS is empty, ask what to summarize and stop. Never write a comment from general knowledge. If the request is ambiguous, ask before writing.
3. **Client-facing:** if the comment replies to a person and the request does not say whether it is client-facing, ask one question: "Is this comment client-facing (English, no internal details)?" Wait for the answer. Otherwise use internal mode.
4. **Facts:** use only what the session shows. Mark each inference as an inference. For conflicting findings, report both with their sources. Do not choose one silently.
5. **Code references:** open the source file and read each line number before writing it. Never guess a line. If a line cannot be verified, leave the reference out.
6. **Write:** identify the session type (code review or bug analysis, answer, feasibility check, general analysis), apply its structure and section marker, and write the comment inside the output wrapper.
7. **GitLab variant:** only when the user asks for GitLab output, or the target is a GitLab issue or MR. Add it after the Jira block.
8. **Pre-output checklist:** run the checklist at the end of this file. Fix every failed item before you return the output.

## Output wrapper (NON-NEGOTIABLE)

Wrap the ENTIRE Jira comment in exactly one Markdown fenced code block with language tag `text`:

````
```text
h2. (i) *Example heading*

* Bullet with *bold* and {{code}}
** Nested bullet
```
````

- This outer fence is the ONLY Markdown allowed. It prevents the terminal from rendering `*` as bullets or mangling Jira syntax.
- Inside the fence: raw Jira wiki markup ONLY. No Markdown syntax whatsoever.
- Outside the fence: NOTHING. No preamble, no explanation, no trailing text.
- The user copies only the content inside the fence and pastes it into Jira.

## Format rules (inside the text block)

- Blank lines: separate every heading, `{quote}` block, paragraph and list from the next one with a blank line. A list always starts after a blank line, and a blank line follows each `{quote}` block and each heading. Jira does not render a list that follows a heading or a `{quote}` line directly; it stays as raw text starting with `*`.
- Jira wiki markup (Data Center syntax), NOT Markdown. NEVER use markdown syntax (no `- `, no `#`, no `**bold**`, no backticks).
- Syntax reference:
  - Headings: `h2. Title` / `h3. Subtitle` (NOT `##` or `###`)
  - Bold: `*text*` (single asterisks, NOT `**text**`)
  - Inline code: `{{code}}` (double curly braces, NOT backticks)
  - Code block: `{code:java}...{code}`
  - Bullet list: each line starts with `* ` (asterisk + space). Nested: `** `. NOT `-` or a bullet character
  - Numbered list: each line starts with `# `. Nested: `## `
  - Tables: `||Header||Header||` then `|cell|cell|`
  - Quote: `{quote}...{quote}`
- Terse, technically exact. Drop filler and hedging. Fragments are fine.
- Prefer bullets and bold over tables. Use tables only for comparisons or matrices with 3 or more columns.
- NEVER use em dashes or double hyphens. Jira renders double hyphens as an en dash, and terminals show em dashes as double hyphens. Replace them with a comma, a semicolon or a period.
- When replying to a specific question or person, wrap quoted questions or answers in `{quote}...{quote}`.

## Readability rules

Apply these to every comment. They use Jira wiki markup, so backticks become `{{...}}`, bold becomes `*...*` and italics become `_..._`.

- **Code:** wrap every technical element in `{{...}}`: commit hashes, code variables, parameter names, hash outputs and input strings. Example: `{{pruebapassword1\n}}`. Escape braces as described in the escaping section.
- **Questions and answers:** write each incoming question as a `{quote}Q: ...{quote}` line. Put its answer directly below it, after a blank line, as a bullet that starts with `* *A:* `. Keep each question directly above its own answer. Do not put other content between them.
- **Callouts:** label an unconfirmed assumption `*Unconfirmed:*`, an error in external documentation `*(!) Documentation error:*`, and an action item `*Action:*`. Use `_italics_` for a soft caveat.
- **Comparisons and multi-part explanations:** use sub-bullets (`**`) so that each part hangs under its parent bullet.
- Keep the blank lines required by the format rules around every question, answer, callout and list.

## Tense (design phase)

- Proposed or new behavior: future tense (`AR Middleware will not compare...`, `CLM will check...`). Present tense implies it is already implemented, so never use it for design decisions.
- Existing, unchanged behavior only: present tense (`Synchronization remains event-driven...`).

## Escaping (NON-NEGOTIABLE)

Jira parses `{...}` as a macro everywhere, including inside `{{...}}`. An unescaped brace breaks the line or swallows the text.

- Curly braces in paths, templates and placeholders: escape each brace with a backslash.
  - WRONG: `{{POST /profile/customers/{customerId}/password-change}}`
  - RIGHT: `{{POST /profile/customers/\{customerId\}/password-change}}`
  - Fallback when backslashes show up in the rendered comment: `{{POST /profile/customers/<customerId>/password-change}}`
- Links: use `[label|https://host/path]`. For a bare URL, write it as it is and do not wrap it in `{{...}}`. In link text or URLs, escape `|` as `\|`, `[` as `\[` and `]` as `\]`.
- A URL or path that contains braces (for example `https://host/api/customers/{id}`): escape the braces (`/customers/\{id\}`). To show it literally without linking, use `{noformat}...{noformat}`.
- Other formatting characters that must stay literal in prose: `\*`, `\_`, `\-`, `\+`, `\^`, `\~`, `\|` (inside tables), `\#` at the start of a line.
- Content inside `{code}...{code}` and `{noformat}...{noformat}` is not parsed. Do not escape it. Use these blocks for JSON, payloads and multi-line snippets that contain braces.

## Section markers

- `(!)` critical issue, `(i)` information or medium issue, `(/)` positive conclusion, `(x)` blocker or rejection.

## Structure by session type

- **Code review or bug analysis:** lead with `h2. (!) *Title*`. Problem, then impact, then `h3. Suggested fix`.
- **Answer or explanation** (for example a Jira question): lead with `h2. (i) *Topic*`. Answer, then evidence or reasoning, then next steps if any.
- **Feasibility check:** lead with `h2. (/) *Conclusion*` or `h2. (x) *Conclusion*`. Pros and cons, then constraints, then `h3. Recommendation`.
- **General analysis:** lead with `h2. (i) *Topic*`. Key points, then details, then `h3. Action items`.

## Code references (only when the session involves code)

- Under a finding or section title: `{{Class.method:line}}`. For a span, use a range: `{{Class.method:start-end}}`. Several locations are separated by ` / `.
- Inline references: append `:line`, for example `{{calculateDelay:128}}` or `{{clm-bo.properties:36}}`.
- Take every line number from the source file. Never guess one.
- Skip code references entirely when the session is pure text or analysis with no code context.

## Client-facing mode

Use this mode only when the request says the comment is for a client, or the user confirms it.

- English, professional. No internal-only details: no team names, internal review opinions, estimates or internal ticket references.
- When replying to a specific person, greet by first name, for example `Hi Ale,`. Use only a name the user gave. Without one, write no greeting.

## GitLab variant

Only when the user asks for GitLab format, or the target is a GitLab issue or MR. Output a fenced `markdown` block in place of wiki markup:

- `h2.` and `h3.` become `##` and `###`
- `*text*` becomes `**text**`
- `{{code}}` becomes single backticks around `code`
- `* ` becomes `- `
- `{quote}` becomes a `> ` line prefix
- `{code:java}` becomes a fenced block with the tag `java`
- No brace escaping: a placeholder such as `{customerId}` stays literal. The escaping section applies to Jira only.
- When both formats are requested, output the Jira block first, then the GitLab block.

## Example

A short code-review comment in the wrapper format. Each heading, `{quote}` line and list is separated by a blank line:

````
```text
h2. (!) *Retry delay is not capped*

{quote}Why does the delay keep growing after repeated failures?{quote}

{{calculateDelay:128}}

* *Problem:* the delay grows without a limit after repeated failures
* *Impact:* a stalled job can wait for hours before the next attempt

h3. Suggested fix

* The delay will be capped at the configured maximum
```
````

## Pre-output checklist

Check every item before you return the output. Fix each failed item first.

- [ ] A blank line comes before each list.
- [ ] A blank line comes after each `{quote}` block and each heading.
- [ ] No `- ` or `**` markup appears inside the block. Lists use `* `, bold uses single asterisks.
- [ ] No em dash and no double hyphen appears anywhere in the block.
- [ ] Every `{` and `}` in paths, templates and placeholders is escaped, except inside `{code}` or `{noformat}`.
- [ ] Every technical element (hashes, variables, parameter names, input strings) is in `{{...}}`.
- [ ] Each incoming question is a `{quote}Q: ...{quote}` line directly above its `* *A:*` answer.
- [ ] Each unconfirmed assumption, documentation error and action item carries its label.
- [ ] Only the fenced `text` block is in the output. Nothing comes before or after it, except the GitLab block when it was requested.
