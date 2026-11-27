#!/usr/bin/env python3
"""Turn a run's event file into one compact snapshot for a dashboard that is not on this machine.

Usage:
  relay.py <events.jsonl> <snapshot.json> [--after SEQ] [--wait 6]

Waits up to --wait seconds for an event newer than --after (returns at once when the run has ended), then
writes {"event": <last event>, "log": [<last 80 events, short>]} to <snapshot.json> and prints
`seq=<n> state=<state>`. Claude Code copies the snapshot into the published dashboard's database, where the
page on claude.ai picks it up live; the page replays the new log entries as pulses between agents.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

LOG_SIZE = 80
DONE = {"done", "failed", "cancelled", "unsupported"}


def read(path: Path) -> list[dict]:
    if not path.exists():
        return []
    events = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            pass  # a line still being written
    return events


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("events", type=Path)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("--after", type=int, default=0)
    parser.add_argument("--wait", type=float, default=6)
    args = parser.parse_args()
    deadline = time.monotonic() + args.wait
    events = read(args.events)
    while time.monotonic() < deadline and not (events and events[-1]["state"] in DONE):
        time.sleep(0.5)
        events = read(args.events)
    if not events:
        print("seq=0 state=starting")
        return 0
    last = dict(events[-1])
    last.pop("detail", None)
    log = [{"seq": e["seq"], "ts": e["ts"], "from_agent": e["from_agent"], "to_agent": e["to_agent"],
            "status": e["status"], "kind": e["kind"], "human_message": e["human_message"]} for e in events[-LOG_SIZE:]]
    args.snapshot.write_text(json.dumps({"event": last, "log": log}, ensure_ascii=False), encoding="utf-8")
    print(f"seq={last['seq']} state={last['state']} new={sum(1 for e in events if e['seq'] > args.after)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
