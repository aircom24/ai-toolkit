#!/usr/bin/env python3
"""Validate repository structure, skill metadata, dependencies and local links.

Exit code 0 when all checks pass, 1 when any error is found.
"""

from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path

from _common import (
    COMMANDS_DIR,
    COMPONENT_KINDS,
    EXIT_OK,
    NAME_PATTERN,
    REPO_ROOT,
    SHARED_DIR,
    SKILL_FILE,
    component_files,
    read_frontmatter,
    skill_dependencies,
    skill_dirs,
    split_command,
)

REQUIRED_PATHS = [
    "README.md",
    "CLAUDE.md",
    "CHANGELOG.md",
    ".gitignore",
    "skills/README.md",
    "commands/README.md",
    "rules/README.md",
    "templates/README.md",
    "knowledge/README.md",
    "tools/README.md",
    "config/README.md",
    "tests/README.md",
    "tests/fixtures/.gitkeep",
    "scripts/_common.py",
    "scripts/install_skills.py",
    "scripts/uninstall_skills.py",
    "scripts/install_commands.py",
    "scripts/uninstall_commands.py",
    "scripts/validate_structure.py",
    "scripts/list_components.py",
    "scripts/run_tests.py",
    "tools/preflight/preflight_check.py",
]
LINK_PATTERN = re.compile(r"\]\(([^)\s]+)\)")
PREFLIGHT_TOOL = "tools/preflight/preflight_check.py"
CAPABILITY_ROW = re.compile(r"^\|\s*`([a-z0-9-]+)`\s*\|", re.MULTILINE)
# Anthropic skill authoring best practices (knowledge/skill-authoring/anthropic-skill-best-practices.md):
# frontmatter limits, a short SKILL.md body, detail files linked one level deep with a table of contents.
NAME_MAX = 64
DESCRIPTION_MAX = 1024
RESERVED_WORDS = ("anthropic", "claude")
XML_TAG = re.compile(r"<[^>]+>")
FIRST_OR_SECOND_PERSON = re.compile(r"^(i|i'm|we|you|your)\b", re.IGNORECASE)
BODY_MAX_LINES = 500
TOC_AFTER_LINES = 100
TOC_HEADING = re.compile(r"^#{1,3}\s+(contents|table of contents)\s*$", re.IGNORECASE | re.MULTILINE)
EVALS_MIN = 3
REQUIREMENTS_SECTION = re.compile(r"^## Requirements\s*$(.*?)(?=^## |\Z)", re.MULTILINE | re.DOTALL)


def validate(root: Path = REPO_ROOT) -> list[str]:
    errors: list[str] = []
    for rel in REQUIRED_PATHS:
        if not (root / rel).exists():
            errors.append(f"missing required path: {rel}")
    errors += _check_skills(root)
    for kind in COMPONENT_KINDS:
        errors += _check_components(kind, root)
    errors += _check_commands(root)
    errors += _check_links(root)
    return errors


def _check_skills(root: Path) -> list[str]:
    errors: list[str] = []
    seen: dict[str, str] = {}
    for skill in skill_dirs(root):
        where = f"skills/{skill.name}/{SKILL_FILE}"
        if not NAME_PATTERN.match(skill.name):
            errors.append(f"skills/{skill.name}: directory name must match {NAME_PATTERN.pattern}")
        try:
            meta = read_frontmatter(skill / SKILL_FILE)
            deps = skill_dependencies(skill) if meta is not None else []
        except ValueError as exc:
            errors.append(f"{where}: {exc}")
            continue
        if meta is None:
            errors.append(f"{where}: missing frontmatter")
            continue
        name = str(meta.get("name", ""))
        if name != skill.name:
            errors.append(f"{where}: name {name!r} must equal directory name {skill.name!r}")
        if name in seen:
            errors.append(f"{where}: duplicate skill name {name!r} (also {seen[name]})")
        seen[name] = where
        for field in ("description", "version"):
            if not meta.get(field):
                errors.append(f"{where}: missing field {field!r}")
        for dep in deps:
            target = (root / dep).resolve()
            if root.resolve() not in target.parents or not target.is_file():
                errors.append(f"{where}: dependency not found inside repository: {dep}")
        errors += _check_requirements(where, skill, deps, root)
        errors += _check_best_practices(where, skill, meta)
    return errors


def _check_best_practices(where: str, skill: Path, meta: dict) -> list[str]:
    """Machine-checkable parts of Anthropic's skill authoring guidance."""
    errors: list[str] = []
    name = str(meta.get("name", ""))
    description = str(meta.get("description", ""))
    if len(name) > NAME_MAX:
        errors.append(f"{where}: name is {len(name)} characters; the limit is {NAME_MAX}")
    for word in RESERVED_WORDS:
        if word in name.lower():
            errors.append(f"{where}: name must not contain the reserved word {word!r}")
    if len(description) > DESCRIPTION_MAX:
        errors.append(f"{where}: description is {len(description)} characters; the limit is {DESCRIPTION_MAX}")
    for field, value in (("name", name), ("description", description)):
        if XML_TAG.search(value):
            errors.append(f"{where}: {field} must not contain XML tags")
    if FIRST_OR_SECOND_PERSON.match(description.strip()):
        errors.append(f"{where}: description must be written in the third person "
                      "(\"Processes files…\", not \"I can…\" or \"You can…\")")
    text = (skill / SKILL_FILE).read_text(encoding="utf-8")
    body = text.split("---", 2)[2] if text.startswith("---") and text.count("---") >= 2 else text
    body_lines = len(body.strip("\n").splitlines())
    if body_lines > BODY_MAX_LINES:
        errors.append(f"{where}: body is {body_lines} lines; keep it under {BODY_MAX_LINES} and move detail "
                      "into files linked from SKILL.md")
    linked = {(skill / link.split("#", 1)[0]).resolve() for link in LINK_PATTERN.findall(body)
              if not link.startswith(("http://", "https://", "mailto:", "#", SHARED_DIR + "/"))}
    for detail in sorted(skill.rglob("*.md")):
        rel_parts = detail.relative_to(skill).parts
        if detail.name == SKILL_FILE or "tests" in rel_parts or SHARED_DIR in rel_parts:
            continue
        rel = f"skills/{skill.name}/{detail.relative_to(skill).as_posix()}"
        content = detail.read_text(encoding="utf-8")
        if detail.resolve() not in linked:
            errors.append(f"{rel}: not linked from SKILL.md; link every detail file directly from SKILL.md")
        if len(content.splitlines()) > TOC_AFTER_LINES and not TOC_HEADING.search(content):
            errors.append(f"{rel}: over {TOC_AFTER_LINES} lines without a 'Contents' heading at the top")
        for link in LINK_PATTERN.findall(content):
            path_part = link.split("#", 1)[0]
            if path_part.endswith(".md") and not path_part.startswith(("http://", "https://")):
                errors.append(f"{rel}: links to {link}; references must stay one level deep from SKILL.md")
    evals = skill / "tests" / "evals.json"
    if evals.is_file():
        errors += _check_evals(f"skills/{skill.name}/tests/evals.json", evals)
    return errors


def _check_evals(rel: str, path: Path) -> list[str]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return [f"{rel}: invalid JSON: {exc}"]
    scenarios = data.get("scenarios", data) if isinstance(data, dict) else data
    if not isinstance(scenarios, list) or len(scenarios) < EVALS_MIN:
        return [f"{rel}: needs at least {EVALS_MIN} scenarios"]
    errors = []
    for index, scenario in enumerate(scenarios, start=1):
        if not isinstance(scenario, dict) or not scenario.get("query") or not scenario.get("expected_behavior"):
            errors.append(f"{rel}: scenario {index} needs 'query' and a non-empty 'expected_behavior' list")
    return errors


def _load_catalog(root: Path) -> set[str]:
    path = root / PREFLIGHT_TOOL
    if not path.is_file():
        return set()
    spec = importlib.util.spec_from_file_location("preflight_check", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return set(module.CAPABILITIES)


def _check_requirements(where: str, skill: Path, deps: list[str], root: Path) -> list[str]:
    """Every skill has a Requirements section; listed capability ids exist in the catalog,
    and a skill that lists any depends on the preflight tool."""
    text = (skill / SKILL_FILE).read_text(encoding="utf-8")
    section = REQUIREMENTS_SECTION.search(text)
    if section is None:
        return [f"{where}: missing '## Requirements' section (write 'None' if the skill needs no tools)"]
    errors = []
    catalog = _load_catalog(root)
    capabilities = CAPABILITY_ROW.findall(section.group(1))
    for capability in capabilities:
        if capability not in catalog:
            errors.append(f"{where}: unknown capability {capability!r} in Requirements (see tools/preflight)")
    if capabilities and PREFLIGHT_TOOL not in deps:
        errors.append(f"{where}: lists capabilities but does not depend on {PREFLIGHT_TOOL}")
    return errors


def _check_components(kind: str, root: Path) -> list[str]:
    errors: list[str] = []
    seen: dict[str, str] = {}
    for path in component_files(kind, root):
        rel = path.relative_to(root).as_posix()
        try:
            meta = read_frontmatter(path)
        except ValueError as exc:
            errors.append(f"{rel}: {exc}")
            continue
        if meta is None:
            errors.append(f"{rel}: missing frontmatter (name, description, version)")
            continue
        for field in ("name", "description", "version"):
            if not meta.get(field):
                errors.append(f"{rel}: missing field {field!r}")
        name = str(meta.get("name", ""))
        if name and name != path.stem:
            errors.append(f"{rel}: name {name!r} must equal file name {path.stem!r}")
        if name in seen:
            errors.append(f"{rel}: duplicate {kind} name {name!r} (also {seen[name]})")
        seen[name] = rel
    return errors


def _check_commands(root: Path) -> list[str]:
    """A command is one self-contained file: no dependencies, no links to other files, a non-empty body."""
    errors: list[str] = []
    for path in component_files(COMMANDS_DIR, root):
        rel = path.relative_to(root).as_posix()
        try:
            meta = read_frontmatter(path) or {}
            _, body = split_command(path.read_text(encoding="utf-8"))
        except ValueError:
            continue  # already reported by _check_components
        body_text = "".join(body)
        if "dependencies" in meta:
            errors.append(f"{rel}: commands are single files and must not declare dependencies")
        if not body_text.strip():
            errors.append(f"{rel}: command body is empty")
        for link in LINK_PATTERN.findall(body_text):
            if not link.startswith(("http://", "https://", "mailto:", "#")):
                errors.append(f"{rel}: command links must be absolute URLs, found {link}")
    return errors


def _owning_skill(md: Path, root: Path) -> Path | None:
    parts = md.relative_to(root).parts
    if len(parts) >= 3 and parts[0] == "skills":
        return root / "skills" / parts[1]
    return None


def _check_links(root: Path) -> list[str]:
    """Local markdown links must resolve. Inside a skill they must stay in the skill directory,
    except `_shared/...` links, which must match a declared dependency."""
    errors: list[str] = []
    for md in sorted(root.rglob("*.md")):
        rel = md.relative_to(root).as_posix()
        if ".git" in md.relative_to(root).parts:
            continue
        skill = _owning_skill(md, root)
        deps: set[str] = set()
        if skill is not None and (skill / SKILL_FILE).is_file():
            try:
                deps = set(skill_dependencies(skill))
            except ValueError:
                deps = set()  # already reported by _check_skills
        for link in LINK_PATTERN.findall(md.read_text(encoding="utf-8")):
            if link.startswith(("http://", "https://", "mailto:", "#")):
                continue
            path_part = link.split("#", 1)[0]
            if not path_part:
                continue
            if skill is not None and path_part.startswith(SHARED_DIR + "/"):
                if path_part[len(SHARED_DIR) + 1:] not in deps:
                    errors.append(f"{rel}: link {link} is not declared in the skill's dependencies")
                continue
            target = (md.parent / path_part).resolve()
            if not target.exists():
                errors.append(f"{rel}: broken link {link}")
                continue
            if skill is not None and skill.resolve() not in target.parents:
                errors.append(f"{rel}: link {link} points outside the skill directory")
    return errors


def main() -> int:
    errors = validate(REPO_ROOT)
    for error in errors:
        print(f"ERROR: {error}")
    if errors:
        print(f"\n{len(errors)} error(s) found.")
        return 1
    print("OK: repository structure is valid.")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
