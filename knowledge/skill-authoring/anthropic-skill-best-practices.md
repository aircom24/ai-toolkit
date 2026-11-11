---
name: anthropic-skill-best-practices
description: Anthropic's published guidance for writing Agent Skills (frontmatter limits, conciseness, progressive disclosure, workflows, evaluations, scripts); consult it when creating, reviewing or restructuring a skill.
version: 0.1.0
---

# Anthropic skill authoring best practices

Source: "Skill authoring best practices",
<https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices>, read on 2026-11-11.
This file restates the guidance in the toolkit's words and adds how each point maps to this repository.
Re-read the source when a limit or rule here seems out of date.

## Contents

- Frontmatter limits
- Naming
- Description
- Conciseness
- Degrees of freedom
- Progressive disclosure and file structure
- Workflows and feedback loops
- Content
- Scripts
- Evaluations and testing
- Checklist
- How this repository applies it

## Frontmatter limits

- `name`: at most 64 characters; lowercase letters, digits and hyphens only; no XML tags; must not contain the
  reserved words `anthropic` or `claude`.
- `description`: non-empty, at most 1,024 characters, no XML tags; says what the skill does and when to use it.

## Naming

- Prefer the gerund form (`processing-pdfs`, `reviewing-designs`). Noun phrases (`pdf-processing`) and
  action names (`process-pdfs`) are acceptable.
- Avoid vague or generic names (`helper`, `utils`, `data`) and inconsistent patterns inside one collection.

## Description

- Written in the third person ("Processes Excel files…"), never "I can…" or "You can…": it is injected into the
  system prompt.
- Specific, with the key terms and triggers a user would say. It is the only text Claude sees when choosing among
  many skills.

## Conciseness

- Only metadata is preloaded; `SKILL.md` is read when the skill triggers, other files only when needed. Once
  loaded, every token competes with the conversation.
- Assume Claude already knows general concepts. Keep only what it does not know; question every paragraph.

## Degrees of freedom

- High freedom (prose guidance) when several approaches are valid and context decides.
- Medium freedom (template or parametrized script) when a preferred pattern exists.
- Low freedom (exact script, fixed command) when operations are fragile, consistency matters or the order is fixed.

## Progressive disclosure and file structure

- Keep the `SKILL.md` body under 500 lines; move detail into separate files before reaching that.
- `SKILL.md` is an overview that links to the detail files: a guide with references, files per domain, or basic
  content with links to advanced content.
- References stay one level deep: every detail file is linked directly from `SKILL.md`, not from another detail
  file, because nested files may be read only partially.
- Detail files longer than 100 lines start with a table of contents.
- Name files by their content (`form_validation_rules.md`), organize directories by domain, use forward slashes.

## Workflows and feedback loops

- Break complex tasks into numbered steps; for long workflows give a checklist Claude copies and ticks off.
- Build feedback loops: run a validator, fix, repeat; continue only when it passes.
- For batch or high-stakes changes use plan, validate the plan with a script, execute, verify.
- Use conditional workflows for decision points; move large branches into their own files.

## Content

- No time-sensitive statements; keep superseded methods in an "old patterns" section.
- One term per concept throughout the skill.
- Templates for output: strict when the format must not vary, flexible when adaptation helps.
- Concrete input/output examples when quality depends on style.
- Offer one default approach with an escape hatch, not a list of options.

## Scripts

- Scripts handle errors themselves instead of failing and leaving the problem to Claude; messages are specific.
- No unexplained constants; justify every configuration value in a comment.
- Prefer bundled scripts for deterministic work: more reliable, fewer tokens, consistent.
- Say whether Claude runs a script or reads it as reference.
- List required packages and do not assume they are installed.
- Refer to MCP tools by fully qualified name (`Server:tool`).
- Use visual analysis (render to images) when inputs can be rendered.

## Evaluations and testing

- Write evaluations before extensive documentation: run the task without the skill, record the gaps, build at
  least three scenarios, measure the baseline, write the minimum that closes the gaps, iterate.
- An evaluation names the skill, the query, input files and the expected behaviors as a checklist.
- Develop with two instances: one helps write the skill, a fresh one uses it on real tasks; bring observed
  failures back as specific changes.
- Watch how Claude navigates the skill: unexpected read order, missed links, files read every time (move into
  `SKILL.md`), files never read (remove or signal better).
- Test with every model the skill will run on (Haiku needs more guidance; Opus must not be over-explained).

## Checklist

Core quality: specific description with what and when; body under 500 lines; detail in separate files; no
time-sensitive text; consistent terms; concrete examples; references one level deep; clear workflow steps.
Code: scripts solve problems; explicit error handling; justified constants; packages listed; documented scripts;
forward slashes; validation for critical operations; feedback loops for quality-critical tasks.
Testing: at least three evaluations; tested on the target models; tested with real usage.

## How this repository applies it

| Guidance | Where it is enforced |
|---|---|
| `name` and `description` limits, reserved words, XML tags | `scripts/validate_structure.py` |
| Body under 500 lines | `scripts/validate_structure.py` |
| Links one level deep from `SKILL.md` | `scripts/validate_structure.py` (detail files must not link to other detail files) |
| Table of contents in detail files over 100 lines | `scripts/validate_structure.py` |
| Third-person description, conciseness, degrees of freedom, terminology | `skill-builder` review step |
| Evaluations before and after writing | `skill-builder` evaluation step (`skills/<name>/tests/evals.json`, never installed) |
| Scripts solve, justified constants, tests | toolkit convention: tools with tests in `skills/<name>/tests/` |
