#!/usr/bin/env python3
"""Python side of the browser worker: starts Chrome through browser_worker.mjs and talks JSON lines to it.

Usage (manual checks, one step at a time):
  browser.py search "odżywka białkowa WPC 2kg" [--headless]   Google Shopping cards with shop links
  browser.py page https://shop.pl/produkt [--headless]          page text, JSON-LD and meta of one product page

Needs Node.js and Google Chrome. `playwright-core` is found, in order, in $PRICE_RESEARCH_NODE_PATH,
~/.claude/price-research/node/node_modules, or the newest npx cache that holds it (the Playwright MCP server
installs one). Chrome keeps its own profile in ~/.claude/price-research/chrome-profile, so cookie choices and
solved CAPTCHAs survive between runs.
"""

from __future__ import annotations

import itertools
import json
import os
import shutil
import subprocess
import sys
import threading
from concurrent.futures import Future
from pathlib import Path

HOME = Path.home() / ".claude" / "price-research"
PROFILE = HOME / "chrome-profile"
WORKER = Path(__file__).with_name("browser_worker.mjs")


class BrowserError(RuntimeError):
    pass


def find_node_path() -> str:
    candidates = []
    if os.environ.get("PRICE_RESEARCH_NODE_PATH"):
        candidates.append(Path(os.environ["PRICE_RESEARCH_NODE_PATH"]))
    candidates.append(HOME / "node" / "node_modules")
    npx = Path.home() / ".npm" / "_npx"
    if npx.is_dir():
        found = [d / "node_modules" for d in npx.iterdir() if (d / "node_modules" / "playwright-core").is_dir()]
        candidates += sorted(found, key=lambda d: (d / "playwright-core").stat().st_mtime, reverse=True)
    for directory in candidates:
        if (directory / "playwright-core" / "package.json").is_file():
            return str(directory)
    raise BrowserError("playwright-core not found; install it once with "
                       f"`npm install --prefix {HOME / 'node'} playwright-core`")


class Browser:
    """One Chrome for one run. Calls are thread-safe and may run in parallel (one tab each)."""

    def __init__(self, headless: bool = False, profile: Path = PROFILE, minimized: bool = False):
        if not shutil.which("node"):
            raise BrowserError("Node.js is not installed")
        profile.mkdir(parents=True, exist_ok=True)
        env = dict(os.environ, NODE_PATH=find_node_path())
        args = ["node", str(WORKER), str(profile)] + (["--headless"] if headless else []) + \
            (["--minimized"] if minimized else [])
        self.proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     text=True, env=env, bufsize=1)
        self.ids = itertools.count(1)
        self.pending: dict[int, Future] = {}
        self.lock = threading.Lock()
        self.ready = Future()
        threading.Thread(target=self._read, daemon=True).start()
        try:
            self.ready.result(timeout=60)
        except Exception as error:
            raise BrowserError(f"Chrome did not start: {error}; {self.proc.stderr.read()[-500:]}") from error

    def _read(self) -> None:
        for line in self.proc.stdout:
            try:
                message = json.loads(line)
            except json.JSONDecodeError:
                continue
            if message.get("ready"):
                self.ready.set_result(True)
                continue
            with self.lock:
                future = self.pending.pop(message.get("id"), None)
            if future:
                future.set_result(message)
        error = BrowserError("browser worker exited")
        if not self.ready.done():
            self.ready.set_exception(error)
        with self.lock:
            for future in self.pending.values():
                future.set_exception(error)
            self.pending.clear()

    def call(self, cmd: str, timeout: float = 120, **params) -> dict:
        request_id = next(self.ids)
        future: Future = Future()
        with self.lock:
            self.pending[request_id] = future
            self.proc.stdin.write(json.dumps({"id": request_id, "cmd": cmd, **params}) + "\n")
            self.proc.stdin.flush()
        reply = future.result(timeout=timeout)
        if not reply.get("ok"):
            raise BrowserError(reply.get("error", "unknown browser error"))
        return reply

    def search(self, query: str, **params) -> dict:
        return self.call("search", query=query, **params)

    def web(self, query: str, **params) -> dict:
        return self.call("web", query=query, **params)

    def page(self, url: str, **params) -> dict:
        return self.call("page", url=url, **params)

    def show(self, url: str) -> dict:
        """Opens the URL in a tab brought to the front; the reply's `tab` keeps it open for check() and release()."""
        return self.call("show", url=url)

    def check(self, tab: int) -> dict:
        """Whether the shown tab still has a CAPTCHA on screen, without reloading it."""
        return self.call("check", tab=tab, timeout=30)

    def release(self, tab: int) -> None:
        try:
            self.call("release", tab=tab, timeout=30)
        except Exception:
            pass

    def close(self) -> None:
        try:
            self.call("close", timeout=15)
        except Exception:
            pass
        try:
            self.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.proc.kill()


def main() -> int:
    if len(sys.argv) < 3 or sys.argv[1] not in ("search", "page"):
        print(__doc__)
        return 2
    browser = Browser(headless="--headless" in sys.argv)
    try:
        if sys.argv[1] == "search":
            reply = browser.search(sys.argv[2])
            if reply.get("captcha"):
                print(f"CAPTCHA: {reply['url']}")
                return 1
            print(f"{len(reply['cards'])} ofert z {reply['seen_cards']} kart · {reply['kb']:.0f} KB")
            for card in reply["cards"]:
                print(f"  {card['price'] or '—':>12}  {card['shop']:<24} {card['title'][:70]}")
                print(f"  {'':>12}  {card['url'][:110]}")
        else:
            reply = browser.page(sys.argv[2])
            if reply.get("captcha"):
                print(f"CAPTCHA: {reply['url']}")
                return 1
            print(json.dumps({k: reply[k] for k in ("url", "title", "h1", "kb", "meta")}, ensure_ascii=False, indent=2))
            print(f"JSON-LD: {len(reply['ld'])} · text: {len(reply['text'])} znaków")
    finally:
        browser.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
