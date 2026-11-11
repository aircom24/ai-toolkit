#!/usr/bin/env python3
"""Remove one command that was installed by install_commands.py.

Only files listed in the commands manifest are removed. A locally changed file is listed before removal.
Removal always needs confirmation: --yes or an interactive answer.

Usage:
  uninstall_commands.py <command-name> [--target DIR] [--dry-run] [--yes]

Exit codes: 0 removed, not installed or dry run; 1 usage error; 2 refused or cancelled.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from _common import (
    DEFAULT_COMMANDS_TARGET,
    EXIT_CONFLICT,
    EXIT_OK,
    EXIT_USAGE,
    NAME_PATTERN,
    confirm,
    read_commands_manifest,
    sha256_file,
    write_commands_manifest,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Remove an ai-toolkit command from Claude Code's commands directory.")
    parser.add_argument("command", help="name of the installed command to remove")
    parser.add_argument("--target", type=Path, default=DEFAULT_COMMANDS_TARGET, help=f"commands directory (default: {DEFAULT_COMMANDS_TARGET})")
    parser.add_argument("--dry-run", action="store_true", help="show what would be removed without deleting")
    parser.add_argument("--yes", action="store_true", help="skip the confirmation prompt")
    args = parser.parse_args(argv)

    if not NAME_PATTERN.match(args.command):
        print(f"ERROR: invalid command name {args.command!r}.", file=sys.stderr)
        return EXIT_USAGE

    target_root = args.target.expanduser()
    path = target_root / f"{args.command}.md"
    manifest = read_commands_manifest(target_root)
    entry = manifest["commands"].get(args.command)
    if entry is None:
        if path.exists():
            print(f"ERROR: {path} is not managed by ai-toolkit (not in the manifest). Refusing to remove it.", file=sys.stderr)
            return EXIT_CONFLICT
        print(f"{args.command}: not installed in {target_root}. Nothing to do.")
        return EXIT_OK

    print(f"Will remove {path}.")
    if path.is_file() and sha256_file(path) != entry["installed_hash"]:
        print("Locally changed file (it will be deleted too):")
        print(f"  - {path.name}")
    if args.dry_run:
        print("Dry run: nothing was removed.")
        return EXIT_OK
    if not confirm(f"Remove {path}?", args.yes):
        print("Cancelled. Nothing was removed.")
        return EXIT_CONFLICT

    if path.exists():
        path.unlink()
    del manifest["commands"][args.command]
    write_commands_manifest(target_root, manifest)
    print(f"Removed {path}")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
