#!/usr/bin/env python3
"""Build the claude.ai dashboard page from dashboard.html and remember where it is published.

Usage:
  build_page.py --out PAGE.html            writes the page; prints PAGE=, HASH=, URL= (stored URL or '-'),
                                           and PUBLISH=yes when the stored page is missing or older than this build
  build_page.py --remember URL --hash H    stores the published page's URL and build hash in the settings file

The page is dashboard.html in relay mode (window.FARM_RELAY): it reads the run from the artifact database
document runs/current, which Claude Code fills from relay.py snapshots, and saves the phrase typed on it to
commands/next. The document skeleton is removed, because the Artifact tool adds its own.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

from server import SETTINGS, dashboard_page, load_settings

DASHBOARD = Path(__file__).with_name("dashboard.html")


def build() -> str:
    page = dashboard_page()
    page = re.sub(r"<!DOCTYPE html>\s*<html[^>]*>\s*<head>\s*", "", page)
    page = re.sub(r'<meta charset="UTF-8" />\s*<meta name="viewport"[^>]*>\s*', "", page)
    page = page.replace("<title>DealHunter Farm</title>", "<title>DealHunter Live</title>", 1)
    page = page.replace("</head>\n<body>\n", "").replace("</body>\n</html>\n", "")
    page = page.replace("<script>\n(function () {", "<script>window.FARM_RELAY = true;</script>\n<script>\n(function () {", 1)
    if "<html" in page or "FARM_RELAY = true" not in page:
        raise SystemExit("dashboard.html changed shape; update build_page.py")
    return page


def save_settings(data: dict) -> None:
    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--remember")
    parser.add_argument("--hash")
    args = parser.parse_args()
    settings = load_settings()
    if args.remember:
        settings.update(dashboard_url=args.remember, dashboard_hash=args.hash or "")
        save_settings(settings)
        print(f"URL={args.remember}")
        return 0
    if not args.out:
        parser.error("--out or --remember is required")
    page = build()
    digest = hashlib.sha256(page.encode("utf-8")).hexdigest()[:16]
    args.out.write_text(page, encoding="utf-8")
    url = settings.get("dashboard_url") or "-"
    stale = url == "-" or settings.get("dashboard_hash") != digest
    print(f"PAGE={args.out}\nHASH={digest}\nURL={url}\nPUBLISH={'yes' if stale else 'no'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
