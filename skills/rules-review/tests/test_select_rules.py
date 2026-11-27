"""Tests for the rules-review rule selection: catalog loading, diff parsing, technology detection and selection."""

from __future__ import annotations

import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

TOOLS = Path(__file__).resolve().parent.parent / "tools"
FIXTURES = Path(__file__).resolve().parent / "fixtures"
TOGGLE = FIXTURES / "toggle-scatter"
DOCS = FIXTURES / "docs-and-python"
sys.path.insert(0, str(TOOLS))

import select_rules  # noqa: E402


def rule_text(rule_id: str, level: str = "design", enforcement: str = "llm", content: str | None = "foo\\(",
              applies: str = "universal", detect: str = "java", area: str = "logging") -> str:
    trigger = f"content:\n  - {content}\n" if content else ""
    return (f"---\nid: {rule_id}\nname: Rule {rule_id}\nlevel: {level}\narea: {area}\nscope: diff\n"
            f"enforcement: {enforcement}\nseverity: minor\napplies_to:\n  - {applies}\ndetect:\n  - {detect}\n"
            f"{trigger}---\n\n## Rule\n\nText.\n")


def write_catalog(root: Path, rules: dict[str, str]) -> Path:
    for rule_id, text in rules.items():
        (root / f"{rule_id}.rule").write_text(text, encoding="utf-8")
    return root


JAVA_DIFF = ("diff --git a/A.java b/A.java\n--- a/A.java\n+++ b/A.java\n@@ -1,1 +1,2 @@\n"
             " class A {\n+  void x() { foo(); }\n")


def run_main(*args: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = select_rules.main(list(args))
    return code, out.getvalue(), err.getvalue()


class ParseDiffTest(unittest.TestCase):
    def test_parse_diff_collectsHunkLinesPerFile(self):
        files = select_rules.parse_diff((TOGGLE / "change.diff").read_text(encoding="utf-8"))
        self.assertEqual(list(files), ["src/main/java/com/example/partner/PartnerSyncService.java"])
        self.assertIn("    public void onBalanceChanged(Context ctx, Member member) {",
                      files["src/main/java/com/example/partner/PartnerSyncService.java"])

    def test_parse_diff_removedSqlCommentInsideHunk_isNotAFileHeader(self):
        text = ("diff --git a/V1__x.sql b/V1__x.sql\n--- a/V1__x.sql\n+++ b/V1__x.sql\n@@ -1,2 +1,1 @@\n"
                "--- old comment\n select 1;\n")
        files = select_rules.parse_diff(text)
        self.assertEqual(files["V1__x.sql"], ["-- old comment", "select 1;"])


class CatalogTest(unittest.TestCase):
    def test_load_catalog_bundledCatalog_isValid(self):
        ids = [rule["id"] for rule in select_rules.load_catalog()]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertIn("ARCH-INT-001", ids)

    def test_load_catalog_invalidRule_reportsEveryError(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_catalog(Path(tmp), {"X-1": rule_text("X-1", level="huge"), "X-2": rule_text("X-9")})
            with self.assertRaises(select_rules.CatalogError) as ctx:
                select_rules.load_catalog(Path(tmp))
        message = str(ctx.exception)
        self.assertIn("level 'huge'", message)
        self.assertIn("file name must be X-9.rule", message)

    def test_load_catalog_invalidRegex_isReported(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_catalog(Path(tmp), {"X-1": rule_text("X-1", content="foo(")})
            with self.assertRaises(select_rules.CatalogError):
                select_rules.load_catalog(Path(tmp))


class DetectTest(unittest.TestCase):
    def test_detect_technologies_readsWholeFileForImports(self):
        files = select_rules.parse_diff((TOGGLE / "change.diff").read_text(encoding="utf-8"))
        languages, frameworks = select_rules.detect_technologies(files, TOGGLE)
        self.assertEqual(languages, ["java"])
        self.assertIn("kafka", frameworks)

    def test_detect_technologies_flywayFromFileName(self):
        _, frameworks = select_rules.detect_technologies({"db/V2_1__add_index.sql": ["create index x"]}, None)
        self.assertEqual(frameworks, ["flyway"])


class SelectTest(unittest.TestCase):
    def setUp(self):
        self.files = select_rules.parse_diff((TOGGLE / "change.diff").read_text(encoding="utf-8"))
        self.rules = select_rules.load_catalog()

    def ids(self, result: dict) -> set[str]:
        return {r["id"] for batch in result["batches"] for r in batch} | {r["id"] for r in result["architecture"]}

    def test_select_full_includesArchitectureRulesTriggeredByDiff(self):
        result = select_rules.select(self.rules, self.files, TOGGLE, "full", set(), set())
        self.assertIn("ARCH-INT-001", {r["id"] for r in result["architecture"]})

    def test_select_quick_excludesArchitectureLevel(self):
        result = select_rules.select(self.rules, self.files, TOGGLE, "quick", set(), set())
        self.assertEqual(result["architecture"], [])

    def test_select_areaFilter_keepsOnlyThatArea(self):
        result = select_rules.select(self.rules, self.files, TOGGLE, "full", {"messaging"}, set())
        self.assertEqual(self.ids(result), {"ARCH-MSG-003"})

    def test_select_languageWithoutPatterns_isReportedUncovered(self):
        files = select_rules.parse_diff((DOCS / "change.diff").read_text(encoding="utf-8"))
        result = select_rules.select(self.rules, files, None, "quick", set(), set())
        self.assertEqual(result["uncovered_languages"], ["python"])
        self.assertEqual(self.ids(result), set())

    def test_select_fileOfNoKnownLanguage_isListedUnclassified(self):
        files = select_rules.parse_diff((DOCS / "change.diff").read_text(encoding="utf-8"))
        result = select_rules.select(self.rules, files, None, "quick", set(), set())
        self.assertEqual(result["unclassified_files"], ["README.md"])

    def test_select_ruleCount_countsChecklistAndArchitectureRules(self):
        result = select_rules.select(self.rules, self.files, TOGGLE, "full", set(), set())
        self.assertEqual(result["rule_count"], len(self.ids(result)))

    def test_select_ruleForOtherTechnology_isNotSelected(self):
        rules = [dict(select_rules.parse_header(rule_text("X-1", applies="angular"), "X-1"),
                      path="X-1.rule", paths=[], related=[], aliases=[], content=["foo\\("], detect=["java"])]
        result = select_rules.select(rules, select_rules.parse_diff(JAVA_DIFF), None, "full", set(), set())
        self.assertEqual(self.ids(result), set())

    def test_select_enforcement_routesLinterAndScriptRulesOutOfChecklist(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_catalog(Path(tmp), {"X-1": rule_text("X-1", enforcement="linter"),
                                      "X-2": rule_text("X-2", enforcement="script"),
                                      "X-3": rule_text("X-3")})
            rules = select_rules.load_catalog(Path(tmp))
        result = select_rules.select(rules, select_rules.parse_diff(JAVA_DIFF), None, "full", set(), set())
        self.assertEqual((result["linter"], result["script"], self.ids(result)), (["X-1"], ["X-2"], {"X-3"}))

    def test_select_ruleWithoutTriggers_firesOnEveryChangeOfItsTechnology(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_catalog(Path(tmp), {"X-1": rule_text("X-1", content=None)})
            rules = select_rules.load_catalog(Path(tmp))
        result = select_rules.select(rules, select_rules.parse_diff(JAVA_DIFF), None, "quick", set(), set())
        self.assertEqual(self.ids(result), {"X-1"})

    def test_select_manyRules_areSplitIntoBatches(self):
        count = select_rules.BATCH_SIZE + 1
        with tempfile.TemporaryDirectory() as tmp:
            write_catalog(Path(tmp), {f"X-{i}": rule_text(f"X-{i}") for i in range(count)})
            rules = select_rules.load_catalog(Path(tmp))
        result = select_rules.select(rules, select_rules.parse_diff(JAVA_DIFF), None, "quick", set(), set())
        self.assertEqual([len(b) for b in result["batches"]], [select_rules.BATCH_SIZE, 1])


class MainTest(unittest.TestCase):
    def git(self, repo: Path, *args: str) -> None:
        subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)

    def make_repo(self, tmp: str) -> Path:
        repo = Path(tmp)
        self.git(repo, "init", "-q", "-b", "main")
        self.git(repo, "config", "user.email", "test@example.com")
        self.git(repo, "config", "user.name", "Test")
        (repo / "A.java").write_text("class A {}\n", encoding="utf-8")
        self.git(repo, "add", ".")
        self.git(repo, "commit", "-q", "-m", "init")
        return repo

    def test_main_cleanRepository_exitsWithNoChanges(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = self.make_repo(tmp)
            code, out, err = run_main("--repo", str(repo))
        self.assertEqual((code, out), (select_rules.EXIT_NO_CHANGES, ""))
        self.assertIn("since main", err)

    def test_main_untrackedFile_isReviewed(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = self.make_repo(tmp)
            (repo / "B.java").write_text("class B { void x() { LOG.warn(\"x\", e); } }\n", encoding="utf-8")
            code, out, _ = run_main("--repo", str(repo))
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["files"], ["B.java"])

    def test_main_notARepositoryWithoutDiffFile_exitsWithUsageError(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, _, err = run_main("--repo", tmp)
        self.assertEqual(code, select_rules.EXIT_USAGE)
        self.assertIn("--diff-file", err)

    def test_main_paths_reviewsWholeFiles(self):
        code, out, _ = run_main("--repo", str(TOGGLE), "--mode", "full", "--paths", "src")
        result = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual(len(result["files"]), 4)


if __name__ == "__main__":
    unittest.main()
