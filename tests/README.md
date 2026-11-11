# Tests

Tests for the toolkit's own scripts and structure: validator, skill and command installers, and preflight.

Tests for a skill live in that skill, in `skills/<name>/tests/`. They are never installed.

## Layout

```text
tests/
├── README.md               # this file
├── test_toolkit.py         # unittest suite for validator, installer and preflight
└── fixtures/               # toolkit test inputs, versioned

skills/<name>/tests/        # tests of one skill, not installed
├── test_<topic>.py
└── fixtures/               # that skill's sample inputs and expected outputs
```

## Running the tests

From the repository root, one command runs the toolkit tests and every skill's tests:

```bash
python3 scripts/validate_structure.py
python3 scripts/run_tests.py
```

The installer tests always use a temporary `--target` directory. They never touch `~/.claude/skills` or `~/.claude/commands`.

## Adding tests

- Toolkit scripts: add tests to `test_toolkit.py`, or create a new `test_<topic>.py` file here.
- A skill's tests: create `skills/<name>/tests/test_<topic>.py`. Load the skill's tools by path from `tests/`
  relative to the test file, for example `Path(__file__).resolve().parent.parent / "tools" / "<tool>.py"`.
- Build broken repositories in a temporary copy (see `ValidatorTests`) instead of committing broken
  components.
- Put sample inputs and expected results for a skill in `skills/<name>/tests/fixtures/`. Keep them small.

## Test data and Git

Fixtures are versioned because they are source material for tests. Generated results are never stored
in the repository; see the Git section of the main [README](../README.md#git-workflow).

## Principles

- Each test checks one behavior and states the expected exit code or result.
- Tests must be deterministic: no network access, no dependency on the user's home directory.
