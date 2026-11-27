#!/usr/bin/env python3
"""Select the catalog rules that apply to a code change.

Reads a unified diff (from git or from a file), detects the languages and frameworks it touches, matches every
rule of the catalog against it, and prints one JSON document: the checklist rules in batches, the architecture
rules, the rules left to linters or scripts, and the languages the catalog has no trigger patterns for.

The selection is deterministic so that two reviews of the same diff check the same rules; judging the code is
left to the reviewer. Standard library only.

Exit codes: 0 selection printed, 2 usage or catalog error, 3 no changes found (ask the user for a scope).
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import re
import subprocess
import sys
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
CATALOG_DIR = SKILL_DIR / "catalog"
RULE_SUFFIX = ".rule"

EXIT_USAGE = 2
EXIT_NO_CHANGES = 3

# A batch is one checklist pass. Beyond about a dozen rules per pass the reviewer starts ticking rows without
# reading the code, so larger checklists are split.
BATCH_SIZE = 12
# Untracked files larger than this are generated or binary in practice; they would flood the trigger matching.
MAX_UNTRACKED_BYTES = 1_000_000
# Tried in order when the default branch is not known from origin/HEAD.
DEFAULT_BRANCH_CANDIDATES = ("main", "master", "develop")

MODES = ("quick", "full")
LEVELS = ("idiom", "design", "architecture")
SCOPES = ("diff", "module", "system")
ENFORCEMENTS = ("llm", "llm+context", "script", "linter")
SEVERITIES = ("blocker", "major", "minor")
REQUIRED_FIELDS = ("id", "name", "level", "area", "scope", "enforcement", "severity", "applies_to")

LANGUAGE_BY_SUFFIX = {
    ".java": "java",
    ".kt": "kotlin",
    ".py": "python",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".js": "javascript",
    ".jsx": "javascript",
    ".sql": "sql",
}

# Framework -> (path pattern, content pattern). Content is checked against the whole changed file when the
# repository is available (imports sit outside the hunks), otherwise against the diff.
FRAMEWORK_SIGNALS = {
    "spring": (None, r"org\.springframework|@(Transactional|Autowired|Component|Service|Bean)\b"),
    "jpa": (None, r"(javax|jakarta)\.persistence|\bEntityManager\b|create(Native)?Query\("),
    "kafka": (None, r"org\.apache\.kafka|@KafkaListener|\bKafkaTemplate\b"),
    "jms": (None, r"(javax|jakarta)\.jms|@JmsListener|\bJmsTemplate\b"),
    "flyway": (r"(^|/)(V\d[\w.]*|R)__\w+\.sql$|(^|/)db/migration/", None),
    "angular": (r"\.(component|module|guard|service)\.ts$", r"@angular/"),
}


class CatalogError(Exception):
    pass


# ---------------------------------------------------------------- catalog

def parse_header(text: str, source: str) -> dict:
    """Parse the leading `---` block: `key: value` pairs and `key:` followed by `  - item` lists."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise CatalogError(f"{source}: missing '---' header")
    try:
        end = lines.index("---", 1)
    except ValueError:
        raise CatalogError(f"{source}: header block is not closed")
    data: dict = {}
    list_key = None
    for line in lines[1:end]:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if line.startswith("  - ") and list_key is not None:
            data[list_key].append(line[4:].strip())
            continue
        key, sep, value = line.partition(":")
        if not sep or line.startswith(" "):
            raise CatalogError(f"{source}: unsupported header line: {line!r}")
        key, value = key.strip(), value.strip()
        if value:
            data[key], list_key = value, None
        else:
            data[key], list_key = [], key
    return data


def load_catalog(catalog_dir: Path = CATALOG_DIR) -> list[dict]:
    rules, errors, seen = [], [], {}
    for path in sorted(catalog_dir.rglob(f"*{RULE_SUFFIX}")):
        source = path.relative_to(catalog_dir).as_posix()
        try:
            rule = parse_header(path.read_text(encoding="utf-8"), source)
        except CatalogError as exc:
            errors.append(str(exc))
            continue
        errors += _check_rule(rule, source, seen)
        rule["path"] = str(path)
        rules.append(rule)
    if errors:
        raise CatalogError("\n".join(errors))
    return rules


def _check_rule(rule: dict, source: str, seen: dict) -> list[str]:
    errors = [f"{source}: missing field {field!r}" for field in REQUIRED_FIELDS if not rule.get(field)]
    for field, allowed in (("level", LEVELS), ("scope", SCOPES), ("enforcement", ENFORCEMENTS),
                           ("severity", SEVERITIES)):
        if rule.get(field) and rule[field] not in allowed:
            errors.append(f"{source}: {field} {rule[field]!r} is not one of {', '.join(allowed)}")
    for field in ("applies_to", "detect", "aliases", "paths", "content", "related"):
        value = rule.setdefault(field, [])
        if not isinstance(value, list):
            errors.append(f"{source}: {field!r} must be a list")
    for pattern in rule.get("content", []) if isinstance(rule.get("content"), list) else []:
        try:
            re.compile(pattern)
        except re.error as exc:
            errors.append(f"{source}: content pattern {pattern!r} is not a valid regex: {exc}")
    rule_id = rule.get("id")
    if rule_id:
        if not Path(source).stem == rule_id:
            errors.append(f"{source}: file name must be {rule_id}{RULE_SUFFIX}")
        if rule_id in seen:
            errors.append(f"{source}: duplicate id {rule_id} (also {seen[rule_id]})")
        seen[rule_id] = source
    return errors


# ---------------------------------------------------------------- diff

def parse_diff(text: str) -> dict[str, list[str]]:
    """Return changed file -> lines of its hunks (added, removed and context, without the +/-/space marker)."""
    files: dict[str, list[str]] = {}
    current = None
    old_left = new_left = 0  # lines still expected in the current hunk, from its @@ header
    for line in text.splitlines():
        if old_left > 0 or new_left > 0:
            # Inside a hunk, so "--- x" is a removed line (e.g. an SQL comment), never a file header.
            marker = line[:1]
            if marker in ("+", "-", " ", "") and current is not None:
                files[current].append(line[1:])
            if marker in ("-", " ", ""):
                old_left -= 1
            if marker in ("+", " ", ""):
                new_left -= 1
            continue
        if line.startswith("diff --git "):
            match = re.match(r"diff --git a/(.+?) b/(.+)$", line)
            current = match.group(2) if match else None
            if current is not None:
                files.setdefault(current, [])
        elif line.startswith("+++ "):
            target = line[4:].strip()
            if target.startswith("b/"):
                current = target[2:]
                files.setdefault(current, [])
        elif line.startswith("@@"):
            header = re.match(r"@@ -\d+(?:,(\d+))? \+\d+(?:,(\d+))? @@", line)
            if header:
                old_left = int(header.group(1)) if header.group(1) is not None else 1
                new_left = int(header.group(2)) if header.group(2) is not None else 1
    return files


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or f"git {' '.join(args)} failed")
    return result.stdout


def _untracked_as_diff(repo: Path) -> str:
    parts = []
    for rel in _git(repo, "ls-files", "--others", "--exclude-standard").splitlines():
        path = repo / rel
        if not path.is_file() or path.stat().st_size > MAX_UNTRACKED_BYTES:
            continue
        try:
            body = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        lines = body.splitlines()
        parts.append(f"diff --git a/{rel} b/{rel}\n--- /dev/null\n+++ b/{rel}\n@@ -0,0 +1,{len(lines)} @@\n"
                     + "".join(f"+{line}\n" for line in lines))
    return "".join(parts)


def _default_branch(repo: Path) -> str | None:
    try:
        ref = _git(repo, "symbolic-ref", "--quiet", "refs/remotes/origin/HEAD").strip()
        prefix = "refs/remotes/"
        return ref[len(prefix):] if ref.startswith(prefix) else ref
    except RuntimeError:
        pass
    for name in DEFAULT_BRANCH_CANDIDATES:
        try:
            _git(repo, "rev-parse", "--verify", "--quiet", name)
            return name
        except RuntimeError:
            continue
    return None


def diff_from_git(repo: Path, base: str | None) -> tuple[str, str]:
    """Return (diff text, description of what was compared)."""
    if base:
        merge_base = _git(repo, "merge-base", base, "HEAD").strip()
        return _git(repo, "diff", merge_base) + _untracked_as_diff(repo), f"changes since {base}"
    text = _git(repo, "diff", "HEAD") + _untracked_as_diff(repo)
    if text.strip():
        return text, "uncommitted changes"
    branch = _default_branch(repo)
    if branch:
        merge_base = _git(repo, "merge-base", branch, "HEAD").strip()
        text = _git(repo, "diff", merge_base)
        if text.strip():
            return text, f"branch changes since {branch}"
    if branch:
        return "", f"no uncommitted changes and no commits since {branch}"
    return "", "no uncommitted changes, and no default branch (origin/HEAD, main, master, develop) to compare with"


def diff_from_paths(repo: Path, paths: list[str]) -> str:
    """Review whole files: every line counts as added."""
    parts = []
    for rel in paths:
        path = (repo / rel)
        files = sorted(p for p in path.rglob("*") if p.is_file()) if path.is_dir() else [path]
        for file in files:
            try:
                lines = file.read_text(encoding="utf-8").splitlines()
            except (OSError, UnicodeDecodeError):
                continue
            name = file.relative_to(repo).as_posix()
            parts.append(f"diff --git a/{name} b/{name}\n+++ b/{name}\n@@ -0,0 +1,{len(lines)} @@\n"
                         + "".join(f"+{line}\n" for line in lines))
    return "".join(parts)


# ---------------------------------------------------------------- detection and selection

def detect_technologies(files: dict[str, list[str]], repo: Path | None) -> tuple[list[str], list[str]]:
    languages = sorted({LANGUAGE_BY_SUFFIX[Path(f).suffix] for f in files if Path(f).suffix in LANGUAGE_BY_SUFFIX})
    frameworks = set()
    for name, lines in files.items():
        full = repo / name if repo else None
        text = full.read_text(encoding="utf-8", errors="replace") if full and full.is_file() else "\n".join(lines)
        for framework, (path_pattern, content_pattern) in FRAMEWORK_SIGNALS.items():
            if path_pattern and re.search(path_pattern, name):
                frameworks.add(framework)
            if content_pattern and re.search(content_pattern, text):
                frameworks.add(framework)
    return languages, sorted(frameworks)


def _path_matches(name: str, pattern: str) -> bool:
    return fnmatch.fnmatch(name, pattern) or (pattern.startswith("**/") and fnmatch.fnmatch(name, pattern[3:]))


def match_rule(rule: dict, files: dict[str, list[str]]) -> list[str]:
    """Return why the rule fires on this diff; an empty list means it does not. No triggers: always fires."""
    if not rule["paths"] and not rule["content"]:
        return ["no triggers: applies to every change of its technologies"]
    reasons = []
    for name, lines in files.items():
        if any(_path_matches(name, pattern) for pattern in rule["paths"]):
            reasons.append(f"path {name}")
        text = "\n".join(lines)
        for pattern in rule["content"]:
            if re.search(pattern, text):
                reasons.append(f"/{pattern}/ in {name}")
    return reasons


def select(rules: list[dict], files: dict[str, list[str]], repo: Path | None, mode: str,
           areas: set[str], levels: set[str]) -> dict:
    languages, frameworks = detect_technologies(files, repo)
    technologies = {"universal", *languages, *frameworks}
    in_scope = [r for r in rules
                if technologies & set(r["applies_to"])
                and (mode == "full" or r["level"] != "architecture")
                and (not areas or r["area"] in areas)
                and (not levels or r["level"] in levels)]
    checklist, architecture, linter, script = [], [], [], []
    for rule in in_scope:
        reasons = match_rule(rule, files)
        if not reasons:
            continue
        entry = {key: rule[key] for key in ("id", "name", "level", "area", "scope", "enforcement", "severity",
                                            "path")}
        entry["matched"] = reasons
        if rule["enforcement"] == "linter":
            linter.append(entry)
        elif rule["enforcement"] == "script":
            script.append(entry)
        elif rule["level"] == "architecture":
            architecture.append(entry)
        else:
            checklist.append(entry)
    checklist.sort(key=lambda r: (r["area"], r["id"]))
    covered = {lang for r in in_scope for lang in r["detect"]}
    return {
        "files": sorted(files),
        "languages": languages,
        "frameworks": frameworks,
        "batches": [checklist[i:i + BATCH_SIZE] for i in range(0, len(checklist), BATCH_SIZE)],
        "architecture": sorted(architecture, key=lambda r: r["id"]),
        "linter": [r["id"] for r in linter],
        "script": [r["id"] for r in script],
        "uncovered_languages": [lang for lang in languages if lang not in covered],
        # Files of no language the catalog knows (docs, configuration, resources); listed so the report can say so.
        "unclassified_files": sorted(f for f in files if Path(f).suffix not in LANGUAGE_BY_SUFFIX),
        # Rules the review judges (checklist and architecture); the first line of the report counts their states.
        "rule_count": len(checklist) + len(architecture),
    }


# ---------------------------------------------------------------- command line

def _split(value: str | None) -> set[str]:
    return {item.strip() for item in value.split(",") if item.strip()} if value else set()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--mode", choices=MODES, default="quick")
    parser.add_argument("--repo", default=".", help="repository root (default: current directory)")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--diff-file", help="read the diff from this file instead of git")
    source.add_argument("--base", help="review changes since the merge base with this ref")
    source.add_argument("--paths", nargs="+", help="review these files or directories as a whole")
    parser.add_argument("--area", help="comma-separated areas to keep, e.g. integration,logging")
    parser.add_argument("--level", help="comma-separated levels to keep: idiom,design,architecture")
    parser.add_argument("--catalog", default=str(CATALOG_DIR), help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    repo = Path(args.repo).resolve()
    levels = _split(args.level)
    if levels - set(LEVELS):
        print(f"error: unknown level(s): {', '.join(sorted(levels - set(LEVELS)))}", file=sys.stderr)
        return EXIT_USAGE
    try:
        rules = load_catalog(Path(args.catalog))
    except CatalogError as exc:
        print(f"error: the rule catalog is invalid:\n{exc}", file=sys.stderr)
        return EXIT_USAGE

    try:
        if args.diff_file:
            text, described = Path(args.diff_file).read_text(encoding="utf-8"), f"diff file {args.diff_file}"
        elif args.paths:
            text, described = diff_from_paths(repo, args.paths), f"whole files: {' '.join(args.paths)}"
        else:
            text, described = diff_from_git(repo, args.base)
    except FileNotFoundError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    except RuntimeError as exc:
        print(f"error: git failed in {repo}: {exc}\nRun inside a repository or pass --diff-file.", file=sys.stderr)
        return EXIT_USAGE

    files = parse_diff(text)
    if not files:
        print(f"no changes found ({described}); ask the user which scope to review", file=sys.stderr)
        return EXIT_NO_CHANGES

    result = {"target": described, "mode": args.mode, "repo": str(repo)}
    result.update(select(rules, files, repo if repo.is_dir() else None, args.mode, _split(args.area), levels))
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
