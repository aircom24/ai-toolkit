---
name: skill-builder
description: Guides creation of a new skill or a new command in the ai-toolkit repository, from a scaffold through a validated, installable component. Use when the user wants to add, create or start a skill or a slash command, not to run an existing one.
version: 0.4.1
dependencies:
  - rules/accuracy.md
  - rules/environment-preflight.md
  - rules/requirements-interview.md
  - rules/uncertainty-handling.md
  - rules/output-quality.md
  - rules/naming-conventions.md
  - knowledge/skill-authoring/anthropic-skill-best-practices.md
---

# Skill Builder

This skill helps create new skills and new commands that follow the ai-toolkit conventions. The deterministic
parts (the files, the frontmatter, the validation) are done by a script. The content (purpose, steps, output)
is written by you, with the user.

Choose the kind first:

- **Skill:** Claude picks it up from the conversation. It may use shared rules, tools and several steps. Follow the
  skill path below.
- **Command:** the user runs it on purpose as `/<name> [argument]`. It is one prompt in `commands/<name>.md`, with
  no tools, no shared rules and no tests. Follow the command path below.

## Purpose and scope

- **Purpose:** produce a valid new skill directory, or a valid new command file, with a clear purpose and output definition.
- **In scope:** naming, scaffolding, filling the skeleton, validating, previewing installation.
- **Out of scope:** running the new component, changing existing components without the user's request,
  installing into `~/.claude/skills/` or `~/.claude/commands/` without explicit confirmation.

## Requirements

None. The builder itself writes text files and runs the scaffold script with Python's standard library.

## Inputs

| Input | Required | Description |
|-------|----------|-------------|
| `kind` | yes | `skill` or `command`. Asked first, in the interview. |
| `name` | yes | Name in lowercase kebab-case, following [naming conventions](_shared/rules/naming-conventions.md). |
| `description` | yes | One line: what it does and when to use it. |
| `repo` | yes | Path to the ai-toolkit repository root (the directory that contains `skills/`). |
| `purpose` | no | Longer description of the task it solves. |

## Steps

1. **Interview the author.** Follow the [requirements interview](_shared/rules/requirements-interview.md).
   Ask in one numbered message for every missing item: the kind (skill or command), the name, the description,
   the repository path, the required inputs and the exact question for each, the output, and what is out of scope.
   For a skill, also ask for its tools or capabilities (from the preflight catalog, `tools/preflight/preflight_check.py --list`).
   Stop and wait for the answers. Do not create anything before they are complete.
2. **Validate the inputs.** Check that `name` matches the naming rule and that `repo` contains a
   `skills/` directory. If `name` is taken, ask whether to choose another name or edit the existing component.
   Ambiguity is clarified with a question, following [uncertainty handling](_shared/rules/uncertainty-handling.md).
3. **Branch on the kind.**
   - **Skill:** follow steps 4 to 12 of the skill path below.
   - **Command:** follow the command path below.

### Skill path

Follow [Anthropic's skill authoring best practices](_shared/knowledge/skill-authoring/anthropic-skill-best-practices.md):
read it once before step 4.

4. **Preview the scaffold.** Run [the scaffold tool](tools/scaffold_skill.py) with `--dry-run`, from
   this skill's directory:
   `python3 <skill-dir>/tools/scaffold_skill.py <name> --description "<description>" --repo <repo> --dry-run`
   Show the user the planned content.
5. **Create the skill.** After the user agrees, run the same command without `--dry-run`. The tool creates
   `skills/<name>/SKILL.md` and runs the repository validator. If validation fails, fix the cause and
   do not continue.
6. **Write the evaluations before the skill text.** Right after the skeleton exists and before filling any TODO, write at least three scenarios in
   `skills/<name>/tests/evals.json` (never installed), from the author's real tasks: a typical request, an edge case
   and a request that must not trigger the skill or must stop. Each scenario has `query`, optional `files` and
   `expected_behavior` (a checklist of observable results). Ask the author what Claude gets wrong today without the
   skill; those gaps are what the skill must close.
7. **Fill in the TODO markers.** Replace each `TODO` with specific content taken from the author's answers.
   Keep the `dependencies` list to shared files the skill actually links to. Follow
   [accuracy](_shared/rules/accuracy.md): do not invent details the author did not give.
   Every generated skill must keep the preflight step and the interview step first, with one question per required
   input, and must not contain placeholders such as "brak" or "nie podano" for required values.
   If the generated skill lists any capability, add `tools/preflight/preflight_check.py` to its `dependencies`.
   Write only what Claude does not already know. Put deterministic, fragile work in a script under `tools/`
   (low freedom) and judgment in prose (high freedom). Give one default approach, not a menu of options. Detail that
   is needed only sometimes goes to `references/<topic>.md`, linked directly from `SKILL.md` with a line saying when
   to read it; a detail file over 100 lines starts with a table of contents.
8. **Decide the output.** Complete the `Output decision` section: template, output format and generator.
   Follow [output quality](_shared/rules/output-quality.md) for the result definition.
9. **Review against the best practices.** Go through the checklist in the best-practices file and fix every miss:
   description in the third person with what and when and the trigger words; body under 500 lines; one term per
   concept; no dates or "currently" statements that will go stale; references one level deep; workflows with
   numbered steps and a validate-fix-repeat loop where quality matters; scripts that handle their own errors with
   commented constants.
10. **Validate and preview installation.** Run `python3 scripts/validate_structure.py` and
    `python3 scripts/install_skills.py <name> --dry-run` in the repository. The validator enforces the frontmatter
    limits, the 500-line body, one-level references and tables of contents.
11. **Run the evaluations.** For each scenario in `tests/evals.json`, give the query to a fresh sub-agent that has
    only the new `SKILL.md` and its files (not this conversation), and check its run against `expected_behavior`.
    Record pass or fail per item. For a miss, change the skill with the specific cause ("the threshold rule is not
    prominent"), not a general rewrite, and run the failed scenario again. Stop when all pass or the author accepts
    the open misses. Without a sub-agent tool, walk through each scenario yourself and say that the check was not
    independent.
12. **Record the change.** Add an entry under `[Unreleased]` in `CHANGELOG.md`.

### Command path

4. **Preview the scaffold.** Run [the command scaffold tool](tools/scaffold_command.py) with `--dry-run`:
   `python3 <skill-dir>/tools/scaffold_command.py <name> --description "<description>" --repo <repo> --dry-run`
   Show the user the planned content.
5. **Create the command.** After the user agrees, run the same command without `--dry-run`. The tool creates
   `commands/<name>.md` and runs the repository validator. If validation fails, fix the cause and do not continue.
6. **Fill in the TODO markers.** Write the prompt in the imperative. Refer to the user's input as `$ARGUMENTS`.
   State the default for an empty argument. A required value the user did not give is asked for, never guessed.
   A command is one file: it must not declare `dependencies` and must not link to other files. Put everything the
   prompt needs in its body. Set `argument-hint` to the argument's shape, for example `[what to summarize]`.
7. **Validate and preview installation.** Run `python3 scripts/validate_structure.py` and
   `python3 scripts/install_commands.py <name> --dry-run` in the repository.
8. **Record the change.** Add an entry under `[Unreleased]` in `CHANGELOG.md`.

## Error handling and missing data

- **Name already exists:** stop. Do not overwrite the skill or the command.
- **Repository not found:** stop and report the path that was checked.
- **Validation fails:** report every error line; do not hide them by editing the validator.
- **Author refuses to answer a required question:** do not create the skill. Report which question is open.
- **Purpose still unclear after the interview:** do not create the skeleton. Ask again about the open point.

## Expected output

- For a skill: a new directory `skills/<name>/` containing `SKILL.md` with no TODO markers left
  (or only those the user explicitly postponed).
- For a command: a new file `commands/<name>.md` with no TODO markers left, and no `dependencies`.
- For a skill: `tests/evals.json` with at least three scenarios and their recorded results.
- A passing repository validation and a dry-run installation preview.
- A final message with the path of the new component, the remaining TODO markers, and the install command.

## Quality checklist

- [ ] The author answered every interview question before the component was created.
- [ ] For a skill: at least three evaluations were written before the skill text, and each was run by a fresh
      sub-agent with the result recorded.
- [ ] For a skill: the best-practices checklist was reviewed (third-person description with triggers, body under
      500 lines, references one level deep, consistent terms, no time-sensitive text, scripts for fragile work).
- [ ] For a command: the file has no `dependencies`, no links to other files, and uses `$ARGUMENTS`.
- [ ] The generated skill's first steps are the preflight check and the requirements interview, with a question for each required input.
- [ ] Every capability listed in the generated skill exists in the catalog, and the skill depends on the preflight tool.
- [ ] Frontmatter has `name` (equal to the directory name), `description` and `version`.
- [ ] Every shared link in `SKILL.md` matches a declared dependency.
- [ ] No TODO marker remains, or each remaining one is listed as an open question.
- [ ] Repository validation passes.
- [ ] The installation dry run shows the expected files.
