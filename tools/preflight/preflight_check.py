#!/usr/bin/env python3
"""Report which tools and capabilities are available on this machine. Installs nothing.

Skills list the capabilities they need in their `Requirements` section and run this check
before the interview. The catalog below is the single source of capability ids; the repository
validator reads it too.

Usage:
  preflight_check.py --list
  preflight_check.py <capability> [<capability> ...] [--json]

Exit codes: 0 all requested capabilities present, 1 usage error (unknown id or none given),
2 at least one capability missing.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import sys

# Each capability: "all" items must all be present; if "any" is given, at least one must be present.
# Item kinds: ("bin", name) executable on PATH, ("module", name) importable Python module,
# ("env", [names]) at least one environment variable set, ("platform", prefix) sys.platform prefix.
CAPABILITIES: dict[str, dict] = {
    "pdf-read": {
        "all": [],
        "any": [("bin", "pdftotext"), ("module", "pypdf"), ("module", "fitz")],
        "hint": "install poppler (macOS: brew install poppler) or the Python package pypdf (pip install pypdf)",
    },
    "pdf-write": {
        "all": [("bin", "pandoc"), ("bin", "pdflatex")],
        "any": [],
        "hint": "macOS: brew install pandoc and brew install --cask basictex",
    },
    "screenshot": {
        "all": [],
        "any": [("bin", "screencapture"), ("bin", "import"), ("bin", "scrot"), ("bin", "gnome-screenshot")],
        "hint": "macOS: screencapture is built in; Linux: install scrot or ImageMagick",
    },
    "display": {
        "all": [],
        "any": [("platform", "darwin"), ("env", ["DISPLAY", "WAYLAND_DISPLAY"])],
        "hint": "a graphical session is needed to show windows; on Linux start it or set DISPLAY",
    },
    "browser": {
        "all": [],
        "any": [("bin", "open"), ("bin", "xdg-open")],
        "hint": "no command to open a browser was found; set up a default browser",
    },
    "android-emulator": {
        "all": [("bin", "adb")],
        "any": [],
        "hint": "install Android platform-tools and add adb to PATH; an emulator must be created in Android Studio",
    },
    "ios-simulator": {
        "all": [("bin", "xcrun")],
        "any": [],
        "hint": "install Xcode and its command line tools (xcode-select --install); macOS only",
    },
}


def check_item(kind: str, value) -> bool:
    if kind == "bin":
        return shutil.which(value) is not None
    if kind == "module":
        return importlib.util.find_spec(value) is not None
    if kind == "env":
        return any(os.environ.get(name) for name in value)
    if kind == "platform":
        return sys.platform.startswith(value)
    raise ValueError(f"unknown check kind: {kind}")


def evaluate(capability: str) -> dict:
    spec = CAPABILITIES[capability]
    present = all(check_item(kind, value) for kind, value in spec["all"])
    if spec["any"]:
        present = present and any(check_item(kind, value) for kind, value in spec["any"])
    return {"capability": capability, "present": present, "hint": spec["hint"]}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check tools and capabilities needed by a skill.")
    parser.add_argument("capabilities", nargs="*", help="capability ids to check")
    parser.add_argument("--list", action="store_true", help="print the capability catalog")
    parser.add_argument("--json", action="store_true", help="print results as JSON")
    args = parser.parse_args(argv)

    if args.list:
        for name, spec in CAPABILITIES.items():
            print(f"{name:<18} {spec['hint']}")
        return 0

    if not args.capabilities:
        print("ERROR: give at least one capability id, or --list.", file=sys.stderr)
        return 1
    unknown = [name for name in args.capabilities if name not in CAPABILITIES]
    if unknown:
        print(f"ERROR: unknown capability: {', '.join(unknown)}. Use --list to see the catalog.", file=sys.stderr)
        return 1

    results = [evaluate(name) for name in args.capabilities]
    if args.json:
        print(json.dumps(results, indent=2))
    else:
        for result in results:
            if result["present"]:
                print(f"OK       {result['capability']}")
            else:
                print(f"MISSING  {result['capability']}: {result['hint']}")
    return 0 if all(result["present"] for result in results) else 2


if __name__ == "__main__":
    sys.exit(main())
