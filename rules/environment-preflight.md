---
name: environment-preflight
description: Check the tools and capabilities a skill needs before its interview, and tell the user what is missing.
version: 0.2.0
---

# Environment preflight

## Purpose

Find out before the interview whether the skill can do its job here, so the user is not asked questions for a
result the machine cannot produce.

## Rules

- Run the check for every capability listed in the skill's `Requirements` section before any other step.
- Report the result to the user in one short list: each capability, present or missing, and for a missing one
  the hint from the check.
- If a required capability is missing, stop. Ask the user to set it up, or to choose an alternative that the skill
  declares. Do not switch method silently.
- If an optional capability is missing, say what it is needed for and ask whether to continue without it.
- Never install software, change system settings or run setup commands on the user's behalf. Give the user the
  command and let them run it.
- Do not treat a passing check as proof that a tool works. Where a tool is essential (for example a PDF reader),
  the skill's first real use of it must still be checked, and a failure is reported as a failure.
- A skill with no requirements says so in one line and continues.
- Agent tools (an MCP browser, a sub-agent, web search) are not in the catalog. A skill that needs them checks each
  one directly: load it and make one harmless call (for a browser, run code that only returns a value). An optional
  agent tool that is missing is reported in the same list; the skill says in its steps what it does without it,
  so no question is needed.

## Why

A skill that discovers at the end that a PDF reader or a screenshot tool is missing has already taken the user's
time, and may have produced a partial result. Checking first costs seconds.

## How to apply

Place the preflight step first in the skill. For catalog capabilities it uses the shared tool
`tools/preflight/preflight_check.py`, which must be listed in the skill's `dependencies`, and reports with the
exit code and hints it returns. For agent tools it makes the direct call described above.
