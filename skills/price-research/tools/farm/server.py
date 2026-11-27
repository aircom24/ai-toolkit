#!/usr/bin/env python3
"""Local server of the price-research agent farm: dashboard, live events and commands.

Usage:
  server.py [--port 8765] [--open] [--source sample] [--domain-limit 15] [--pace 0.6] [--db PATH]
  server.py --once "odżywka białkowa WPC 2kg" [--memberships allegro-smart] [--captcha skip|resolve] [--json]

Server mode serves the dashboard on http://127.0.0.1:<port>/ and waits for a phrase from it.
  GET  /                 dashboard
  GET  /api/events       Server-Sent Events: the current run's history, then every new event
  GET  /api/state        the last event (or {"state": "awaiting_command"})
  POST /api/search       {"phrase", "domain_limit"?, "memberships"?: [..]} starts a run (replaces a running one)
  POST /api/captcha      {"decision": "resolve"|"skip"} answers a CAPTCHA_WAIT
  POST /api/stop         cancels the running run

--once runs one search headless and prints the result (the skill reports it to the user).

Settings the user gives once live in ~/.claude/price-research/settings.json (PRICE_RESEARCH_SETTINGS
overrides the path), e.g. {"memberships": ["allegro-smart"], "domain_limit": 15, "extractors": 3,
"analysts": 2}. Extractors open shops in parallel (up to 6), analysts price them in parallel (up to 3). Command-line options
and the fields of a /api/search request override them.
Only the Python standard library is used. Exit codes: 0 success, 2 invalid input.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from agents import Run  # noqa: E402
from sources import SampleSource  # noqa: E402
from store import DEFAULT_DB, Store  # noqa: E402

DASHBOARD = Path(__file__).with_name("dashboard.html")
SHOW_BROWSER = False   # --show-browser: Chrome's window is not minimized


def google_shopping():
    from live import GoogleShoppingSource
    return GoogleShoppingSource(minimized=not SHOW_BROWSER)


SOURCES = {"sample": SampleSource, "google-shopping": google_shopping}
KEEPALIVE_SECONDS = 15
SETTINGS = Path(os.environ.get("PRICE_RESEARCH_SETTINGS",
                               Path.home() / ".claude" / "price-research" / "settings.json"))


# The brain's portrait: the user's own picture, kept next to the settings (never in the repository). When it is there,
# the dashboard shows it framed under the brain's name instead of the brain in a jar.
AVATAR_NAME = "brain.jpg"
AVATAR_MAX_BYTES = 400_000


def dashboard_page(avatar: Path | None = None) -> str:
    """dashboard.html with the brain's portrait inlined as a data URL when the user has one."""
    page = DASHBOARD.read_text(encoding="utf-8")
    avatar = avatar or SETTINGS.parent / AVATAR_NAME
    try:
        data = avatar.read_bytes()
    except OSError:
        return page
    if not data or len(data) > AVATAR_MAX_BYTES:
        return page
    kind = "png" if data[:8] == b"\x89PNG\r\n\x1a\n" else "jpeg"
    image = f'<img class="avatar" alt="" src="data:image/{kind};base64,{base64.b64encode(data).decode("ascii")}">'
    return page.replace("<!--AVATAR-->", image, 1).replace('<div class="core" id="core">',
                                                          '<div class="core has-avatar" id="core">', 1)


def load_settings(path: Path = SETTINGS) -> dict:
    """Memberships and the shop limit the user set once; {} when the file is missing."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, json.JSONDecodeError) as error:
        sys.exit(f"invalid settings file {path}: {error}")
    if not isinstance(data, dict):
        sys.exit(f"invalid settings file {path}: expected a JSON object")
    memberships = data.get("memberships", [])
    if not isinstance(memberships, list) or not all(isinstance(m, str) for m in memberships):
        sys.exit(f"invalid settings file {path}: memberships must be a list of names")
    return data


class Farm:
    """Holds the current run, its event history and the connected dashboards."""

    def __init__(self, store: Store, source_name: str, domain_limit: int, pace: float, memberships=(),
                 extractors: int = 3, analysts: int = 2):
        self.store = store
        self.extractors = extractors
        self.analysts = analysts
        self.memberships = list(memberships)
        self.source_name = source_name
        self.domain_limit = domain_limit
        self.pace = pace
        self.lock = threading.Lock()
        self.run: Run | None = None
        self.thread: threading.Thread | None = None
        self.history: list[dict] = []
        self.clients: list[queue.Queue] = []

    def emit(self, event: dict) -> None:
        with self.lock:
            if self.run is None or event["run_id"] != self.run.run_id:
                return  # a cancelled run's last words
            self.history.append(event)
            clients = list(self.clients)
        for client in clients:
            client.put(event)

    def start(self, phrase: str, domain_limit: int | None = None, memberships=None, command_id: str = "") -> Run:
        memberships = self.memberships if memberships is None else memberships
        if self.run:  # one Chrome profile: let the previous run close its browser first
            self.run.cancel()
            if self.thread:
                self.thread.join(30)
        with self.lock:
            previous = self.run
            run = Run(phrase, source=SOURCES[self.source_name](), store=self.store, emit=self.emit,
                      domain_limit=domain_limit or self.domain_limit, memberships=memberships, pace=self.pace,
                      command_id=command_id, extractors=self.extractors, analysts=self.analysts)
            self.run = run
            self.history = []
        if previous:
            previous.cancel()
        self.thread = threading.Thread(target=run.run, name=f"run-{run.run_id}", daemon=True)
        self.thread.start()
        return run

    def subscribe(self) -> tuple[queue.Queue, list[dict]]:
        client: queue.Queue = queue.Queue()
        with self.lock:
            self.clients.append(client)
            return client, list(self.history)

    def unsubscribe(self, client: queue.Queue) -> None:
        with self.lock:
            if client in self.clients:
                self.clients.remove(client)


def make_handler(farm: Farm):
    class Handler(BaseHTTPRequestHandler):
        server_version = "PriceResearchFarm/1"

        def log_message(self, fmt, *args):  # keep the terminal quiet
            pass

        def send_json(self, status: int, body: dict) -> None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def read_json(self) -> dict:
            length = int(self.headers.get("Content-Length") or 0)
            try:
                body = json.loads(self.rfile.read(length) or b"{}")
            except json.JSONDecodeError:
                return {}
            return body if isinstance(body, dict) else {}

        def do_GET(self):
            if self.path in ("/", "/index.html"):
                data = dashboard_page().encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            elif self.path == "/api/state":
                with farm.lock:
                    last = farm.history[-1] if farm.history else {"state": "awaiting_command"}
                self.send_json(200, last)
            elif self.path == "/api/events":
                self.stream()
            else:
                self.send_json(404, {"error": "not found"})

        def stream(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            client, history = farm.subscribe()
            try:
                self.wfile.write(b"retry: 2000\n\n")
                for event in history:
                    self.write_event(event)
                while True:
                    try:
                        self.write_event(client.get(timeout=KEEPALIVE_SECONDS))
                    except queue.Empty:
                        self.wfile.write(b": keep-alive\n\n")
                        self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass
            finally:
                farm.unsubscribe(client)

        def write_event(self, event: dict) -> None:
            self.wfile.write(b"data: " + json.dumps(event, ensure_ascii=False).encode("utf-8") + b"\n\n")
            self.wfile.flush()

        def do_POST(self):
            body = self.read_json()
            if self.path == "/api/search":
                phrase = str(body.get("phrase") or "").strip()
                if not phrase:
                    return self.send_json(400, {"error": "phrase is required"})
                limit = body.get("domain_limit")
                try:
                    limit = int(limit) if limit not in (None, "") else None
                except (TypeError, ValueError):
                    return self.send_json(400, {"error": "domain_limit must be a number"})
                memberships = body.get("memberships")
                if isinstance(memberships, str):
                    memberships = [m.strip() for m in memberships.split(",")]
                run = farm.start(phrase, limit, memberships, str(body.get("command_id") or ""))
                return self.send_json(202, {"run_id": run.run_id})
            if self.path == "/api/captcha":
                run = farm.run
                ok = bool(run and run.answer_captcha(str(body.get("decision") or "")))
                return self.send_json(200 if ok else 409, {"ok": ok})
            if self.path == "/api/stop":
                if farm.run:
                    farm.run.cancel()
                return self.send_json(200, {"ok": True})
            return self.send_json(404, {"error": "not found"})

    return Handler


def run_once(args, store: Store) -> int:
    events = []

    sink = open(args.events_file, "a", encoding="utf-8") if args.events_file else None

    def emit(event: dict) -> None:
        events.append(event)
        if sink:
            sink.write(json.dumps(event, ensure_ascii=False) + "\n")
            sink.flush()
        if not args.json:
            print(f"[{event['ts']}] {event['from_agent']}→{event['to_agent']} {event['status']}: "
                  f"{event['human_message']}", flush=True)

    run = Run(args.once, source=SOURCES[args.source](), store=store, emit=emit, domain_limit=args.domain_limit,
              memberships=args.memberships, pace=0, extractors=args.extractors, analysts=args.analysts,
              reviews=args.reviews, brief=args.brief, web=not args.no_web, flyers=not args.no_flyers,
              captcha_policy=args.captcha)
    result = run.run()
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["state"] == "done" else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--open", action="store_true", help="open the dashboard in the default browser")
    parser.add_argument("--source", choices=sorted(SOURCES), default="sample")
    parser.add_argument("--domain-limit", type=int)
    parser.add_argument("--reviews", choices=("basic", "full", "none"), default="basic",
                        help="basic: ratings on Google and shop pages; full: also tests, forums and reviews (slower)")
    parser.add_argument("--extractors", type=int, help="agents opening shops in parallel, 1-6 (default 3)")
    parser.add_argument("--analysts", type=int, help="agents pricing offers in parallel, 1-3 (default 2)")
    parser.add_argument("--pace", type=float, default=0.6, help="seconds between steps, for a readable dashboard")
    parser.add_argument("--db", default=str(DEFAULT_DB))
    parser.add_argument("--ttl-hours", type=float, default=12)
    parser.add_argument("--once", help="run one search headless and print the result")
    parser.add_argument("--memberships", help="comma-separated, e.g. allegro-smart (default: settings file)")
    parser.add_argument("--captcha", choices=("skip", "resolve", "watch"), default="skip",
                        help="--once: skip blocked shops, or watch: show the CAPTCHA in Chrome and wait for the user")
    parser.add_argument("--json", action="store_true", help="--once: print the result as JSON")
    parser.add_argument("--show-browser", action="store_true",
                        help="keep Chrome's window on screen (default: minimized, restored only for a CAPTCHA)")
    parser.add_argument("--events-file", help="--once: append every event as a JSON line (for relay.py)")
    parser.add_argument("--no-web", action="store_true",
                        help="--once: Google Shopping only, without shops from Google's ordinary web results")
    parser.add_argument("--no-flyers", action="store_true",
                        help="--once: online shops only, without the chains' promotional flyers (gazetki)")
    parser.add_argument("--brief-file", help="--once: the user's confirmed requirements beyond the product (brief.py)")
    args = parser.parse_args()
    args.brief = None
    if args.brief_file:
        import brief as brief_module
        try:
            args.brief = brief_module.load(args.brief_file)
        except (OSError, ValueError) as error:
            parser.error(f"--brief-file: {error}")
    global SHOW_BROWSER
    SHOW_BROWSER = args.show_browser
    settings = load_settings()
    if args.domain_limit is None:
        args.domain_limit = int(settings.get("domain_limit", 15))
    if args.extractors is None:
        args.extractors = int(settings.get("extractors", 3))
    if args.analysts is None:
        args.analysts = int(settings.get("analysts", 2))
    args.memberships = ([m.strip() for m in args.memberships.split(",") if m.strip()] if args.memberships is not None
                        else settings.get("memberships", []))
    if args.domain_limit < 1:
        parser.error("--domain-limit must be at least 1")
    store = Store(args.db, ttl_hours=args.ttl_hours)
    if args.once:
        return run_once(args, store)
    farm = Farm(store, args.source, args.domain_limit, args.pace, args.memberships, args.extractors, args.analysts)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(farm))
    server.daemon_threads = True
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"DASHBOARD: {url}", flush=True)
    if args.open:
        # `open` on macOS also works from a background process, where webbrowser.open may silently do nothing
        if sys.platform == "darwin" and shutil.which("open"):
            subprocess.Popen(["open", url])
        else:
            webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        store.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
