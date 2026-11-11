#!/usr/bin/env python3
"""Create a skill skeleton in an ai-toolkit repository, then validate the repository.

The skeleton is deterministic: the same name and description always produce the same file.
Sections marked TODO are for the author to fill in.

Usage:
  scaffold_skill.py <skill-name> --description "..." [--repo PATH] [--dry-run]

Exit codes: 0 created (or dry run) and valid, 1 usage error, 2 refused because the skill
already exists, 3 created but repository validation failed.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

NAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]*$")
EXIT_OK, EXIT_USAGE, EXIT_EXISTS, EXIT_INVALID = 0, 1, 2, 3

SKELETON = """---
name: __NAME__
description: __DESCRIPTION__
version: 0.1.0
dependencies:
  - rules/accuracy.md
  - rules/environment-preflight.md
  - rules/requirements-interview.md
  - rules/uncertainty-handling.md
  - rules/output-quality.md
---

# __TITLE__

## Purpose and scope

- **Purpose:** TODO: one sentence on what this skill produces.
- **In scope:** TODO
- **Out of scope:** TODO

## Requirements

TODO: list the tools and capabilities this skill needs, one per row, with the id in backticks
(ids are in `tools/preflight/preflight_check.py --list`). Write "None" if the skill needs no tools.

| Capability | Why it is needed |
|------------|------------------|
| TODO | TODO |

## Inputs

Each required input is asked for in the interview step. Do not work from a guessed value.

| Input | Required | Question to ask the user if missing |
|-------|----------|-------------------------------------|
| TODO: input name | yes | TODO: the exact question to ask. |

## Steps

1. **Check requirements.** Follow the [environment preflight](_shared/rules/environment-preflight.md).
   Check every capability in Requirements. If one is missing, report it with its hint and stop. Do not continue
   with a different method unless the skill declares one.
2. **Interview the user.** Follow the [requirements interview](_shared/rules/requirements-interview.md).
   Ask all missing required inputs in one numbered message, then stop and wait. Do not run the next steps
   until every required input is given.
3. **Validate the inputs.** Stop at the first blocking problem and report it.
4. **Do the work.** TODO: describe the main steps. Follow [accuracy](_shared/rules/accuracy.md).
   Resolve any ambiguity with the uncertainty rule, [uncertainty handling](_shared/rules/uncertainty-handling.md),
   by asking, not by assuming.
5. **Check quality.** Follow [output quality](_shared/rules/output-quality.md).

## Output decision

- **Template:** none. Add one under `templates/` in this skill if the output needs a fixed structure.
- **Output format:** Markdown, unless the request asks for another format.
- **Generator:** direct writing. TODO: name a helper from `tools/` if a conversion is needed.

## Error handling and missing data

- **Missing required input:** stop and name the missing field. Do not produce a partial result.
- **Missing required input:** ask for it in the interview step. Never write a placeholder such as "brak" or
  "nie podano" in its place, and never produce output while it is missing.
- **Unsupported request:** TODO: say what is out of scope and what the skill can do instead.

## Expected output

- TODO: file name, location and contents.

## Quality checklist

- [ ] The Requirements section lists every tool or capability, or says "None".
- [ ] The preflight step runs first, and the interview step runs before any work step.
- [ ] No placeholder such as "brak" or "nie podano" appears in place of a required value.
- [ ] Every required part of the output is filled.
- [ ] Every fact can be traced to the request or the source material.
"""


def render(name: str, description: str) -> str:
    title = name.replace("-", " ").title()
    return SKELETON.replace("__NAME__", name).replace("__DESCRIPTION__", description).replace("__TITLE__", title)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Create a skill skeleton in an ai-toolkit repository.")
    parser.add_argument("name", help="skill name: lowercase letters, digits and hyphens")
    parser.add_argument("--description", required=True, help="one line: what the skill does and when to use it")
    parser.add_argument("--repo", type=Path, default=Path.cwd(), help="ai-toolkit repository root (default: current directory)")
    parser.add_argument("--dry-run", action="store_true", help="print the planned file without writing it")
    args = parser.parse_args(argv)

    if not NAME_PATTERN.match(args.name):
        print(f"ERROR: invalid skill name {args.name!r}; use lowercase letters, digits and hyphens.", file=sys.stderr)
        return EXIT_USAGE
    description = args.description.strip()
    if not description or "\n" in description:
        print("ERROR: --description must be a non-empty single line.", file=sys.stderr)
        return EXIT_USAGE

    repo = args.repo.expanduser().resolve()
    if not (repo / "skills").is_dir():
        print(f"ERROR: {repo} is not an ai-toolkit repository (no skills/ directory).", file=sys.stderr)
        return EXIT_USAGE
    target = repo / "skills" / args.name
    if target.exists():
        print(f"ERROR: {target} already exists. Choose another name or edit the existing skill.", file=sys.stderr)
        return EXIT_EXISTS

    content = render(args.name, description)
    if args.dry_run:
        print(f"Dry run: would create {target / 'SKILL.md'}")
        print(content)
        return EXIT_OK

    target.mkdir()
    (target / "SKILL.md").write_text(content, encoding="utf-8")
    print(f"Created {target / 'SKILL.md'}")

    validator = repo / "scripts" / "validate_structure.py"
    if validator.is_file():
        result = subprocess.run([sys.executable, str(validator)], cwd=repo, capture_output=True, text=True)
        print(result.stdout.rstrip())
        if result.returncode != 0:
            print(result.stderr.rstrip(), file=sys.stderr)
            return EXIT_INVALID

    todos = [number for number, line in enumerate(content.splitlines(), 1) if "TODO" in line]
    print(f"Next: fill in {len(todos)} TODO marker(s) in SKILL.md (lines {', '.join(map(str, todos))}).")
    print(f"Then run: python3 scripts/validate_structure.py and python3 scripts/install_skills.py {args.name} --dry-run")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
