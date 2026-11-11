#!/usr/bin/env python3
"""Run every test suite in the repository: toolkit tests and each skill's own tests.

Toolkit tests live in `tests/`. A skill's tests live in `skills/<name>/tests/` and are never installed.

Usage:
  run_tests.py [-v]

Exit codes: 0 all tests pass, 1 at least one test fails or no tests were found.
"""

from __future__ import annotations

import sys
import unittest

from _common import REPO_ROOT, TESTS_DIR, skill_dirs

EXIT_OK, EXIT_FAILED = 0, 1


def test_dirs() -> list:
    dirs = [REPO_ROOT / TESTS_DIR]
    dirs += [skill / TESTS_DIR for skill in skill_dirs() if (skill / TESTS_DIR).is_dir()]
    return [d for d in dirs if d.is_dir()]


def main(argv: list[str] | None = None) -> int:
    verbose = "-v" in (argv if argv is not None else sys.argv[1:])
    suite = unittest.TestSuite()
    loader = unittest.defaultTestLoader
    for directory in test_dirs():
        suite.addTests(loader.discover(start_dir=str(directory), top_level_dir=str(directory)))
    if suite.countTestCases() == 0:
        print("ERROR: no tests found.", file=sys.stderr)
        return EXIT_FAILED
    result = unittest.TextTestRunner(verbosity=2 if verbose else 1).run(suite)
    return EXIT_OK if result.wasSuccessful() else EXIT_FAILED


if __name__ == "__main__":
    sys.exit(main())
