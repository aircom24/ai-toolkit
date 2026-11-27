"""Local persistent memory of the farm: one SQLite file, no server.

Tables:
  url_cache        url_hash -> page payload read earlier, with its size; reused while fresh
  found_variants   every priced variant of every run
  session_metrics  one row per run: phrase, tokens, kilobytes, domains, best deal
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from pathlib import Path

DEFAULT_DB = Path(os.environ.get("PRICE_RESEARCH_DB",
                                 Path.home() / ".claude" / "price-research" / "dealhunter_local.db"))
DEFAULT_TTL_HOURS = 12

SCHEMA = """
CREATE TABLE IF NOT EXISTS url_cache (
  url_hash TEXT PRIMARY KEY,
  url TEXT NOT NULL,
  fetched_at REAL NOT NULL,
  kb REAL NOT NULL,
  payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS found_variants (
  run_id TEXT NOT NULL,
  url_hash TEXT NOT NULL,
  shop TEXT NOT NULL,
  title TEXT NOT NULL,
  variant TEXT NOT NULL,
  price TEXT NOT NULL,
  unit_price TEXT,
  unit_label TEXT,
  quote TEXT,
  status TEXT NOT NULL,
  reason TEXT,
  created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS session_metrics (
  run_id TEXT PRIMARY KEY,
  phrase TEXT NOT NULL,
  started REAL NOT NULL,
  finished REAL,
  tokens INTEGER NOT NULL DEFAULT 0,
  kb REAL NOT NULL DEFAULT 0,
  domains INTEGER NOT NULL DEFAULT 0,
  offers INTEGER NOT NULL DEFAULT 0,
  best TEXT
);
"""


class Store:
    def __init__(self, path: Path | str = DEFAULT_DB, ttl_hours: float = DEFAULT_TTL_HOURS):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.ttl = ttl_hours * 3600
        self.lock = threading.Lock()
        self.db = sqlite3.connect(self.path, check_same_thread=False)
        self.db.executescript(SCHEMA)
        self.db.commit()

    def close(self) -> None:
        with self.lock:
            self.db.close()

    def cached(self, url_hash: str) -> dict | None:
        with self.lock:
            row = self.db.execute("SELECT fetched_at, payload FROM url_cache WHERE url_hash = ?",
                                  (url_hash,)).fetchone()
        if not row or time.time() - row[0] > self.ttl:
            return None
        return json.loads(row[1])

    def remember(self, url_hash: str, url: str, kb: float, payload: dict) -> None:
        with self.lock:
            self.db.execute("INSERT OR REPLACE INTO url_cache VALUES (?, ?, ?, ?, ?)",
                            (url_hash, url, time.time(), kb, json.dumps(payload, ensure_ascii=False)))
            self.db.commit()

    def add_variant(self, run_id: str, url_hash: str, shop: str, title: str, variant: str, price: str,
                    quote: dict | None, status: str, reason: str = "") -> None:
        with self.lock:
            self.db.execute(
                "INSERT INTO found_variants VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (run_id, url_hash, shop, title, variant, price,
                 quote and quote["unit_price"], quote and quote["unit_label"],
                 json.dumps(quote, ensure_ascii=False) if quote else None, status, reason, time.time()))
            self.db.commit()

    def start_session(self, run_id: str, phrase: str) -> None:
        with self.lock:
            self.db.execute("INSERT OR REPLACE INTO session_metrics (run_id, phrase, started) VALUES (?, ?, ?)",
                            (run_id, phrase, time.time()))
            self.db.commit()

    def finish_session(self, run_id: str, tokens: int, kb: float, domains: int, offers: int,
                       best: dict | None) -> None:
        with self.lock:
            self.db.execute(
                "UPDATE session_metrics SET finished = ?, tokens = ?, kb = ?, domains = ?, offers = ?, best = ? "
                "WHERE run_id = ?",
                (time.time(), tokens, kb, domains, offers, json.dumps(best, ensure_ascii=False) if best else None,
                 run_id))
            self.db.commit()

    def variants(self, run_id: str) -> list[dict]:
        with self.lock:
            cursor = self.db.execute("SELECT * FROM found_variants WHERE run_id = ? ORDER BY created", (run_id,))
            names = [column[0] for column in cursor.description]
            return [dict(zip(names, row)) for row in cursor.fetchall()]
