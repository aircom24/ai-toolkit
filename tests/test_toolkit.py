"""Tests for the ai-toolkit validator and installer. Run: python3 -m unittest discover -s tests -v"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SCRIPTS = REPO / "scripts"
sys.path.insert(0, str(SCRIPTS))

from validate_structure import validate  # noqa: E402
from _common import split_command  # noqa: E402


def run_script(script: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPTS / script), *args],
        capture_output=True,
        text=True,
    )


class ValidatorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.copy = self.tmp / "repo"
        shutil.copytree(REPO, self.copy, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        self.skill_md = self.copy / "skills" / "example-skill" / "SKILL.md"

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp)

    def test_repository_is_valid(self) -> None:
        self.assertEqual(validate(REPO), [])

    def test_missing_description_is_reported(self) -> None:
        self.skill_md.write_text(self.skill_md.read_text(encoding="utf-8").replace("description:", "summary:", 1), encoding="utf-8")
        errors = validate(self.copy)
        self.assertTrue(any("missing field 'description'" in error for error in errors), errors)

    def test_missing_requirements_section_is_reported(self) -> None:
        text = self.skill_md.read_text(encoding="utf-8")
        self.skill_md.write_text(text.replace("## Requirements", "## Needs", 1), encoding="utf-8")
        errors = validate(self.copy)
        self.assertTrue(any("missing '## Requirements' section" in error for error in errors), errors)

    def test_unknown_capability_is_reported(self) -> None:
        text = self.skill_md.read_text(encoding="utf-8")
        self.skill_md.write_text(text.replace("None. The skill writes", "| `no-such-tool` | x |\n\nNone. The skill writes", 1), encoding="utf-8")
        errors = validate(self.copy)
        self.assertTrue(any("unknown capability 'no-such-tool'" in error for error in errors), errors)

    def test_link_outside_skill_is_reported(self) -> None:
        self.skill_md.write_text(self.skill_md.read_text(encoding="utf-8") + "\n[bad](../../README.md)\n", encoding="utf-8")
        errors = validate(self.copy)
        self.assertTrue(any("outside the skill directory" in error for error in errors), errors)

    def test_undeclared_shared_link_is_reported(self) -> None:
        self.skill_md.write_text(self.skill_md.read_text(encoding="utf-8") + "\n[x](_shared/rules/missing.md)\n", encoding="utf-8")
        errors = validate(self.copy)
        self.assertTrue(any("not declared in the skill's dependencies" in error for error in errors), errors)

    def errors_after(self, old: str, new: str) -> list[str]:
        text = self.skill_md.read_text(encoding="utf-8")
        self.assertIn(old, text)
        self.skill_md.write_text(text.replace(old, new, 1), encoding="utf-8")
        return validate(self.copy)

    def test_frontmatter_limits_are_reported(self) -> None:
        errors = self.errors_after("description:", "description: I can help. " + "x" * 1030 + " <b>")
        self.assertTrue(any("the limit is 1024" in e for e in errors), errors)
        self.assertTrue(any("description must not contain XML tags" in e for e in errors), errors)
        self.assertTrue(any("third person" in e for e in errors), errors)

    def test_reserved_word_in_name_is_reported(self) -> None:
        skill = self.copy / "skills" / "claude-helper"
        shutil.copytree(self.copy / "skills" / "example-skill", skill)
        md = skill / "SKILL.md"
        md.write_text(md.read_text(encoding="utf-8").replace("name: example-skill", "name: claude-helper", 1),
                      encoding="utf-8")
        errors = validate(self.copy)
        self.assertTrue(any("reserved word 'claude'" in e for e in errors), errors)

    def test_long_body_is_reported(self) -> None:
        self.skill_md.write_text(self.skill_md.read_text(encoding="utf-8") + "\nline\n" * 520, encoding="utf-8")
        errors = validate(self.copy)
        self.assertTrue(any("keep it under 500" in e for e in errors), errors)

    def test_detail_files_must_be_linked_shallow_and_indexed(self) -> None:
        refs = self.skill_md.parent / "references"
        refs.mkdir()
        (refs / "deep.md").write_text("# Deep\n", encoding="utf-8")
        (refs / "long.md").write_text("# Long\n\n[deep](deep.md)\n" + "text\n" * 120, encoding="utf-8")
        self.skill_md.write_text(self.skill_md.read_text(encoding="utf-8") + "\n[long](references/long.md)\n",
                                 encoding="utf-8")
        errors = validate(self.copy)
        self.assertTrue(any("deep.md: not linked from SKILL.md" in e for e in errors), errors)
        self.assertTrue(any("long.md: over 100 lines without a 'Contents'" in e for e in errors), errors)
        self.assertTrue(any("long.md: links to deep.md" in e for e in errors), errors)

    def test_evals_need_three_complete_scenarios(self) -> None:
        tests = self.skill_md.parent / "tests"
        tests.mkdir(exist_ok=True)
        (tests / "evals.json").write_text('[{"query": "q", "expected_behavior": ["x"]}]', encoding="utf-8")
        errors = validate(self.copy)
        self.assertTrue(any("needs at least 3 scenarios" in e for e in errors), errors)


class PreflightTests(unittest.TestCase):
    PREFLIGHT = REPO / "tools" / "preflight" / "preflight_check.py"

    def run_preflight(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(self.PREFLIGHT), *args], capture_output=True, text=True)

    def test_list_shows_catalog(self) -> None:
        result = self.run_preflight("--list")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("pdf-read", result.stdout)
        self.assertIn("screenshot", result.stdout)

    def test_unknown_capability_is_usage_error(self) -> None:
        result = self.run_preflight("no-such-tool")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)

    def test_no_arguments_is_usage_error(self) -> None:
        self.assertEqual(self.run_preflight().returncode, 1)

    def test_known_capability_reports_ok_or_missing(self) -> None:
        result = self.run_preflight("pdf-read")
        self.assertIn(result.returncode, (0, 2), result.stdout + result.stderr)
        self.assertTrue(result.stdout.startswith(("OK", "MISSING")), result.stdout)


class InstallerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.target = self.tmp / "skills"
        self.skill = self.target / "example-skill"

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp)

    def install(self, *args: str) -> subprocess.CompletedProcess:
        return run_script("install_skills.py", "--target", str(self.target), *args)

    def uninstall(self, *args: str) -> subprocess.CompletedProcess:
        return run_script("uninstall_skills.py", "--target", str(self.target), *args)

    def test_install_creates_self_contained_skill(self) -> None:
        result = self.install("example-skill", "--yes")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue((self.skill / "SKILL.md").is_file())
        self.assertTrue((self.skill / "_shared" / "rules" / "accuracy.md").is_file())
        self.assertTrue((self.skill / "_shared" / "templates" / "document-template.md").is_file())
        self.assertTrue((self.skill / ".ai-toolkit-manifest.json").is_file())

    def test_install_leaves_out_skill_tests(self) -> None:
        result = self.install("recipe-generator", "--yes")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        installed = self.target / "recipe-generator"
        self.assertTrue((installed / "tools" / "render_card.py").is_file())
        self.assertFalse((installed / "tests").exists())

    def test_dry_run_changes_nothing(self) -> None:
        result = self.install("example-skill", "--dry-run")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(self.target.exists())

    def test_reinstall_is_up_to_date(self) -> None:
        self.assertEqual(self.install("example-skill", "--yes").returncode, 0)
        result = self.install("example-skill", "--yes")
        self.assertEqual(result.returncode, 0)
        self.assertIn("[up-to-date]", result.stdout)

    def test_local_change_is_conflict_and_force_keeps_backup(self) -> None:
        self.assertEqual(self.install("example-skill", "--yes").returncode, 0)
        (self.skill / "SKILL.md").write_text((self.skill / "SKILL.md").read_text(encoding="utf-8") + "\nmy note\n", encoding="utf-8")

        conflict = self.install("example-skill", "--yes")
        self.assertEqual(conflict.returncode, 2, conflict.stdout + conflict.stderr)
        self.assertIn("local changes", conflict.stdout)
        self.assertIn("my note", (self.skill / "SKILL.md").read_text(encoding="utf-8"))

        forced = self.install("example-skill", "--yes", "--force")
        self.assertEqual(forced.returncode, 0, forced.stdout + forced.stderr)
        self.assertNotIn("my note", (self.skill / "SKILL.md").read_text(encoding="utf-8"))
        backups = list((self.target.parent / "ai-toolkit-backups").glob("example-skill-*"))
        self.assertEqual(len(backups), 1)
        self.assertIn("my note", (backups[0] / "SKILL.md").read_text(encoding="utf-8"))

    def test_unmanaged_directory_is_refused(self) -> None:
        self.skill.mkdir(parents=True)
        (self.skill / "SKILL.md").write_text("user's own skill\n", encoding="utf-8")
        result = self.install("example-skill", "--yes")
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertEqual((self.skill / "SKILL.md").read_text(encoding="utf-8"), "user's own skill\n")

    def test_uninstall_removes_only_managed_skill(self) -> None:
        self.assertEqual(self.install("example-skill", "--yes").returncode, 0)
        self.assertEqual(self.uninstall("example-skill", "--yes").returncode, 0)
        self.assertFalse(self.skill.exists())

    def test_uninstall_refuses_unmanaged_directory(self) -> None:
        self.skill.mkdir(parents=True)
        (self.skill / "SKILL.md").write_text("user's own skill\n", encoding="utf-8")
        result = self.uninstall("example-skill", "--yes")
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertTrue(self.skill.exists())

    def test_non_interactive_install_without_yes_is_cancelled(self) -> None:
        result = self.install("example-skill")
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertFalse(self.skill.exists())


class CommandValidatorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.copy = self.tmp / "repo"
        shutil.copytree(REPO, self.copy, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        self.command = self.copy / "commands" / "jira-comment.md"

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp)

    def test_repository_commands_are_valid(self) -> None:
        self.assertEqual(validate(REPO), [])

    def test_dependencies_in_command_are_reported(self) -> None:
        text = self.command.read_text(encoding="utf-8")
        self.command.write_text(text.replace("\nargument-hint:", "\ndependencies:\n  - rules/accuracy.md\nargument-hint:", 1), encoding="utf-8")
        errors = validate(self.copy)
        self.assertTrue(any("must not declare dependencies" in error for error in errors), errors)

    def test_relative_link_in_command_is_reported(self) -> None:
        self.command.write_text(self.command.read_text(encoding="utf-8") + "\nSee [rules](../rules/accuracy.md).\n", encoding="utf-8")
        errors = validate(self.copy)
        self.assertTrue(any("command links must be absolute URLs" in error for error in errors), errors)


class CommandInstallerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.target = self.tmp / "commands"
        self.installed = self.target / "jira-comment.md"
        self.source = REPO / "commands" / "jira-comment.md"

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp)

    def install(self, *args: str) -> subprocess.CompletedProcess:
        return run_script("install_commands.py", "--target", str(self.target), *args)

    def uninstall(self, *args: str) -> subprocess.CompletedProcess:
        return run_script("uninstall_commands.py", "--target", str(self.target), *args)

    def test_install_strips_toolkit_keys_and_keeps_body(self) -> None:
        result = self.install("jira-comment", "--yes")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        installed = self.installed.read_text(encoding="utf-8")
        front, body = split_command(installed)
        self.assertFalse(any(line.startswith(("name:", "version:")) for line in front), front)
        self.assertIn("description: Formats the session findings", "".join(front))
        self.assertIn("argument-hint: [what to summarize]", "".join(front))
        self.assertEqual(body, split_command(self.source.read_text(encoding="utf-8"))[1])
        self.assertIn("$ARGUMENTS", installed)

    def test_install_all_installs_every_command(self) -> None:
        result = self.install("--all", "--yes")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(self.installed.is_file())
        self.assertTrue((self.target / "gitlab-comment.md").is_file())
        self.assertTrue((self.target / ".ai-toolkit-commands-manifest.json").is_file())

    def test_dry_run_changes_nothing(self) -> None:
        result = self.install("jira-comment", "--dry-run")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("[install] jira-comment", result.stdout)
        self.assertFalse(self.target.exists())

    def test_reinstall_is_up_to_date(self) -> None:
        self.assertEqual(self.install("jira-comment", "--yes").returncode, 0)
        result = self.install("jira-comment", "--yes")
        self.assertEqual(result.returncode, 0)
        self.assertIn("[up-to-date]", result.stdout)

    def test_local_edit_is_conflict_and_force_keeps_backup(self) -> None:
        self.assertEqual(self.install("jira-comment", "--yes").returncode, 0)
        self.installed.write_text(self.installed.read_text(encoding="utf-8") + "\nmy note\n", encoding="utf-8")

        conflict = self.install("jira-comment", "--yes")
        self.assertEqual(conflict.returncode, 2, conflict.stdout + conflict.stderr)
        self.assertIn("changed since installation", conflict.stdout)
        self.assertIn("my note", self.installed.read_text(encoding="utf-8"))

        forced = self.install("jira-comment", "--yes", "--force")
        self.assertEqual(forced.returncode, 0, forced.stdout + forced.stderr)
        self.assertNotIn("my note", self.installed.read_text(encoding="utf-8"))
        backups = list((self.tmp / "ai-toolkit-backups").glob("jira-comment-*"))
        self.assertEqual(len(backups), 1)
        self.assertIn("my note", backups[0].read_text(encoding="utf-8"))

    def test_unmanaged_file_is_refused(self) -> None:
        self.target.mkdir(parents=True)
        self.installed.write_text("user's own command\n", encoding="utf-8")
        result = self.install("jira-comment", "--yes")
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertEqual(self.installed.read_text(encoding="utf-8"), "user's own command\n")

    def test_uninstall_removes_only_managed_command(self) -> None:
        self.assertEqual(self.install("jira-comment", "--yes").returncode, 0)
        self.assertEqual(self.uninstall("jira-comment", "--yes").returncode, 0)
        self.assertFalse(self.installed.exists())
        manifest = (self.target / ".ai-toolkit-commands-manifest.json").read_text(encoding="utf-8")
        self.assertNotIn("jira-comment", manifest)

    def test_uninstall_refuses_unmanaged_file(self) -> None:
        self.target.mkdir(parents=True)
        self.installed.write_text("user's own command\n", encoding="utf-8")
        result = self.uninstall("jira-comment", "--yes")
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertTrue(self.installed.exists())

    def test_non_interactive_install_without_yes_is_cancelled(self) -> None:
        result = self.install("jira-comment")
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertFalse(self.installed.exists())


if __name__ == "__main__":
    unittest.main()
