#!/usr/bin/env python3
"""Prepare the browser measurement snippet for one page.

Usage:
  measure_page.py <url-or-file> --out-dir DIR [--widths 390,768,1366] [--schemes light,dark] [--settle-ms 800]

Writes DIR/measure.js: a Playwright snippet with the target and settings filled in. Run it in the isolated browser
with the Playwright MCP tool `browser_run_code_unsafe` (`filename` = the absolute path printed by this script).
The snippet saves DIR/shot-<width>-<scheme>.png for every combination, DIR/full-<width>-<scheme>.png per width, and
keeps the full JSON in the page; save it with `browser_evaluate` (function `() => window.__designMetrics`,
filename DIR/metrics.json) and run check_metrics.py on it.

A local file path is turned into a file:// URL. Exit codes: 0 success, 2 invalid input.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from urllib.parse import urlsplit

TEMPLATE = Path(__file__).resolve().parent / "measure_snippet.js"
# Phone, tablet and laptop widths: the three layouts most pages switch between.
DEFAULT_WIDTHS = (390, 768, 1366)
DEFAULT_SCHEMES = ("light", "dark")
# Time for web fonts and late layout after the load event; long enough for local pages, short for live sites.
DEFAULT_SETTLE_MS = 800


def target_url(value: str) -> str:
    parts = urlsplit(value)
    if parts.scheme in {"http", "https", "file"}:
        return value
    path = Path(value).expanduser().resolve()
    if not path.is_file():
        raise ValueError(f"not a URL and not an existing file: {value}")
    return path.as_uri()


def parse_list(value: str, cast=str) -> list:
    items = [cast(part.strip()) for part in value.split(",") if part.strip()]
    if not items:
        raise ValueError("empty list")
    return items


def build(target: str, out_dir: Path, widths: list[int], schemes: list[str], settle_ms: int) -> Path:
    for scheme in schemes:
        if scheme not in {"light", "dark"}:
            raise ValueError(f"unknown colour scheme {scheme!r}; use light or dark")
    if any(width < 280 or width > 3840 for width in widths):
        raise ValueError("widths must be between 280 and 3840 px")
    out_dir = out_dir.expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    config = {"url": target_url(target), "outDir": out_dir.as_posix(), "widths": widths,
              "schemes": schemes, "settleMs": settle_ms}
    snippet = TEMPLATE.read_text(encoding="utf-8").replace("/*CONFIG*/", json.dumps(config), 1)
    path = out_dir / "measure.js"
    path.write_text(snippet, encoding="utf-8")
    return path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("target", help="URL or path to an HTML file")
    parser.add_argument("--out-dir", required=True, type=Path, help="folder for the snippet, screenshots and metrics")
    parser.add_argument("--widths", default=",".join(map(str, DEFAULT_WIDTHS)))
    parser.add_argument("--schemes", default=",".join(DEFAULT_SCHEMES))
    parser.add_argument("--settle-ms", type=int, default=DEFAULT_SETTLE_MS)
    args = parser.parse_args()
    try:
        path = build(args.target, args.out_dir, parse_list(args.widths, int), parse_list(args.schemes),
                     args.settle_ms)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(path)
    print(f"next: run it with browser_run_code_unsafe (filename={path}); then save the result with browser_evaluate, "
          f"function () => window.__designMetrics, filename {path.parent / 'metrics.json'}; "
          f"then: check_metrics.py {path.parent / 'metrics.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
