# Preflight check

Reports whether the tools a skill needs are available on this machine. It only checks; it never installs
anything and never changes files.

## Usage

```bash
python3 preflight_check.py --list                       # show the capability catalog
python3 preflight_check.py pdf-read screenshot          # check specific capabilities
python3 preflight_check.py browser --json               # machine-readable output
```

Exit codes: `0` all requested capabilities are present, `1` usage error, `2` at least one is missing.

## Catalog

The catalog is defined in `CAPABILITIES` in `preflight_check.py`. It is the only list of valid ids.
The repository validator checks every id used in a skill's `Requirements` section against it.

To add a capability, add one entry with `all` and `any` checks and a `hint` that tells the user how to
set it up. Checks use only the standard library.

## Using it from a skill

1. List the capability ids in the skill's `Requirements` section, one per row, with the id in backticks.
2. Add `tools/preflight/preflight_check.py` to the skill's `dependencies`.
3. Run the check as the first step of the skill, referring to the installed copy at
   `_shared/tools/preflight/preflight_check.py` inside the skill directory.
4. If anything is missing, follow the [environment preflight](../../rules/environment-preflight.md) rule.
