# Skills

Each subdirectory is one independent skill. A skill is the unit that gets installed into Claude
Code's global skills directory.

A prompt that the user runs on purpose with `/<name>` is a command, not a skill. Commands live in
[`commands/`](../commands/README.md) and are installed separately.

## Layout

```text
skills/
└── <skill-name>/
    ├── SKILL.md        # required: frontmatter + instructions
    ├── tests/          # optional: this skill's tests, never installed
    └── ...             # optional: extra files used only by this skill
```

The directory name, the `name` field and the installed directory name must be identical.

## Frontmatter

```yaml
---
name: example-skill
description: One or two sentences: what the skill does and when to use it.
version: 0.1.0
dependencies:           # optional, repository files this skill needs
  - rules/accuracy.md
  - templates/document-template.md
---
```

| Field | Required | Notes |
|-------|----------|-------|
| `name` | yes | Lowercase letters, digits and hyphens. Must equal the directory name. |
| `description` | yes | Claude Code uses it to decide when to invoke the skill. Write it as a trigger condition. |
| `version` | yes | Semantic version of the skill. Bump it on every change. |
| `dependencies` | no | Paths relative to the repository root. Copied into the installed skill under `_shared/`. |

## Referencing shared material

Inside `SKILL.md` and other skill files, link to shared files with the `_shared/` prefix. The link
target is the path `_shared/rules/accuracy.md` inside a Markdown link. Repository-level docs such as
this file must not use that form, because the path does not exist here. The installer copies every declared dependency to
that location, so the installed skill never points back into the repository.

Rules for links:

- A `_shared/...` link must match an entry in `dependencies`.
- Any other relative link must stay inside the skill directory.
- Links to absolute paths or other repository locations are rejected by the validator.

## Adding a skill

1. Create `skills/<skill-name>/SKILL.md` with frontmatter.
2. Declare shared rules and templates in `dependencies` and reference them with `_shared/` links.
3. Start from [`example-skill`](example-skill/SKILL.md) for the expected sections.
4. Run `python3 scripts/validate_structure.py`.
5. Preview the installation: `python3 scripts/install_skills.py <skill-name> --dry-run`.
6. Add an entry under `[Unreleased]` in `CHANGELOG.md`.

## Skill-specific resources

A skill keeps what only it needs inside its own directory. Typical subfolders are optional:

```text
skills/<skill-name>/
├── SKILL.md
├── templates/      # document skeletons used only by this skill
├── formats/        # output format specifications (sections, fields, file conventions)
├── tools/          # helper scripts this skill runs
└── tests/          # unittest files and fixtures for this skill; never copied on install
```

Files here are copied on install and referenced with relative links from `SKILL.md`, for example a link
whose target is `templates/recipe-template.md`. They do not need to be declared in `dependencies`.

Only files that more than one skill uses belong in the shared `rules/`, `templates/` and `knowledge/`
folders. Those are declared in `dependencies` as described above.

## Output decisions

Not every task needs a template, a specific output format or a generator tool. Each skill decides this
per request, and states the decision in its `SKILL.md` under a section named `Output decision`:

| Decision | Options the skill can choose from |
|----------|-----------------------------------|
| Template | None, or a specific template from the skill's `templates/` or the shared `templates/` |
| Output format | Markdown by default; PDF, DOCX, HTML, CSV, JSON or others only when the request asks for them |
| Generator | Direct writing of the file, or a helper from `tools/` that converts Markdown to another format |

Rules for these decisions:

- The request decides. Pick the format the user named; otherwise use Markdown.
- If the request does not make the format or template clear, ask one focused question
  (see the shared [uncertainty handling](../rules/uncertainty-handling.md) rule).
- A format that needs an external program (for example a PDF converter) must list that program in the
  skill's requirements and handle its absence by stopping with a clear message, not by silently
  switching format.
- A helper in `tools/` is used only when the decision needs it. Declare it in `SKILL.md`, and say what
  it produces.

The `example-skill` shows this pattern with a fixed Markdown output and no generator.

## Installation model

The repository is the source of truth. Nothing in `skills/` is active for Claude Code until
`scripts/install_skills.py` copies it to `~/.claude/skills/`. Start a new Claude Code session
after installing if a new skill does not show up.

Do not edit installed copies. Change the source here and reinstall; the installer will detect and
protect local edits (see the main [README](../README.md#installing-updating-and-removing-skills)).
