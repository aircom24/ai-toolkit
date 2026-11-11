#!/usr/bin/env python3
"""Install commands from this repository into Claude Code's commands directory.

Each command is copied to <target>/<command-name>.md. The toolkit-only keys `name` and `version` are left
out of the installed file; the body is copied unchanged. A manifest in the target records the source and
installed hash of every managed command, which lets later runs detect local edits.

Examples:
  install_commands.py --all --dry-run
  install_commands.py jira-comment --yes
  install_commands.py --all --yes --target /some/other/dir

Exit codes: 0 success or nothing to do, 1 usage or validation error,
2 conflict, refused or cancelled.
"""

from __future__ import annotations

import argparse
import datetime
import shutil
import sys
from pathlib import Path

from _common import (
    DEFAULT_COMMANDS_TARGET,
    EXIT_CONFLICT,
    EXIT_OK,
    EXIT_USAGE,
    NAME_PATTERN,
    command_sources,
    confirm,
    read_commands_manifest,
    read_frontmatter,
    render_command,
    sha256_file,
    sha256_text,
    write_commands_manifest,
)


def plan_command(name: str, version: str, source_text: str, target_root: Path, manifest: dict, force: bool) -> tuple[str, str]:
    """Decide what happens to one command. Returns (action, message)."""
    path = target_root / f"{name}.md"
    entry = manifest["commands"].get(name)
    if entry is None:
        if not path.exists():
            return "install", "not installed yet"
        return ("replace" if force else "conflict"), f"{path.name} exists but is not managed by ai-toolkit"
    if not path.is_file() or sha256_file(path) != entry["installed_hash"]:
        return ("replace" if force else "conflict"), f"{path.name} is missing or changed since installation"
    if entry["source_hash"] == sha256_text(source_text):
        return "up-to-date", f"version {version} already installed"
    return "update", f"version {entry.get('version', 'unknown')} -> {version}"


def backup_file(path: Path, target_root: Path) -> Path:
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    # Backups sit next to the commands directory, not inside it, so Claude Code never sees them.
    destination = target_root.parent / "ai-toolkit-backups" / f"{path.stem}-{stamp}.md"
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, destination)
    return destination


def write_command(name: str, version: str, source_text: str, target_root: Path, manifest: dict) -> None:
    target_root.mkdir(parents=True, exist_ok=True)
    path = target_root / f"{name}.md"
    path.write_text(render_command(source_text), encoding="utf-8")
    manifest["commands"][name] = {
        "version": version,
        "source_hash": sha256_text(source_text),
        "installed_hash": sha256_file(path),
        "installed_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
    }
    write_commands_manifest(target_root, manifest)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Install ai-toolkit commands into Claude Code's commands directory.")
    parser.add_argument("command", nargs="?", help="name of one command to install")
    parser.add_argument("--all", action="store_true", help="install every command in the repository")
    parser.add_argument("--target", type=Path, default=DEFAULT_COMMANDS_TARGET, help=f"commands directory (default: {DEFAULT_COMMANDS_TARGET})")
    parser.add_argument("--dry-run", action="store_true", help="show planned changes without touching files")
    parser.add_argument("--yes", action="store_true", help="skip the confirmation prompt")
    parser.add_argument("--force", action="store_true", help="replace local changes or unmanaged files (a backup is kept)")
    args = parser.parse_args(argv)

    if bool(args.command) == args.all:
        print("ERROR: give either a command name or --all.", file=sys.stderr)
        return EXIT_USAGE

    sources = command_sources()
    names = sorted(sources) if args.all else [args.command]
    for name in names:
        if not NAME_PATTERN.match(name) or name not in sources:
            known = ", ".join(sorted(sources)) or "none"
            print(f"ERROR: unknown command {name!r}. Available: {known}", file=sys.stderr)
            return EXIT_USAGE

    target_root = args.target.expanduser()
    manifest = read_commands_manifest(target_root)
    plans: list[tuple[str, str, str, str, str]] = []
    try:
        for name in names:
            source_text = sources[name].read_text(encoding="utf-8")
            render_command(source_text)  # fails early on a command without a valid frontmatter block
            version = str(read_frontmatter(sources[name]).get("version", "unknown"))
            action, message = plan_command(name, version, source_text, target_root, manifest, args.force)
            plans.append((name, version, source_text, action, message))
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return EXIT_USAGE

    print(f"Target: {target_root}")
    for name, _, _, action, message in plans:
        print(f"  [{action}] {name}: {message}")

    if any(plan[3] == "conflict" for plan in plans):
        print("ERROR: conflicts found, nothing was changed. Resolve them manually or re-run with --force (backups are kept).", file=sys.stderr)
        return EXIT_CONFLICT
    if args.dry_run:
        print("Dry run: no files were changed.")
        return EXIT_OK

    pending = [plan for plan in plans if plan[3] != "up-to-date"]
    if not pending:
        print("Nothing to do.")
        return EXIT_OK
    if not confirm(f"Apply {len(pending)} change(s) to {target_root}?", args.yes):
        print("Cancelled. Nothing was changed.")
        return EXIT_CONFLICT

    try:
        for name, version, source_text, action, _ in pending:
            path = target_root / f"{name}.md"
            if action == "replace" and path.exists():
                print(f"  backup: {backup_file(path, target_root)}")
            write_command(name, version, source_text, target_root, manifest)
            print(f"  installed {name} {version}")
    except OSError as exc:
        print(f"ERROR: could not write to {target_root}: {exc}", file=sys.stderr)
        return EXIT_USAGE
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
