# CLAUDE.md

Guidance for working in this repository. Read [README.md](README.md) for architecture and commands.

- This repository is the source of truth for skills, commands, rules, templates, knowledge and tools. Edit sources here.
- Never edit installed copies under `~/.claude/skills/` by hand. Change the source and reinstall with `scripts/install_skills.py`.
- Never edit installed copies under `~/.claude/commands/` by hand. Change the source in `commands/` and reinstall with `scripts/install_commands.py`.
- Every command file in `commands/` needs frontmatter with `name` (equal to the file name), `description` and `version`. A command is one file: no `dependencies` and no links to other files.
- Installed skills must stay self-contained. Reference shared files only through `dependencies` and `_shared/` links.
- Every `SKILL.md` needs frontmatter with `name` (equal to the directory name), `description` and `version`.
- Run `python3 scripts/validate_structure.py` and `python3 scripts/run_tests.py` after every change.
- Tests sit next to what they test. Toolkit tests (validator, installer, preflight) go in `tests/`. A skill's tests go in
  `skills/<name>/tests/` and are never installed: the installer skips every `tests/` folder.
- Keep skill-specific fixtures in `skills/<name>/tests/fixtures/`, not in the root `tests/`.
- Preview installs with `--dry-run` first. Never remove or overwrite installed skills without confirmation.
- Keep the example skill domain-neutral; do not add business-specific content to it.
- Do not commit or store secrets, tokens or personal data anywhere in the repository.
- Write documentation in English.
- Record every user-visible change under `[Unreleased]` in `CHANGELOG.md`.
- Do not run `git init`, `git commit`, `git push` or other history-changing commands unless the user asks for them explicitly.
