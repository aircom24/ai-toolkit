---
name: gitlab-comment
description: Formats the session findings or analysis as a GitLab comment in GitLab-flavored Markdown, ready to paste into a merge request or issue. Use when the user asks for a GitLab comment, an MR comment, a merge request comment, an issue comment or GitLab-formatted findings.
version: 0.1.0
argument-hint: [what to summarize]
---

Produce a GitLab comment summarizing $ARGUMENTS (default: findings and analysis from this session).

## Process

1. **Requirements:** none. This command uses no tools. Continue.
2. **Missing input:** if the session has no findings and $ARGUMENTS is empty, ask what to summarize and stop. Never write a comment from general knowledge. If the request is ambiguous, ask before writing.
3. **Facts:** use only what the session shows. Mark each inference as an inference. For conflicting findings, report both with their sources. Do not choose one silently.
4. **Code references:** open the source file and read each line number before writing it. Never guess a line. If a line cannot be verified, leave the reference out.
5. **Structure:** identify the session type and use its structure from the list below.

## Format rules

- GitLab-flavored Markdown. Single backticks for inline code.
- Terse, technically exact. Drop filler and hedging. Fragments are fine.
- Do not end prose, headings or bullets with periods. Keep the periods that belong to code, paths, URLs, commands and technical identifiers.
- Hierarchy through emoji and bold, which survives the GitLab renderer.
- No wrapping the whole comment in one code block.
- Prefer bullets and bold over tables. Use tables only for comparisons or matrices with 3 or more columns.
- Output ONLY the comment body, ready to paste. No preamble.

## Section markers

- 🔴 / 🟡 / 🟢: issues and findings with a severity (code review, bug analysis, security)
- 📋: summary, answer or explanation
- ✅ / ❌: conclusions, feasibility yes or no, acceptance criteria
- 💡: recommendations, suggestions, alternatives
- 🔧: action items, next steps, required changes

## Structure by session type

- **Code review or bug analysis:** lead with a severity emoji and a bold title. Then the problem, the impact, and `🔧 **Suggested fix**`.
- **Answer or explanation** (for example a Jira question): lead with 📋 and a bold topic. Then the answer, the evidence or reasoning, and next steps if any.
- **Feasibility check:** lead with ✅ or ❌ and a bold conclusion. Then pros and cons, the constraints, and `💡 **Recommendation**`.
- **General analysis:** lead with 📋 and a bold topic. Then the key points, the details, and `🔧 **Action items**`.

## Code references (only when the session involves code)

- Under a finding or section title: `` `Class.method:line` ``. For a span, use a range: `` `Class.method:start-end` ``. Several locations are separated by ` / `.
- Inline references: append `:line`, for example `` `calculateDelay:128` `` or `` `clm-bo.properties:36` ``.
- Take every line number from the source file. Never guess one.
- Skip code references entirely when the session is pure text or analysis with no code context.
