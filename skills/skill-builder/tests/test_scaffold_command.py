"""Tests for the skill-builder command scaffold tool. Run: python3 scripts/run_tests.py"""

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


class CommandScaffoldTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.copy = self.tmp / "repo"
        shutil.copytree(REPO, self.copy, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        self.scaffold = self.copy / "skills" / "skill-builder" / "tools" / "scaffold_command.py"

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp)

    def run_scaffold(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(self.scaffold), *args, "--repo", str(self.copy)],
            capture_output=True,
            text=True,
        )

    def test_creates_valid_command_skeleton(self) -> None:
        result = self.run_scaffold("new-thing", "--description", "Makes a new thing on request.")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        command_md = self.copy / "commands" / "new-thing.md"
        self.assertTrue(command_md.is_file())
        content = command_md.read_text(encoding="utf-8")
        self.assertIn("name: new-thing", content)
        self.assertIn("$ARGUMENTS", content)
        self.assertNotIn("dependencies", content)
        self.assertEqual(validate(self.copy), [])

    def test_is_deterministic(self) -> None:
        self.run_scaffold("new-thing", "--description", "Makes a new thing on request.")
        first = (self.copy / "commands" / "new-thing.md").read_text(encoding="utf-8")
        (self.copy / "commands" / "new-thing.md").unlink()
        self.run_scaffold("new-thing", "--description", "Makes a new thing on request.")
        second = (self.copy / "commands" / "new-thing.md").read_text(encoding="utf-8")
        self.assertEqual(first, second)

    def test_existing_command_is_refused(self) -> None:
        result = self.run_scaffold("jira-comment", "--description", "Would overwrite.")
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)

    def test_invalid_name_is_usage_error(self) -> None:
        result = self.run_scaffold("Bad_Name", "--description", "Invalid name.")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertFalse((self.copy / "commands" / "Bad_Name.md").exists())

    def test_dry_run_writes_nothing(self) -> None:
        result = self.run_scaffold("new-thing", "--description", "Makes a new thing on request.", "--dry-run")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse((self.copy / "commands" / "new-thing.md").exists())


if __name__ == "__main__":
    unittest.main()
