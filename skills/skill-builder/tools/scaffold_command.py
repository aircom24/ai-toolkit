#!/usr/bin/env python3
"""Create a command skeleton in an ai-toolkit repository, then validate the repository.

A command is one Markdown file in commands/, run by the user as /<name>. The skeleton is deterministic:
the same name and description always produce the same file. Sections marked TODO are for the author to fill in.

Usage:
  scaffold_command.py <command-name> --description "..." [--repo PATH] [--dry-run]

Exit codes: 0 created (or dry run) and valid, 1 usage error, 2 refused because the command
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
argument-hint: TODO: argument hint
---

TODO: one sentence on what this command produces.

Input: $ARGUMENTS

TODO: the default when $ARGUMENTS is empty, or the question to ask if a required value is missing.

Rules:
- TODO: the rules Claude follows while it runs the command.
- A required value the user did not give is asked for, never guessed.
- TODO: the rules for accuracy and for anything the command must not do.

Output:
TODO: the exact shape of the result the user receives.
"""


def render(name: str, description: str) -> str:
    return SKELETON.replace("__NAME__", name).replace("__DESCRIPTION__", description)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Create a command skeleton in an ai-toolkit repository.")
    parser.add_argument("name", help="command name: lowercase letters, digits and hyphens")
    parser.add_argument("--description", required=True, help="one line: what the command does and when to run it")
    parser.add_argument("--repo", type=Path, default=Path.cwd(), help="ai-toolkit repository root (default: current directory)")
    parser.add_argument("--dry-run", action="store_true", help="print the planned file without writing it")
    args = parser.parse_args(argv)

    if not NAME_PATTERN.match(args.name):
        print(f"ERROR: invalid command name {args.name!r}; use lowercase letters, digits and hyphens.", file=sys.stderr)
        return EXIT_USAGE
    description = args.description.strip()
    if not description or "\n" in description:
        print("ERROR: --description must be a non-empty single line.", file=sys.stderr)
        return EXIT_USAGE

    repo = args.repo.expanduser().resolve()
    if not (repo / "skills").is_dir():
        print(f"ERROR: {repo} is not an ai-toolkit repository (no skills/ directory).", file=sys.stderr)
        return EXIT_USAGE
    target = repo / "commands" / f"{args.name}.md"
    if target.exists():
        print(f"ERROR: {target} already exists. Choose another name or edit the existing command.", file=sys.stderr)
        return EXIT_EXISTS

    content = render(args.name, description)
    if args.dry_run:
        print(f"Dry run: would create {target}")
        print(content)
        return EXIT_OK

    target.parent.mkdir(exist_ok=True)
    target.write_text(content, encoding="utf-8")
    print(f"Created {target}")

    validator = repo / "scripts" / "validate_structure.py"
    if validator.is_file():
        result = subprocess.run([sys.executable, str(validator)], cwd=repo, capture_output=True, text=True)
        print(result.stdout.rstrip())
        if result.returncode != 0:
            print(result.stderr.rstrip(), file=sys.stderr)
            return EXIT_INVALID

    todos = [number for number, line in enumerate(content.splitlines(), 1) if "TODO" in line]
    print(f"Next: fill in {len(todos)} TODO marker(s) in {target.name} (lines {', '.join(map(str, todos))}).")
    print(f"Then run: python3 scripts/validate_structure.py and python3 scripts/install_commands.py {args.name} --dry-run")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
