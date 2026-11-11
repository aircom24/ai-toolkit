"""Tests for the skill-builder scaffold tool. Run: python3 scripts/run_tests.py"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
SCRIPTS = REPO / "scripts"
sys.path.insert(0, str(SCRIPTS))

from validate_structure import validate  # noqa: E402


class ScaffoldTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.copy = self.tmp / "repo"
        shutil.copytree(REPO, self.copy, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        self.scaffold = self.copy / "skills" / "skill-builder" / "tools" / "scaffold_skill.py"

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp)

    def run_scaffold(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(self.scaffold), *args, "--repo", str(self.copy)],
            capture_output=True,
            text=True,
        )

    def test_creates_valid_skeleton(self) -> None:
        result = self.run_scaffold("new-thing", "--description", "Makes a new thing on request.")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        skill_md = self.copy / "skills" / "new-thing" / "SKILL.md"
        self.assertTrue(skill_md.is_file())
        content = skill_md.read_text(encoding="utf-8")
        self.assertIn("name: new-thing", content)
        self.assertIn("requirements-interview.md", content)
        self.assertNotIn("nie podano", content.split("## Steps")[1].split("## Output")[0])
        self.assertEqual(validate(self.copy), [])

    def test_is_deterministic(self) -> None:
        self.run_scaffold("new-thing", "--description", "Makes a new thing on request.")
        first = (self.copy / "skills" / "new-thing" / "SKILL.md").read_text(encoding="utf-8")
        shutil.rmtree(self.copy / "skills" / "new-thing")
        self.run_scaffold("new-thing", "--description", "Makes a new thing on request.")
        second = (self.copy / "skills" / "new-thing" / "SKILL.md").read_text(encoding="utf-8")
        self.assertEqual(first, second)

    def test_existing_skill_is_refused(self) -> None:
        result = self.run_scaffold("example-skill", "--description", "Would overwrite.")
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)

    def test_invalid_name_is_usage_error(self) -> None:
        result = self.run_scaffold("Bad_Name", "--description", "Invalid name.")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertFalse((self.copy / "skills" / "Bad_Name").exists())

    def test_dry_run_writes_nothing(self) -> None:
        result = self.run_scaffold("new-thing", "--description", "Makes a new thing on request.", "--dry-run")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse((self.copy / "skills" / "new-thing").exists())


if __name__ == "__main__":
    unittest.main()
