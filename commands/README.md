# Commands

Each file in this directory is one command: a prompt that you run on purpose with `/<name>` in Claude Code.
Use a command when the user starts the work with a slash and passes an argument. Use a skill when Claude
should pick the task up on its own from the conversation (see [skills](../skills/README.md)).

Commands are installed into `~/.claude/commands/`, where Claude Code finds them as `/<name>`.

## Layout

```text
commands/
├── README.md           # this file
├── <command-name>.md   # one command: frontmatter + prompt
```

A command is one file. It has no `dependencies`, no `_shared/` links and no links to other files. Everything
the prompt needs must be in its body.

## Frontmatter

```yaml
---
name: jira-comment
description: One or two sentences: what the command does and when to use it.
version: 0.1.0
argument-hint: [what to summarize]
---
```

| Field | Required | Notes |
|-------|----------|-------|
| `name` | yes | Lowercase letters, digits and hyphens. Must equal the file name without `.md`. Not installed; the installed file keeps the file name. |
| `description` | yes | Shown by Claude Code in the command list. |
| `version` | yes | Semantic version of the command. Bump it on every change. Not installed. |
| `argument-hint` | no | Shown after the command name, for example `[what to summarize]`. |

The installer removes `name` and `version` from the installed file, because Claude Code does not use them.
The body is copied unchanged.

## Body

- Write the prompt in the imperative. Refer to the user's input as `$ARGUMENTS`.
- State the default for an empty argument, for example "default: findings from this session".
- A required value the user did not give is asked for, never guessed. See the
  [requirements interview](../rules/requirements-interview.md) rule for the wording.

## Installing

```bash
python3 scripts/install_commands.py --all --dry-run          # preview every command
python3 scripts/install_commands.py jira-comment --yes       # install one command
python3 scripts/uninstall_commands.py jira-comment --dry-run
python3 scripts/uninstall_commands.py jira-comment --yes     # remove a managed command
```

The installer uses the same actions and exit codes as the skill installer. It keeps a manifest in the target
directory, so it can detect local edits and refuses to overwrite files it did not install.

Do not edit files under `~/.claude/commands/` by hand. Change the source here and reinstall.
