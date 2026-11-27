---
name: bug-analysis
description: Analizuje zgłoszenie Jira lub GitLab z linku i podaje przyczynę błędu po polsku, prostym językiem, z kontekstem biznesowym i historią podobnych zgłoszeń. Użyj, gdy użytkownik wkleja link do zgłoszenia (bug) i prosi o analizę, przyczynę lub root cause.
version: 0.1.0
dependencies:
  - rules/accuracy.md
  - rules/environment-preflight.md
  - rules/requirements-interview.md
  - rules/uncertainty-handling.md
  - rules/output-quality.md
---

# Bug Analysis

## Purpose and scope

- **Purpose:** read a Jira or GitLab bug ticket, find its root cause and answer in a short, plain-language Polish
  report that a non-technical reader (analyst, PM, tester) can follow, with the business context and related tickets.
- **In scope:** reading the ticket and its comments, searching the same project for related tickets and history,
  reading the code or logs needed to find the cause, proposing a fix and how to verify it.
- **Out of scope:** implementing the fix, committing, commenting in Jira or GitLab (use `jira-comment` or
  `gitlab-comment` for that), changing the ticket status.

## Requirements

None from the preflight catalog. The ticket is read through the Comarch MCP (Jira and GitLab tools). If it is
not connected or times out, say so (see Error handling); do not guess the ticket content.

| Capability | Why it is needed |
|------------|------------------|
| None | Tickets come from the MCP or from text the user pastes. |

## Inputs

Each required input is asked for in the interview step. Do not work from a guessed value.

| Input | Required | Question to ask the user if missing |
|-------|----------|-------------------------------------|
| Ticket link or key | yes | Podaj link lub numer zgłoszenia (Jira lub GitLab), które mam przeanalizować. |

## Steps

1. **Check requirements.** Follow the [environment preflight](_shared/rules/environment-preflight.md).
   Check every capability in Requirements. If one is missing, report it with its hint and stop. Do not continue
   with a different method unless the skill declares one.
2. **Interview the user.** Follow the [requirements interview](_shared/rules/requirements-interview.md).
   Ask all missing required inputs in one numbered message, then stop and wait. Do not run the next steps
   until every required input is given.
3. **Validate the inputs.** Take the project key from the link (for example `CLMARINT` from
   `.../browse/CLMARINT-1710`, or the GitLab project path). If the ticket cannot be read, follow Error handling:
   say so and ask the user to paste its text.
4. **Do the work.** Follow [accuracy](_shared/rules/accuracy.md).
   1. Read the ticket: description, comments, attachments, version, environment, links. Note what the ticket
      does not say (steps to reproduce, environment, version, expected result) and state it in the report.
   2. Search the same project with the Comarch MCP tools (Jira: by project key; GitLab: issues and merge
      requests of the same project) for related tickets: same component, same error text, same module, recent
      tickets and earlier fixes. Keep only what changes the understanding of this bug, and name each by key.
   3. Find the cause in the code, logs or data the ticket points to.
   4. Ask only when a required input is missing or the ticket is unreadable, following
      [uncertainty handling](_shared/rules/uncertainty-handling.md). An uncertain cause is not a reason to ask:
      report the most probable cause with its confidence level (see Error handling).
5. **Write the report** in Polish, in this order:
   1. **Podsumowanie:** 2-3 sentences: what does not work and why, for a non-technical reader.
   2. **Wpływ biznesowy:** who and which process it affects, when it shows up, how many cases if known.
      Say what is not known.
   3. **Przyczyna źródłowa:** one or two sentences "why this happens" with the confidence level (pewna,
      prawdopodobna, hipoteza), then the technical detail (`file:line`, query, configuration). Explain each
      technical name in one sentence of what it does.
   4. **Dowód:** where it is known from (log, code, data). Keep facts apart from hypotheses.
   5. **Powiązane zgłoszenia:** keys with one line each on why they matter. Omit this part if none are relevant.
   6. **Proponowana naprawa:** what to change, the risk, how to verify. Do not implement it.
6. **Check quality.** Follow [output quality](_shared/rules/output-quality.md). The report is about 15 lines
   (the related tickets are a short extra list); when it runs long, shorten the technical detail first, never the
   summary or the cause. The conclusion comes before the justification, and no class name appears without an explanation.

## Output decision

- **Template:** none. The order of the parts in step 5 is the structure.
- **Output format:** Markdown in the chat, in Polish.
- **Generator:** direct writing.

## Error handling and missing data

- **Missing required input:** stop and name the missing field. Do not produce a partial result.
- **Missing required input:** ask for it in the interview step. Never write a placeholder such as "brak" or
  "nie podano" in its place, and never produce output while it is missing.
- **MCP, Jira or GitLab does not respond:** say so directly (for example "comarch-mcp: timeout"), ask the user to
  paste the ticket text, and do not guess its content.
- **Cause cannot be established with certainty:** give the most probable cause, a confidence level and the checks
  that would confirm it. Never present a hypothesis as a confirmed root cause.
- **Unsupported request:** for a fix, a commit, a Jira comment or a status change, say it is out of scope here
  and offer the analysis first, or point to the normal coding flow or the comment skills.

## Expected output

- A Polish chat message of about 15 lines in the order of step 5, with the cause stated in plain language before
  any technical detail, related ticket keys and a verifiable proposed fix. No files are written.

## Quality checklist

- [ ] The Requirements section lists every tool or capability, or says "None".
- [ ] The preflight step runs first, and the interview step runs before any work step.
- [ ] No placeholder such as "brak" or "nie podano" appears in place of a required value.
- [ ] Every required part of the output is filled.
- [ ] Every fact can be traced to the request or the source material.
- [ ] The first sentences are understandable without technical knowledge.
- [ ] Facts and hypotheses are separated, with a confidence level for the cause.
- [ ] The same project was searched for related tickets, and no code was changed.
