#!/usr/bin/env python3
"""Small, deterministic ledger for price research.

Usage:
  price_ledger.py init <ledger.json> [--scope JSON] [--run-id ID]
  price_ledger.py add <ledger.json> --source S --url URL [--title T] [--product-id ID] [--variant V]
  price_ledger.py set <ledger.json> --id offer-0001 [--id …|--id a,b] [--status S] [--reason R] [--field key=value ...]
  price_ledger.py rows <ledger.json> [--status S] [--match REGEX] [--domain D]
  price_ledger.py import <ledger.json> <shard.jsonl> [<shard-part2.jsonl> ...]
  price_ledger.py import-console <ledger.json> --batch ID [--expect N] [LOG ...]
  price_ledger.py lead list|done <ledger.json> [N] [--offer ID | --reason R]
  price_ledger.py query add|done|list <ledger.json> ["text"] [--kind shopping|web|both] [--pending]
  price_ledger.py source add|done|block|list|access|terms <ledger.json> ...
  price_ledger.py family add|done|skip|list <ledger.json> ...
  price_ledger.py package <ledger.json> --out-dir DIR [--per-agent 30] [--max 8]
  price_ledger.py queue <ledger.json> [--out list.json] [--limit N] [--terms]
  price_ledger.py saturation <ledger.json> --new-rows N [--note TEXT]
  price_ledger.py stage <ledger.json> <A1…E3> todo|active|waiting|done|failed [--note T] [--why T]
  price_ledger.py event <ledger.json> --who llm|script|agent|user|gate --text T
  price_ledger.py status <ledger.json> --out snapshot.json
  price_ledger.py audit <ledger.json> [--json]
  price_ledger.py rank <ledger.json> --metric item|delivered|unit|effective|active|piece [--unit-group G] [--json]

Metrics (confirmed rows only):
  item       item_price
  delivered  delivered_price, or item_price + delivery_price
  unit       item_price per base unit of quantity_value + quantity_unit (g, kg, ml, l, pcs, m ...);
             rows in another base unit (g against ml) are ranked in their own group, never mixed
  active     item_price per base unit of active_quantity_value (same unit as quantity_unit),
             e.g. price per kg of protein
  effective  final_price, or (coupon_price or item_price) + delivery cost: what the user pays
  piece      effective divided by the items bought: packs x pack_count (a 6 x 50 ml set has
             pack_count=6 and quantity_value=50): what one stick, can or tube costs delivered

Multipacks: `pack_count` is the number of identical items in one pack (6 for "6 x 50 ml") and
`quantity_value` is the net quantity of one item. The audit fails when a confirmed row's title or
variant reads like a multipack ("6x50 ml", "2x", "3 szt.", "4-pak", "zestaw 4 x") without
`pack_count`, unless `pack_none=<why>` says it is not one.

Promotions: a multi-buy or conditional deal is stored as `promo` (2+1, 1+1, second:-50%,
second:2.00, each:3@9.89, price:10.99) with `promo_requires` (none, app:<name>, card:<name>,
coupon:<name>, membership:<name>) and item_price as one pack at the regular price. The tool
computes packs and total; every metric then uses the total paid for the bundle (unit: per base
unit of all packs) when the condition kind is in scope.conditions (default app, card, coupon).
The audit fails when a confirmed row describes such a deal in its text without `promo`, and when
a row is set aside for an app or loyalty-card condition (`promo_none=<why>` overrides both).

Prices: a model reads every price on the product page and quotes it in `price_quote`. The price
from a search card (`search_price`) is a hint: when the page price differs from it by more than 1 %,
the audit asks for `price_note`. No script parses prices out of page text.

Terms: delivery, free-delivery threshold, coupons and membership delivery are recorded once per shop
(`source terms <domain>`) or per marketplace seller (`--seller`); rows inherit them at audit, rank,
status and report time. A row whose `program` (e.g. allegro-smart) is in scope.memberships gets
`member_delivery_price` from `member_free_from`.

Gates (every run, one procedure):
  - search: a Google query was run in the browser and imported (or a `search` source is done);
  - every query is done; every listing source (search, aggregator, leaflet) is done or blocked;
  - every domain with a confirmed offer has terms; every product family is done or skipped;
  - the last saturation round found no new rows; no row is pending;
  - every confirmed row has its facts, a price quote and, when it differs from the card, a note.

Exit codes: 0 success, 1 audit found errors, 2 invalid input or blocked ranking.

No network access. Search/browser tools provide evidence; this tool stores,
audits, and ranks the resulting offer records.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import sys
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from typing import NoReturn
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

STATUSES = ("pending", "confirmed", "unconfirmed", "inaccessible", "rejected — evidence")
SOURCE_KINDS = ("search", "shop", "aggregator", "marketplace", "brand", "leaflet")
# Sources the run reads as listings; each must end done or blocked. Shops and marketplaces are
# covered through their offers and their delivery and coupon terms instead.
LISTING_KINDS = ("search", "aggregator", "leaflet")
SOURCE_STATUSES = ("pending", "done", "blocked")
ACCESS_MODES = ("fetch", "browser", "user")
FAMILY_STATUSES = ("pending", "done", "skipped")
QUERY_STATUSES = ("pending", "done")
QUERY_KINDS = ("shopping", "web")
STAGE_STATES = ("todo", "active", "waiting", "done", "failed")
# Stages of a run, in order; the dashboard shows them by id.
STAGES = ("A1", "A2", "B1", "B2", "B2b", "B3", "C1", "C2", "C3", "D1", "E1", "E2", "E3")
EVENT_WHO = ("llm", "script", "agent", "user", "gate")
MAX_EVENTS = 200
# Terms a shop or a marketplace seller sets once for all its offers. A row inherits each field it
# does not carry itself; `member_*` apply when the row's `program` is one of scope.memberships.
TERM_FIELDS = ("delivery_price", "delivery_unknown", "free_delivery_threshold", "delivery_note",
               "coupon_checked", "coupon_code", "coupon_note", "member_program", "member_delivery_price",
               "member_free_from")
TRACKING_PARAMS = {"fbclid", "gclid", "msclkid"}
OFFER_KEYS = {"url", "source", "title", "product_id", "variant"}
METRICS = ("item", "delivered", "unit", "effective", "active", "piece")
# Domains that needed the browser in earlier runs: package sends their rows to the browser queue at
# once instead of letting a page-fetch worker fail on them twice first.
DOMAIN_MEMORY = Path(os.environ.get("PRICE_RESEARCH_DOMAINS",
                                    Path.home() / ".claude" / "price-research" / "domains.json"))
DOMAIN_MEMORY_DAYS = 120
# quantity_unit -> (base unit, factor to the base unit)
UNITS = {
    "mg": ("kg", Decimal("0.000001")), "g": ("kg", Decimal("0.001")), "dag": ("kg", Decimal("0.01")),
    "kg": ("kg", Decimal("1")),
    "ml": ("l", Decimal("0.001")), "cl": ("l", Decimal("0.01")), "dl": ("l", Decimal("0.1")),
    "l": ("l", Decimal("1")),
    "pcs": ("pcs", Decimal("1")), "pc": ("pcs", Decimal("1")), "szt": ("pcs", Decimal("1")),
    "unit": ("pcs", Decimal("1")), "units": ("pcs", Decimal("1")), "tab": ("pcs", Decimal("1")),
    "caps": ("pcs", Decimal("1")),
    "mm": ("m", Decimal("0.001")), "cm": ("m", Decimal("0.01")), "m": ("m", Decimal("1")),
    "m2": ("m2", Decimal("1")),
}


def die(message: str) -> NoReturn:
    print(f"error: {message}", file=sys.stderr)
    raise SystemExit(2)


def today() -> str:
    return date.today().isoformat()


def load(path: Path) -> dict:
    if not path.exists():
        die(f"ledger not found: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        die(f"cannot read ledger: {exc}")
    if not isinstance(data, dict) or not isinstance(data.get("entries"), list):
        die("invalid ledger: expected object with entries[]")
    data.setdefault("sources", [])
    data.setdefault("families", [])
    data.setdefault("saturation", [])
    data.setdefault("queries", [])
    data.setdefault("packages", [])
    data.setdefault("leads", [])
    data.setdefault("run", {})
    data["run"].setdefault("stages", {})
    data["run"].setdefault("events", [])
    return data


def now() -> str:
    return datetime.now().replace(microsecond=0).isoformat()


def log_event(data: dict, who: str, text: str) -> None:
    """Append one line to the run log the dashboard shows; the oldest lines drop off."""
    events = data["run"]["events"]
    events.append({"at": now(), "who": who, "text": text})
    del events[:-MAX_EVENTS]


def save(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def split_url(raw_url: str):
    parsed = urlsplit(raw_url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError(f"invalid HTTP(S) URL: {raw_url}")
    return parsed


def canonical_url(raw_url: str) -> str:
    parsed = split_url(raw_url)
    query = [
        (key, value)
        for key, value in parse_qsl(parsed.query, keep_blank_values=True)
        if not key.lower().startswith("utm_") and key.lower() not in TRACKING_PARAMS
    ]
    return urlunsplit(
        (parsed.scheme.lower(), parsed.netloc.lower(), parsed.path, urlencode(query), "")
    )


# One product on one marketplace or shop often reaches the ledger under several URLs (search ads,
# shopping cards, listing links). The key below names the offer itself, so it is read once.
PRODUCT_KEYS = (
    (re.compile(r"(^|\.)amazon\.[a-z.]+$"), re.compile(r"/(?:dp|gp/product)/([A-Z0-9]{10})(?:[/?]|$)"), "path"),
    (re.compile(r"(^|\.)allegro\.pl$"), re.compile(r"(?:[?&]offerId=|/oferta/[^?#]*-)(\d{8,})"), "full"),
    (re.compile(r"(^|\.)erli\.pl$"), re.compile(r"/produkt/[^?#]*,(\d{5,})"), "path"),
)


def product_key(raw_url: str) -> str:
    """'<domain>:<id>' for marketplaces whose offer id is in the URL; '' elsewhere."""
    try:
        parsed = split_url(raw_url)
    except ValueError:
        return ""
    host = parsed.netloc.lower().split(":", 1)[0]
    for host_rule, id_rule, part in PRODUCT_KEYS:
        if host_rule.search(host):
            text = raw_url if part == "full" else parsed.path
            match = id_rule.search(text)
            if match:
                return f"{domain_of(host)}:{match[1]}"
    return ""


def find_entry_by_key(data: dict, raw_url: str) -> dict | None:
    key = product_key(raw_url)
    if not key:
        return None
    return next((e for e in data["entries"] if e.get("product_key") == key
                 or (not e.get("product_key") and product_key(e.get("raw_url", "")) == key)), None)


def domain_of(value: str) -> str:
    """Source key: lower-case host without a leading www. Accepts a URL or a bare domain."""
    host = urlsplit(value).netloc if "://" in value else value.split("/", 1)[0]
    host = host.lower().split(":", 1)[0].strip()
    return host[4:] if host.startswith("www.") else host


def next_id(entries: list[dict]) -> str:
    numbers = []
    for entry in entries:
        try:
            numbers.append(int(str(entry.get("id", "")).rsplit("-", 1)[-1]))
        except ValueError:
            pass
    return f"offer-{max(numbers, default=0) + 1:04d}"


def parse_value(value: str):
    """JSON booleans, null, objects and arrays are parsed; numbers stay as the exact text given,
    so `349.00` is not turned into `349.0`."""
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        return value
    if isinstance(parsed, (int, float)) and not isinstance(parsed, bool):
        return value
    return parsed


def memberships(data: dict) -> set[str]:
    raw = data.get("scope", {}).get("memberships") or []
    if isinstance(raw, str):
        raw = raw.split(",")
    return {str(item).strip().lower() for item in raw if str(item).strip()}


# ---------------------------------------------------------------- sources


def find_source(data: dict, name: str) -> dict | None:
    key = domain_of(name)
    for source in data["sources"]:
        if source["name"] == key:
            return source
    return None


def register_source(data: dict, name: str, kind: str = "shop") -> dict:
    source = find_source(data, name)
    if source is None:
        key = domain_of(name)
        if not key:
            die(f"empty source name: {name!r}")
        source = {"name": key, "kind": kind, "status": "pending", "added_at": today()}
        data["sources"].append(source)
    return source


def require_source(data: dict, name: str) -> dict:
    source = find_source(data, name)
    if source is None:
        die(f"source not found: {domain_of(name)}")
    return source


# ---------------------------------------------------------------- domain memory (across runs)


_MEMORY_CACHE: dict = {}


def read_domain_memory() -> dict:
    if "data" not in _MEMORY_CACHE:
        try:
            data = json.loads(DOMAIN_MEMORY.read_text(encoding="utf-8"))
            _MEMORY_CACHE["data"] = data if isinstance(data, dict) else {}
        except (OSError, json.JSONDecodeError):
            _MEMORY_CACHE["data"] = {}
    return dict(_MEMORY_CACHE["data"])


def remember_domain(domain: str, mode: str, reason: str) -> None:
    """Record that a domain needs the browser (or reads fine with page fetch again). Never fails a
    command: the memory is a speed-up, not evidence."""
    memory = read_domain_memory()
    key = domain_of(domain)
    if mode == "fetch":
        memory.pop(key, None)
    else:
        memory[key] = {"access": "browser", "reason": str(reason)[:200], "seen": today()}
    try:
        DOMAIN_MEMORY.parent.mkdir(parents=True, exist_ok=True)
        DOMAIN_MEMORY.write_text(json.dumps(memory, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
                                 encoding="utf-8")
    except OSError:
        pass
    _MEMORY_CACHE["data"] = memory


def remembered_access(domain: str) -> str:
    """Why an earlier run sent this domain to the browser, or '' (unknown, or older than
    DOMAIN_MEMORY_DAYS)."""
    item = read_domain_memory().get(domain_of(domain))
    if not item:
        return ""
    try:
        age = (date.today() - date.fromisoformat(item.get("seen", ""))).days
    except ValueError:
        return ""
    return f"remembered: {item.get('reason', 'browser')}" if age <= DOMAIN_MEMORY_DAYS else ""


# ---------------------------------------------------------------- families


def find_family(data: dict, name: str) -> dict | None:
    key = name.strip().casefold()
    for family in data["families"]:
        if family["name"].casefold() == key:
            return family
    return None


def require_family(data: dict, name: str) -> dict:
    family = find_family(data, name)
    if family is None:
        die(f"family not found: {name}")
    return family


# ---------------------------------------------------------------- offers


def new_entry(data: dict, raw_url: str, source: str, title: str = "",
              product_id: str | None = None, variant: str | None = None) -> dict | None:
    """Append an offer row; return None when the exact URL, or the same marketplace offer under
    another URL (`product_key`), is already in the ledger."""
    canonical = canonical_url(raw_url)
    if any(entry.get("raw_url") == raw_url for entry in data["entries"]) or find_entry_by_key(data, raw_url):
        return None
    entry = {
        "id": next_id(data["entries"]),
        "source": source,
        "raw_url": raw_url,
        "canonical_url": canonical,
        "title": title,
        "status": "pending",
        "discovered_at": today(),
    }
    if product_id:
        entry["product_id"] = product_id
    key = product_key(raw_url)
    if key:
        entry["product_key"] = key
    if variant:
        entry["variant"] = variant
    data["entries"].append(entry)
    register_source(data, raw_url)
    return entry


def cmd_init(args: argparse.Namespace) -> None:
    if args.path.exists():
        die(f"refusing to overwrite existing ledger: {args.path}")
    try:
        scope = json.loads(args.scope) if args.scope else {}
    except json.JSONDecodeError as exc:
        die(f"--scope is not valid JSON: {exc}")
    if not isinstance(scope, dict):
        die("--scope must be a JSON object")
    if "depth" in scope:
        die("scope.depth is gone: every run follows the same steps; remove it from --scope")
    run_id = args.run_id or args.path.stem.replace("price-research-", "")
    data = {
        "schema_version": 3,
        "created_at": today(),
        "scope": scope,
        "entries": [],
        "sources": [],
        "families": [],
        "saturation": [],
        "queries": [],
        "packages": [],
        "leads": [],
        "run": {"id": run_id, "started": now(), "stages": {}, "events": [], "seq": 0,
                "status": {"kind": "running", "what": "Start", "why": "", "since": now()}},
    }
    log_event(data, "script", f"ledger init: {scope.get('product', '')}".strip())
    save(args.path, data)
    print(args.path)


def cmd_add(args: argparse.Namespace) -> None:
    data = load(args.path)
    try:
        entry = new_entry(data, args.url, args.source, args.title, args.product_id, args.variant)
    except ValueError as exc:
        die(str(exc))
    if entry is None:
        existing = find_entry_by_url(data, args.url)
        if existing is not None:
            die(f"exact URL already exists: {existing['id']}")
        existing = find_entry_by_key(data, args.url)
        die(f"same offer already exists: {existing['id']} ({existing.get('product_key') or product_key(args.url)})")
    save(args.path, data)
    print(entry["id"])


def find_entry(data: dict, entry_id: str) -> dict:
    for entry in data["entries"]:
        if entry.get("id") == entry_id:
            return entry
    die(f"entry not found: {entry_id}")


def apply_fields(entry: dict, assignments: list[str]) -> None:
    for assignment in assignments:
        if "=" not in assignment:
            die(f"--field requires key=value: {assignment}")
        key, value = assignment.split("=", 1)
        if not key:
            die("empty field name")
        entry[key] = parse_value(value)


def cmd_set(args: argparse.Namespace) -> None:
    """Update one row, or many at once (`--id a --id b` or `--id a,b`): the same status, reason and
    fields go to every row, e.g. rejecting all sprays found in the titles in one call."""
    data = load(args.path)
    ids = [part.strip() for value in args.id for part in value.split(",") if part.strip()]
    entries = [find_entry(data, entry_id) for entry_id in ids]
    for entry in entries:
        if args.status:
            entry["status"] = args.status
        if args.reason:
            entry["reason"] = args.reason
        apply_fields(entry, args.field)
        normalize_offer_fields(entry)
        entry["updated_at"] = today()
    if len(entries) > 1:
        log_event(data, "llm", f"set {len(entries)} rows" + (f" to {args.status}" if args.status else ""))
    save(args.path, data)
    print("\n".join(entry["id"] for entry in entries))


def cmd_rows(args: argparse.Namespace) -> None:
    """Compact row list for triage: id | card price | domain | title. A model reads it and decides
    (e.g. rejects sprays in bulk with `set --id …`); the filter only narrows the list."""
    data = load(args.path)
    pattern = re.compile(args.match, re.IGNORECASE) if args.match else None
    shown = 0
    for entry in data["entries"]:
        if args.status and entry.get("status") != args.status:
            continue
        domain = domain_of(entry.get("raw_url", ""))
        if args.domain and domain != domain_of(args.domain):
            continue
        text = " ".join(str(entry.get(k) or "") for k in ("title", "variant"))
        if pattern and not pattern.search(text):
            continue
        title = " ".join(str(entry.get("title") or "").split())[: args.width]
        print(f"{entry['id']} | {entry.get('search_price') or entry.get('item_price') or '-'} | {domain} | {title}")
        shown += 1
    print(f"rows={shown}")


# ---------------------------------------------------------------- import


def read_shard(path: Path) -> list[tuple[int, dict]]:
    if not path.exists():
        die(f"shard not found: {path}")
    return parse_shard_lines(enumerate(path.read_text(encoding="utf-8").splitlines(), start=1))


def parse_shard_lines(lines) -> list[tuple[int, dict]]:
    """Validate (line number, text) pairs; any error rejects the whole shard."""
    records = []
    errors = []
    for number, line in lines:
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError as exc:
            errors.append(f"line {number}: invalid JSON: {exc}")
            continue
        if not isinstance(record, dict):
            errors.append(f"line {number}: expected a JSON object")
            continue
        kind = record.get("type", "offer")
        if kind == "offer":
            if record.get("url") or not record.get("id"):
                try:
                    split_url(str(record.get("url", "")))
                except ValueError as exc:
                    errors.append(f"line {number}: {exc}")
            if not record.get("source"):
                errors.append(f"line {number}: offer requires source")
            status = record.get("status", "pending")
            if status not in STATUSES:
                errors.append(f"line {number}: invalid status {status!r}")
        elif kind == "source":
            if not record.get("name"):
                errors.append(f"line {number}: source requires name")
            if record.get("status", "pending") not in SOURCE_STATUSES:
                errors.append(f"line {number}: invalid source status {record.get('status')!r}")
            if record.get("kind", "shop") not in SOURCE_KINDS:
                errors.append(f"line {number}: invalid source kind {record.get('kind')!r}")
            if record.get("access") not in (None, *ACCESS_MODES):
                errors.append(f"line {number}: invalid source access {record.get('access')!r}")
        elif kind in {"query", "lead"}:
            if not record.get("text"):
                errors.append(f"line {number}: {kind} requires text")
        elif kind == "family":
            if not record.get("name"):
                errors.append(f"line {number}: family requires name")
            if record.get("status", "pending") not in FAMILY_STATUSES:
                errors.append(f"line {number}: invalid family status {record.get('status')!r}")
        else:
            errors.append(f"line {number}: unknown type {kind!r}")
        records.append((number, record))
    if errors:
        die("shard rejected, nothing imported: " + "; ".join(errors[:10]))
    return records


def find_entry_by_url(data: dict, url: str) -> dict | None:
    return next((e for e in data["entries"] if e.get("raw_url") == url), None)


DECIMAL_TEXT = re.compile(r"^\s*\d+(?:[.,]\d+)?\s*$")


def normalize_terms(terms: dict) -> dict:
    """Make worker terms safe to store: amounts must be decimals, and fields outside TERM_FIELDS
    are folded into notes instead of breaking every later `source terms` call. Returns the terms."""
    for field in ("delivery_price", "member_delivery_price"):
        value = terms.get(field)
        if value not in (None, "") and not DECIMAL_TEXT.match(str(value)):
            terms.pop(field)
            if field == "delivery_price":
                note = f"delivery as written: {value}"
                terms["delivery_unknown"] = "; ".join(x for x in (terms.get("delivery_unknown"), note) if x)
        elif value not in (None, ""):
            terms[field] = str(value).strip().replace(",", ".")
    for field in ("free_delivery_threshold", "member_free_from"):
        value = terms.get(field)
        if value not in (None, "") and not DECIMAL_TEXT.match(str(value)) \
                and str(value).strip().lower() not in THRESHOLD_WORDS:
            terms[field] = "unknown"
            terms["delivery_note"] = "; ".join(x for x in (terms.get("delivery_note"), f"threshold as written: {value}") if x)
    for key in [k for k in terms if k not in TERM_FIELDS and k != "checked_at"]:
        value = terms.pop(key)
        if value not in (None, ""):
            terms["delivery_note"] = "; ".join(x for x in (terms.get("delivery_note"), f"{key}: {value}") if x)
    return terms


def normalize_offer_fields(entry: dict) -> None:
    """Row-level delivery amounts and quantities follow the same rules as shop terms."""
    for field in ("delivery_price",):
        value = entry.get(field)
        if value not in (None, "") and not DECIMAL_TEXT.match(str(value)):
            entry.pop(field)
            entry["delivery_unknown"] = "; ".join(x for x in (entry.get("delivery_unknown"), f"delivery as written: {value}") if x)
    unit = str(entry.get("quantity_unit") or "").strip().lower().rstrip(".")
    if unit and unit not in UNITS:
        entry["quantity_note"] = f"as written: {entry.get('quantity_value', '')} {entry.pop('quantity_unit')}".strip()
        entry.pop("quantity_value", None)
    for field in ("quantity_value", "pack_count"):
        value = entry.get(field)
        if value not in (None, "") and not DECIMAL_TEXT.match(str(value)):
            entry["quantity_note"] = f"{field} as written: {entry.pop(field)}"


def import_records(data: dict, records: list[tuple[int, dict]]) -> dict:
    """Merge validated shard records into the ledger; returns counts.

    An offer whose `id` or exact URL is already in the ledger is updated with the record's fields
    (a verification result); a new URL is added. Query lines are applied last, with the number of
    new rows this import added."""
    counts = {"added": 0, "updated": 0, "duplicates": 0, "sources": 0, "families": 0}
    queries = []
    for _, record in records:
        kind = record.get("type", "offer")
        if kind == "offer":
            existing = None
            if record.get("id"):
                existing = next((e for e in data["entries"] if e.get("id") == record["id"]), None)
            if existing is None and not record.get("url"):
                die(f"offer {record.get('id')} has no url and is not in the ledger")
            existing = existing or find_entry_by_url(data, record["url"]) or find_entry_by_key(data, record["url"])
            fields = {k: v for k, v in record.items() if k not in OFFER_KEYS | {"type", "id"}}
            if existing is not None:
                if any(existing.get(k) != v for k, v in fields.items()):
                    existing.update(fields)
                    normalize_offer_fields(existing)
                    existing["updated_at"] = today()
                    counts["updated"] += 1
                else:
                    counts["duplicates"] += 1
                continue
            entry = new_entry(data, record["url"], record["source"], record.get("title", ""),
                              record.get("product_id"), record.get("variant"))
            entry.update(fields)
            normalize_offer_fields(entry)
            counts["added"] += 1
        elif kind == "source":
            source = register_source(data, record["name"], record.get("kind", "shop"))
            for key, value in record.items():
                if key == "terms" and isinstance(value, dict):
                    normalize_terms(source.setdefault("terms", {})).update(normalize_terms(dict(value)))
                elif key == "sellers" and isinstance(value, dict):
                    for seller, terms in value.items():
                        source.setdefault("sellers", {}).setdefault(seller, {}).update(normalize_terms(dict(terms)))
                elif key not in {"type", "name"}:
                    source[key] = value
            if record.get("access") in {"browser", "user"}:
                remember_domain(source["name"], "browser", record.get("access_reason") or record.get("note") or "worker")
            counts["sources"] += 1
        elif kind == "query":
            queries.append(record)
        elif kind == "lead":
            text = " ".join(str(record["text"]).split())
            if not any(lead["text"] == text for lead in data["leads"]):
                data["leads"].append({"n": len(data["leads"]) + 1, "text": text, "query": record.get("query", ""),
                                      "search_price": record.get("search_price", ""), "status": "pending"})
                counts["leads"] = counts.get("leads", 0) + 1
        else:
            family = find_family(data, record["name"])
            if family is None:
                family = {"name": record["name"].strip(), "status": "pending", "added_at": today()}
                data["families"].append(family)
            for key, value in record.items():
                if key not in {"type", "name"}:
                    family[key] = value
            counts["families"] += 1
    for record in queries:
        query = register_query(data, record["text"], record.get("kind", "shopping"), record.get("engine", "google.pl"))
        query.update(status="done", found=int(record.get("found", 0)), new=counts["added"], done_at=now())
    closed = close_duplicate_leads(data)
    if closed:
        counts["leads_closed"] = closed
    return counts


COMPARISON_CARD = re.compile(r"\bi inne ceny\b|\band more prices\b|\bpor[oó]wnaj ceny\b|\bcompare prices\b", re.IGNORECASE)
NOT_AN_OFFER = re.compile(r"\b(youtube|tiktok|facebook|instagram|wy[sś]wietlenia|views)\b", re.IGNORECASE)
PRICE_IN_TEXT = re.compile(r"\d[\d\s\u00a0.]*(?:,\d{2})?\s*(?:zł|pln|€|eur)", re.IGNORECASE)
TEXT_AD_URL = re.compile(r"https?://(?:www\.)?[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:pl|com|eu|net|de|shop|store)\b", re.IGNORECASE)
LEAD_NOISE = {"wyprzedaż", "wyprzedaz", "sale", "bezpłatnie", "najtaniej", "dni", "wysyłkę", "wysyłka", "za", "odbiór",
              "jutro", "sklepie", "zł", "1kg", "1l"}


def card_words(text: str) -> set[str]:
    """Words of a search card. Google glues some card parts together ("WyprzedażVizir", "kg31,32 złAllegro"),
    so split at lower-to-upper case and letter-digit boundaries first."""
    text = re.sub(r"(?<=[a-ząćęłńóśźż])(?=[A-ZĄĆĘŁŃÓŚŹŻ])", " ", str(text))
    text = re.sub(r"(?<=[A-Za-ząćęłńóśźżĄĆĘŁŃÓŚŹŻ])(?=\d)|(?<=\d)(?=[A-Za-ząćęłńóśźżĄĆĘŁŃÓŚŹŻ])", " ", text)
    words = re.findall(r"[a-ząćęłńóśźż0-9]+(?:[.,][0-9]+)?", text.lower())
    return {w for w in words if len(w) > 1 and w not in LEAD_NOISE}


def close_duplicate_leads(data: dict) -> int:
    """Close leads whose card matches an offer already in the ledger: the same price and almost the same words
    (the same card resolved in another query). Returns how many were closed."""
    closed = 0
    offers = [(e, search_amount(e), card_words(e.get("title", ""))) for e in data["entries"]]
    for lead in data.get("leads", []):
        if lead["status"] != "pending":
            continue
        text = lead["text"]
        if COMPARISON_CARD.search(text):
            name = COMPARISON_CARD.split(PRICE_IN_TEXT.split(text)[0])[0].strip(" ,·") or text[:60]
            if find_family(data, name) is None:
                data["families"].append({"name": name, "status": "pending", "added_at": today(), "via_lead": lead["n"]})
            lead.update(status="done", reason=f"product card with several sellers -> family {name!r} (auto)")
            closed += 1
            continue
        if NOT_AN_OFFER.search(text):
            lead.update(status="done", reason="video or article, not an offer (auto)")
            closed += 1
            continue
        ad = TEXT_AD_URL.search(text)
        if ad:
            # A text ad shows the shop's address glued to its copy; keep the domain only.
            domain = domain_of(ad[0])
            source = register_source(data, domain)
            source.setdefault("found_via", f"text ad, lead {lead['n']}")
            lead.update(status="done", reason=f"text ad of {domain}: registered as a source (auto)")
            closed += 1
            continue
        amount = search_amount({"search_price": lead.get("search_price", "")})
        words = card_words(lead["text"])
        if amount is None or len(words) < 3:
            continue
        for entry, entry_amount, entry_words in offers:
            if entry_amount != amount or not entry_words:
                continue
            overlap = len(words & entry_words) / len(words | entry_words)
            if overlap >= 0.6:
                lead.update(status="done", offer=entry["id"], reason=f"same card as {entry['id']} (auto)")
                closed += 1
                break
    return closed


def format_counts(counts: dict) -> str:
    return " ".join(f"{key}={value}" for key, value in counts.items())


def cmd_import(args: argparse.Namespace) -> None:
    """Import worker shards atomically: every line of every file is validated before anything is
    written. Workers write their shard in parts (shard-A-part1.jsonl …) so a long package never
    loses its results; pass all parts at once."""
    data = load(args.path)
    batches = [(shard, read_shard(shard)) for shard in args.shard]
    total: dict = {}
    for shard, records in batches:
        counts = import_records(data, records)
        log_event(data, "script", f"import {shard.name}: " + format_counts(counts))
        for key, value in counts.items():
            total[key] = total.get(key, 0) + value
    save(args.path, data)
    print(format_counts(total))


CONSOLE_MARK = "PRICE_SHARD"
DEFAULT_CONSOLE_DIR = Path("/tmp/playwright-mcp")


def console_files(paths: list[Path]) -> list[Path]:
    files: list[Path] = []
    for path in paths or [DEFAULT_CONSOLE_DIR]:
        path = Path(str(path).split("#", 1)[0])
        if path.is_dir():
            files.extend(sorted(path.glob("console-*.log")))
        elif path.is_file():
            files.append(path)
        else:
            die(f"console log not found: {path}")
    return files


def cmd_import_console(args: argparse.Namespace) -> None:
    """Import the offers that tools/google_shopping.js printed to the browser console.

    Playwright MCP writes the page console to console-*.log files; each offer line reads
    `... PRICE_SHARD <batch> {json} @ :1`. Only lines of the given batch are imported, once each.
    """
    marker = f"{CONSOLE_MARK} {args.batch} "
    seen: set[str] = set()
    lines: list[tuple[int, str]] = []
    for path in console_files(args.logs):
        for text in path.read_text(encoding="utf-8", errors="replace").splitlines():
            start = text.find(marker)
            if start < 0:
                continue
            payload = text[start + len(marker):]
            end = payload.rfind("}")
            payload = payload[: end + 1] if end >= 0 else payload
            if payload in seen:
                continue
            seen.add(payload)
            lines.append((len(lines) + 1, payload))
    if not lines:
        die(f"no {CONSOLE_MARK} lines for batch {args.batch} in {', '.join(map(str, args.logs or [DEFAULT_CONSOLE_DIR]))}; "
            "pass the console log path shown after the script ran")
    if args.expect is not None and len(lines) != args.expect:
        die(f"batch {args.batch}: found {len(lines)} lines, expected {args.expect}; nothing imported")
    data = load(args.path)
    before = len(data["entries"])
    counts = import_records(data, parse_shard_lines(lines))
    log_event(data, "script", f"import-console {args.batch}: " + format_counts(counts))
    save(args.path, data)
    print(format_counts(counts))
    for entry in data["entries"][before:]:
        price = entry.get("search_price", "")
        print(f"{entry['id']} | {price} | {entry.get('title', '')[:90]} | {entry['raw_url']}")


# ---------------------------------------------------------------- source / family / saturation


def cmd_source(args: argparse.Namespace) -> None:
    data = load(args.path)
    if args.action == "list":
        rows = [
            s for s in data["sources"]
            if (not args.status or s["status"] == args.status)
            and (not args.owner or s.get("owner") == args.owner)
        ]
        if args.json:
            print(json.dumps(rows, ensure_ascii=False, indent=2))
        else:
            for s in rows:
                owner = f" owner={s['owner']}" if s.get("owner") else ""
                access = f" access={s['access']}" if s.get("access") else ""
                terms = " terms" if s.get("terms") else ""
                print(f"{s['name']} [{s['kind']}] {s['status']}{owner}{access}{terms}")
        return
    if args.action == "add":
        source = register_source(data, args.name, args.kind or "shop")
        if args.kind:
            source["kind"] = args.kind
        if args.owner:
            source["owner"] = args.owner
        if args.url:
            source["url"] = args.url
    elif args.action == "access":
        source = require_source(data, args.name)
        if args.mode not in ACCESS_MODES:
            die(f"source access requires --mode {'|'.join(ACCESS_MODES)}")
        if args.mode != "fetch" and not args.reason:
            die("source access browser|user requires --reason (HTTP 403, CAPTCHA, price loaded by JavaScript…)")
        source.update(access=args.mode, access_reason=args.reason or "", access_at=today())
        remember_domain(source["name"], args.mode, args.reason or "")
        log_event(data, "gate" if args.mode == "user" else "llm",
                  f"{source['name']}: access {args.mode}" + (f" ({args.reason})" if args.reason else ""))
    elif args.action == "terms":
        source = require_source(data, args.name)
        if not args.field:
            die("source terms requires --field key=value (delivery_price, free_delivery_threshold, coupon_checked…)")
        target = source.setdefault("sellers", {}).setdefault(args.seller, {}) if args.seller \
            else source.setdefault("terms", {})
        apply_fields(target, args.field)
        unknown = sorted(set(target) - set(TERM_FIELDS) - {"checked_at"})
        if unknown:
            die(f"unknown terms field(s): {', '.join(unknown)}; use {', '.join(TERM_FIELDS)}")
        target["checked_at"] = today()
        log_event(data, "llm", f"{source['name']}{' / ' + args.seller if args.seller else ''}: terms recorded")
    elif args.action == "done":
        source = require_source(data, args.name)
        if args.pages is None or args.pages < 1:
            die("source done requires --pages N (listing pages read, at least 1)")
        source.update(status="done", pages=args.pages, checked_at=today())
    else:
        source = require_source(data, args.name)
        if not args.reason:
            die("source block requires --reason")
        source.update(status="blocked", reason=args.reason, checked_at=today())
        log_event(data, "gate", f"{source['name']}: blocked ({args.reason})")
    if args.note:
        source["note"] = args.note
    save(args.path, data)
    print(source["name"])


def cmd_family(args: argparse.Namespace) -> None:
    data = load(args.path)
    if args.action == "list":
        rows = [f for f in data["families"] if not args.status or f["status"] == args.status]
        if args.json:
            print(json.dumps(rows, ensure_ascii=False, indent=2))
        else:
            for f in rows:
                print(f"{f['name']} {f['status']}")
        return
    if args.action == "add":
        family = find_family(data, args.name)
        if family is None:
            family = {"name": args.name.strip(), "status": "pending", "added_at": today()}
            data["families"].append(family)
    elif args.action == "done":
        family = require_family(data, args.name)
        if not args.via:
            die("family done requires --via (where its sellers were checked)")
        family.update(status="done", via=args.via, checked_at=today())
    else:
        family = require_family(data, args.name)
        if not args.reason:
            die("family skip requires --reason")
        family.update(status="skipped", reason=args.reason, checked_at=today())
    if args.note:
        family["note"] = args.note
    save(args.path, data)
    print(family["name"])


def cmd_saturation(args: argparse.Namespace) -> None:
    data = load(args.path)
    if args.new_rows < 0:
        die("--new-rows must be zero or more")
    data["saturation"].append(
        {"round": len(data["saturation"]) + 1, "new_rows": args.new_rows,
         "note": args.note or "", "at": today()}
    )
    save(args.path, data)
    print(f"round={len(data['saturation'])} new_rows={args.new_rows}")


# ---------------------------------------------------------------- queries


def find_query(data: dict, text: str, kind: str, engine: str) -> dict | None:
    key = (" ".join(text.split()).casefold(), kind, domain_of(engine))
    for query in data["queries"]:
        if (query["text"].casefold(), query["kind"], query["engine"]) == key:
            return query
    return None


def register_query(data: dict, text: str, kind: str = "shopping", engine: str = "google.pl") -> dict:
    if kind not in QUERY_KINDS:
        die(f"query kind must be one of {', '.join(QUERY_KINDS)}")
    query = find_query(data, text, kind, engine)
    if query is None:
        query = {"text": " ".join(text.split()), "kind": kind, "engine": domain_of(engine),
                 "status": "pending", "added_at": now()}
        data["queries"].append(query)
    return query


def cmd_lead(args: argparse.Namespace) -> None:
    """Search cards whose shop address the extractor could not read: add the offer, then close the lead."""
    data = load(args.path)
    if args.action == "list":
        for lead in data["leads"]:
            if not args.pending or lead["status"] == "pending":
                note = f" -> {lead.get('offer') or lead.get('reason', '')}" if lead["status"] != "pending" else ""
                print(f"{lead['n']:3} {lead['status']:7} {lead['text'][:110]}{note}")
        print(f"leads={len(data['leads'])} pending={sum(1 for l in data['leads'] if l['status'] == 'pending')}")
        return
    lead = next((l for l in data["leads"] if l["n"] == args.n), None)
    if lead is None:
        die(f"lead not found: {args.n}")
    if args.offer:
        if not any(e["id"] == args.offer for e in data["entries"]):
            die(f"offer not found: {args.offer}; add the shop URL first (`add`)")
        lead.update(status="done", offer=args.offer)
    elif args.reason:
        lead.update(status="done", reason=args.reason)
    else:
        die("lead done requires --offer offer-NNNN (the row added for it) or --reason")
    save(args.path, data)
    print(f"lead {lead['n']} done")


def cmd_query(args: argparse.Namespace) -> None:
    data = load(args.path)
    if args.action == "list":
        rows = [q for q in data["queries"] if not args.pending or q["status"] == "pending"]
        for q in rows:
            found = f" found={q.get('found', 0)} new={q.get('new', 0)}" if q["status"] == "done" else ""
            print(f"{q['status']:7} {q['engine']} {q['kind']:8} {q['text']}{found}")
        done = sum(1 for q in data["queries"] if q["status"] == "done")
        print(f"queries={len(data['queries'])} done={done} pending={len(data['queries']) - done}")
        return
    if args.action == "batch":
        pending = [q for q in data["queries"] if q["status"] == "pending" and q["engine"] == domain_of(args.engine)]
        if not pending:
            print("no pending queries")
            return
        chosen = pending[:max(1, args.max)]
        country = str(data.get("scope", {}).get("country", "PL")).lower()
        lang = str(data.get("scope", {}).get("lang", "pl")).lower()
        spec = {"engine": f"www.{domain_of(args.engine)}", "hl": lang, "gl": country,
                "queries": [{"text": q["text"], "kind": q["kind"]} for q in chosen]}
        token = base64.urlsafe_b64encode(json.dumps(spec, ensure_ascii=False).encode("utf-8")).decode("ascii").rstrip("=")
        print(f"navigate: about:blank#pr={token}")
        print(f"then: browser_run_code_unsafe filename=<skill-dir>/tools/google_shopping.js "
              f"({len(chosen)} queries, {len(pending) - len(chosen)} left after this batch)")
        for q in chosen:
            print(f"  {q['kind']:8} {q['text']}")
        return
    if not args.text:
        die(f"query {args.action} requires the query text")
    kinds = QUERY_KINDS if args.kind == "both" else (args.kind,)
    for kind in kinds:
        query = register_query(data, args.text, kind, args.engine)
        if args.action == "done":
            query.update(status="done", found=args.found or 0, new=args.new or 0, done_at=now())
    save(args.path, data)
    print(f"{args.action} {args.text} ({', '.join(kinds)})")


# ---------------------------------------------------------------- terms (shops and marketplace sellers)


def terms_for(data: dict, entry: dict) -> tuple[dict, str]:
    """Merged terms for a row: the domain's terms, overridden by its seller's on a marketplace."""
    source = find_source(data, entry.get("raw_url", "")) or {}
    merged = dict(source.get("terms") or {})
    origin = source.get("name", "")
    seller = entry.get("seller")
    if seller and seller in (source.get("sellers") or {}):
        merged.update(source["sellers"][seller])
        origin = f"{origin} / {seller}"
    return merged, origin


def apply_terms(data: dict) -> dict:
    """Copy shop and seller terms onto every row that lacks them, in memory only.

    A membership price (`member_delivery_price`) applies when the row's `program` matches the
    terms' `member_program` and the user holds it (scope.memberships), from `member_free_from`."""
    held = memberships(data)
    for entry in data["entries"]:
        terms, origin = terms_for(data, entry)
        if not terms:
            continue
        own_delivery = entry.get("delivery_price") not in (None, "") or entry.get("delivered_price") not in (None, "")
        inherited = []
        for field in TERM_FIELDS:
            if field.startswith("member_") or entry.get(field) not in (None, ""):
                continue
            if terms.get(field) not in (None, ""):
                entry[field] = terms[field]
                inherited.append(field)
        program = str(entry.get("program") or "").strip().lower()
        member_price = terms.get("member_delivery_price")
        if (program and program == str(terms.get("member_program") or "").strip().lower()
                and program in held and member_price not in (None, "") and not own_delivery):
            bought = purchase(entry, data)
            minimum = Decimal(str(terms.get("member_free_from") or "0").replace(",", "."))
            if bought is not None and bought[1] >= minimum:
                entry["delivery_price"] = member_price
                entry["delivery_note"] = f"{program}: {member_price} from {terms.get('member_free_from') or '0'}"
                entry.pop("delivery_unknown", None)
        if inherited:
            entry["terms_from"] = origin
    return data


def load_resolved(path: Path) -> dict:
    """The ledger with shop and seller terms applied to the rows; used by audit, rank, status and
    the report. Never saved back."""
    return apply_terms(load(path))


# ---------------------------------------------------------------- packages and the browser queue


def browser_bound(data: dict, entry: dict) -> str:
    """Why a pending row must be read in the browser by the main agent, or '' when a worker can
    read it with page fetch."""
    if entry.get("needs_browser"):
        return str(entry["needs_browser"])
    source = find_source(data, entry.get("raw_url", "")) or {}
    if source.get("access") in {"browser", "user"}:
        return f"{source['access']}: {source.get('access_reason', '')}".strip(": ")
    if source.get("access") != "fetch":
        return remembered_access(entry.get("raw_url", ""))
    return ""


def priority(entry: dict) -> tuple:
    """Read the cheapest-looking cards first, so the leaders are verified early and the dashboard
    shows a real ranking while the long tail is still being read."""
    card = search_amount(entry)
    return (card is None, card if card is not None else Decimal(0), entry["id"])


def interleave(rows: list[dict]) -> list[dict]:
    """Round-robin by domain, cheapest first within each domain, so parallel browser tabs hit
    different shops and no shop sees a burst of requests."""
    by_domain: dict[str, list[dict]] = {}
    for row in sorted(rows, key=priority):
        by_domain.setdefault(domain_of(row["raw_url"]), []).append(row)
    queues = sorted(by_domain.values(), key=lambda rows_: priority(rows_[0]))
    ordered = []
    while queues:
        for rows_ in list(queues):
            ordered.append(rows_.pop(0))
            if not rows_:
                queues.remove(rows_)
    return ordered


def cmd_package(args: argparse.Namespace) -> None:
    """Split pending fetch-readable rows into work packages by domain, one per verification agent."""
    data = load(args.path)
    packaged = {i for p in data["packages"] if p.get("state") != "done" for i in p["ids"]}
    by_domain: dict[str, list[dict]] = {}
    browser = 0
    for entry in data["entries"]:
        if entry["status"] != "pending" or entry["id"] in packaged:
            continue
        if browser_bound(data, entry):
            browser += 1
            continue
        by_domain.setdefault(domain_of(entry["raw_url"]), []).append(entry)
    total = sum(len(rows) for rows in by_domain.values())
    if not total:
        print(f"packages=0 offers=0 browser_queue={browser}")
        return
    count = max(1, min(args.max, -(-total // args.per_agent)))
    used = {p["label"] for p in data["packages"]}
    labels = [chr(c) for c in range(ord("A"), ord("Z") + 1) if chr(c) not in used][:count]
    if len(labels) < count:
        die("no package labels left")
    bins = {label: [] for label in labels}
    for domain, rows in sorted(by_domain.items(), key=lambda item: -len(item[1])):
        label = min(bins, key=lambda key: sum(len(r) for _, r in bins[key]))
        bins[label].append((domain, rows))
    args.out_dir.mkdir(parents=True, exist_ok=True)
    for label, groups in bins.items():
        if not groups:
            continue
        groups = [(domain, sorted(rows, key=priority)) for domain, rows in groups]
        ids = [row["id"] for _, rows in groups for row in rows]
        shard = args.out_dir / f"shard-{label}.jsonl"
        package = {"label": label, "domains": [domain for domain, _ in groups], "ids": ids,
                   "shard": str(shard), "state": "open", "created_at": now()}
        data["packages"].append(package)
        for _, rows in groups:
            for row in rows:
                row["package"] = label
        brief = {"label": label, "domains": package["domains"], "shard": str(shard),
                 "scope": data.get("scope", {}),
                 "offers": [{"id": r["id"], "url": r["raw_url"], "title": r.get("title", ""),
                             "search_price": r.get("search_price", "")} for _, rows in groups for r in rows]}
        path = args.out_dir / f"package-{label}.json"
        path.write_text(json.dumps(brief, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"package {label}: {len(ids)} offers, {len(groups)} domains -> {path}")
    log_event(data, "script", f"package: {len([b for b in bins.values() if b])} packages, {total} offers, "
                              f"{browser} to the browser queue")
    save(args.path, data)
    print(f"packages={len([b for b in bins.values() if b])} offers={total} browser_queue={browser}")


def cmd_queue(args: argparse.Namespace) -> None:
    """The browser queue: pending rows that page fetch cannot read, interleaved by domain and
    cheapest first. `--out` writes the next `--limit` rows as the list tools/read_pages.js reads;
    `--terms` lists instead the shops with confirmed offers but no delivery terms yet."""
    data = load(args.path)
    if args.terms:
        confirmed = sorted({domain_of(e["raw_url"]) for e in data["entries"] if e["status"] == "confirmed"})
        missing = [d for d in confirmed if not (find_source(data, d) or {}).get("terms")
                   and not (find_source(data, d) or {}).get("sellers")]
        items = [[f"terms:{d}", f"https://{d}/"] for d in missing]
        for item in items:
            print(f"{item[0]} | {item[1]}")
        print(f"terms_queue={len(items)}")
    else:
        why = {e["id"]: browser_bound(data, e) for e in data["entries"] if e["status"] == "pending"}
        rows = interleave([e for e in data["entries"] if why.get(e["id"])])
        for entry in rows:
            print(f"{entry['id']} | {domain_of(entry['raw_url'])} | {why[entry['id']]} | {entry['raw_url']}")
        print(f"browser_queue={len(rows)}")
        items = [[e["id"], e["raw_url"]] for e in rows]
    if args.out:
        chosen = items[: args.limit] if args.limit else items
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(chosen, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"list={args.out} items={len(chosen)}")


# ---------------------------------------------------------------- run stages, events and status


def cmd_stage(args: argparse.Namespace) -> None:
    data = load(args.path)
    run = data["run"]
    run["stages"][args.stage] = {"state": args.state, "note": args.note or "", "at": now()}
    if args.state == "waiting":
        run["status"] = {"kind": "waiting", "what": args.note or f"{args.stage}: waiting for the user",
                         "why": args.why or "", "since": now()}
        log_event(data, "user", args.note or f"{args.stage}: waiting for the user")
    elif args.state == "failed":
        run["status"] = {"kind": "failed", "what": args.note or f"{args.stage} failed", "why": args.why or "",
                         "since": now()}
        log_event(data, "gate", args.note or f"{args.stage} failed")
    elif args.state == "active":
        run["status"] = {"kind": "running", "what": args.note or args.stage, "why": args.why or "", "since": now()}
        log_event(data, "llm", f"{args.stage}: {args.note or 'started'}")
    elif args.state == "done":
        if args.stage == STAGES[-1]:
            run["status"] = {"kind": "done", "what": args.note or "Done", "why": args.why or "",
                             "link": args.link or "", "since": now()}
        log_event(data, "llm", f"{args.stage}: done" + (f" ({args.note})" if args.note else ""))
    save(args.path, data)
    print(f"{args.stage}={args.state}")


def cmd_event(args: argparse.Namespace) -> None:
    data = load(args.path)
    log_event(data, args.who, args.text)
    save(args.path, data)
    print("ok")


def stage_progress(data: dict) -> dict[str, str]:
    """Counters shown next to each stage, derived from the ledger."""
    q_done = sum(1 for q in data["queries"] if q["status"] == "done")
    leaflets = [s for s in data["sources"] if s.get("kind") == "leaflet"]
    packaged = [e for e in data["entries"] if e.get("package")]
    browser = [e for e in data["entries"] if e.get("needs_browser") or e.get("read_in_browser")]
    confirmed_domains = {domain_of(e["raw_url"]) for e in data["entries"] if e["status"] == "confirmed"}
    with_terms = {d for d in confirmed_domains if (find_source(data, d) or {}).get("terms")}
    return {
        "B1": str(len(data["queries"])) if data["queries"] else "",
        "B2": f"{q_done}/{len(data['queries'])}" if data["queries"] else "",
        "B2b": f"{sum(1 for s in leaflets if s['status'] != 'pending')}/{len(leaflets)}" if leaflets else "",
        "B3": f"{len(data['saturation'])}" if data["saturation"] else "",
        "C1": str(len(data["packages"])) if data["packages"] else "",
        "C2": f"{sum(1 for e in packaged if e['status'] != 'pending')}/{len(packaged)}" if packaged else "",
        "C3": f"{sum(1 for e in browser if e['status'] != 'pending')}/{len(browser)}" if browser else "",
        "D1": f"{len(with_terms)}/{len(confirmed_domains)}" if confirmed_domains else "",
    }


def snapshot(data: dict) -> dict:
    """The dashboard document: everything the run page shows, computed from the ledger."""
    scope = data.get("scope", {})
    run = data["run"]
    entries = data["entries"]
    by_status = {status: sum(1 for e in entries if e["status"] == status) for status in STATUSES}
    progress = stage_progress(data)
    stages = []
    for stage in STAGES:
        info = run["stages"].get(stage, {})
        stages.append({"id": stage, "state": info.get("state", "todo"), "progress": progress.get(stage, ""),
                       "note": info.get("note", "")})
    agents = []
    for package in data["packages"]:
        ids = set(package["ids"])
        done = sum(1 for e in entries if e["id"] in ids and e["status"] != "pending")
        agents.append({"id": package["label"], "domains": package["domains"], "done": done, "total": len(ids)})
    queue = []
    for entry in entries:
        why = browser_bound(data, entry) if entry["status"] == "pending" else (
            entry.get("needs_browser") or "" if entry.get("needs_browser") or entry.get("read_in_browser") else "")
        if not why and not entry.get("read_in_browser"):
            continue
        source = find_source(data, entry["raw_url"]) or {}
        state = ("bad" if source.get("status") == "blocked" else "wait" if source.get("access") == "user"
                 and entry["status"] == "pending" else "todo" if entry["status"] == "pending" else "ok")
        queue.append({"url": entry["raw_url"].split("://", 1)[-1][:80], "why": why or "browser", "state": state})
    leaflets = []
    for s in data["sources"]:
        if s.get("kind") != "leaflet":
            continue
        period, _, found = str(s.get("note", "")).partition(": ")
        if not found:
            period, found = "", period
        nothing = s["status"] == "blocked" or found.strip().lower() in {"none", "brak", ""}
        leaflets.append({"chain": s["name"], "period": period, "found": found or s.get("reason", ""),
                         "state": "run" if s["status"] == "pending" else "none" if nothing else "ok"})
    metric = scope.get("metric") or "effective"
    leaders = []
    for entry in [e for e in entries if e["status"] == "confirmed"]:
        try:
            value = rank_value(entry, metric, data)
        except SystemExit:
            value = None
        if value is not None:
            leaders.append((value, entry))
    leaders.sort(key=lambda pair: pair[0])
    currency = scope.get("currency", "")
    coupons = [t for s in data["sources"] for t in [s.get("terms") or {}, *(s.get("sellers") or {}).values()]
               if t.get("coupon_code")]
    blocked = [s["name"] for s in data["sources"] if s["status"] == "blocked"]
    q_done = sum(1 for q in data["queries"] if q["status"] == "done")
    leaflet_sources = [s for s in data["sources"] if s.get("kind") == "leaflet"]
    run["seq"] = int(run.get("seq", 0)) + 1
    return {
        "run_id": run.get("id", ""), "seq": run["seq"], "lang": scope.get("lang", "pl"),
        "product": scope.get("product", ""),
        "scope": {"market": " · ".join(x for x in (scope.get("country", ""), currency) if x),
                  "channel": scope.get("channel", ""), "metric": metric,
                  "memberships": sorted(memberships(data))},
        "started": run.get("started", ""), "updated": now(), "status": run.get("status", {}),
        "stages": stages,
        "counters": {"queries": [q_done, len(data["queries"])], "candidates": len(entries),
                     "domains": len(data["sources"]), "leaflets": sum(1 for s in leaflet_sources if s["status"] != "pending"),
                     "chains": len(leaflet_sources),
                     "offers": {"confirmed": by_status["confirmed"],
                                "unconfirmed": by_status["unconfirmed"] + by_status["inaccessible"],
                                "rejected": by_status["rejected — evidence"], "pending": by_status["pending"]},
                     "blocked": blocked, "coupons": [len(coupons), sum(1 for t in coupons if t.get("coupon_verified"))]},
        "agents": agents, "browserq": queue[-12:], "leaflets": leaflets,
        "leaders": [{"title": e.get("title", "")[:80], "seller": " · ".join(x for x in (e.get("seller", ""),
                     e.get("delivery_note", "")) if x), "price": f"{money(v)} {currency}".strip(),
                     "pay": pay_text(e, data, currency)} for v, e in leaders[:3]],
        "leaders_metric": metric,
        "log": [[e["at"][11:19], e["who"], e["text"]] for e in reversed(run["events"][-30:])],
    }


def pay_text(entry: dict, data: dict, currency: str) -> str:
    """What the buyer pays for the row, with delivery when known."""
    try:
        effective = rank_value(entry, "effective", data)
    except SystemExit:
        effective = None
    if effective is not None:
        return f"{money(effective)} {currency}".strip() + " z dostawą" * (data.get("scope", {}).get("lang", "pl") == "pl") \
            + " delivered" * (data.get("scope", {}).get("lang", "pl") != "pl")
    bought = purchase(entry, data)
    return f"{money(bought[1])} {currency}".strip() if bought else ""


def write_snapshot(path: Path, out: Path) -> str:
    """Write the dashboard document for the ledger at `path` to `out`; returns its doc id."""
    doc = snapshot(load_resolved(path))
    raw = load(path)
    raw["run"]["seq"] = doc["seq"]
    raw["run"]["pushed"] = {"at": now(), "signature": push_signature(raw)}
    save(path, raw)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return f"{doc['run_id'] or 'run'}-{doc['seq']:04d}"


def cmd_status(args: argparse.Namespace) -> None:
    doc_id = write_snapshot(args.path, args.out)
    print(f"collection=snapshots doc_id={doc_id} file_path={args.out}")


# ---------------------------------------------------------------- dashboard push reminders
# Every command that changes the ledger checks whether the dashboard is due an update: a stage or the
# waiting state changed, rows were imported, or 3 minutes passed. Then it writes the snapshot file and
# prints the exact ArtifactData call, so the model does not have to remember it.

DASHBOARD_CONFIG = Path(os.environ.get("PRICE_RESEARCH_DASHBOARD",
                                       Path.home() / ".claude" / "price-research" / "dashboard.json"))
PUSH_EVERY_S = 180
MUTATING = {"add", "set", "import", "import-console", "query", "lead", "source", "family", "package",
            "saturation", "stage", "event", "audit"}


def push_signature(data: dict) -> str:
    stages = ",".join(f"{k}:{v.get('state')}" for k, v in sorted(data["run"]["stages"].items()))
    status = data["run"].get("status", {})
    rows = ",".join(f"{state}:{sum(1 for e in data['entries'] if e['status'] == state)}" for state in STATUSES)
    done = sum(1 for q in data["queries"] if q["status"] == "done")
    return f"{stages}|{status.get('kind')}|{status.get('what')}|{rows}|{done}/{len(data['queries'])}"


def maybe_push(path: Path, command: str) -> None:
    if not path.exists():
        return
    data = load(path)
    pushed = data["run"].get("pushed") or {}
    signature = push_signature(data)
    try:
        age = (datetime.now() - datetime.fromisoformat(pushed["at"])).total_seconds()
    except (KeyError, ValueError):
        age = None
    if signature == pushed.get("signature"):
        return
    if age is not None and age < PUSH_EVERY_S and command not in {"stage", "import", "import-console", "package"}:
        return
    out = path.with_suffix("") / "snapshot.json"
    doc_id = write_snapshot(path, out)
    try:
        url = json.loads(DASHBOARD_CONFIG.read_text(encoding="utf-8")).get("url", "")
    except (OSError, json.JSONDecodeError):
        url = ""
    target = f"url={url} " if url else "url=<dashboard url from ~/.claude/price-research/dashboard.json> "
    # stderr, so `$(price_ledger.py add …)` still captures only the row id.
    print(f"DASHBOARD: push this update now, before the next step -> ArtifactData action=set {target}"
          f"collection=snapshots doc_id={doc_id} file_path={out}", file=sys.stderr)



# ---------------------------------------------------------------- audit and rank


def counts(data: dict) -> dict[str, int]:
    result = {status: 0 for status in STATUSES}
    for entry in data["entries"]:
        status = entry.get("status")
        result[status] = result.get(status, 0) + 1
    result["discovered"] = len(data["entries"])
    result["processed"] = sum(
        value for key, value in result.items() if key not in {"pending", "discovered", "processed"}
    )
    result["sources"] = len(data["sources"])
    result["sources_done"] = sum(1 for s in data["sources"] if s["status"] == "done")
    result["families"] = len(data["families"])
    return result


def validate_entries(data: dict) -> list[str]:
    errors = []
    seen_raw = set()
    seen_ids = set()
    for entry in data["entries"]:
        entry_id = entry.get("id")
        raw_url = entry.get("raw_url")
        status = entry.get("status")
        if not entry_id or entry_id in seen_ids:
            errors.append(f"duplicate or missing id: {entry_id!r}")
        seen_ids.add(entry_id)
        if not raw_url or raw_url in seen_raw:
            errors.append(f"duplicate or missing raw_url: {raw_url!r}")
        seen_raw.add(raw_url)
        if status not in STATUSES:
            errors.append(f"{entry_id}: invalid status: {status!r}")
            continue
        if status == "pending":
            errors.append(f"{entry_id}: still pending")
        if status in {"unconfirmed", "inaccessible", "rejected — evidence"} and not entry.get(
            "reason"
        ):
            errors.append(f"{entry_id}: {status} requires reason")
        if status == "confirmed":
            required = ("title", "item_price", "seller", "stock_status", "evidence_url", "checked_at")
            for field in required:
                if entry.get(field) in (None, ""):
                    errors.append(f"{entry_id}: confirmed requires {field}")
            errors += checkout_fact_errors(entry)
        errors += price_errors(entry)
        errors += promo_errors(entry)
        errors += multipack_errors(entry)
    return errors


# Facts a buyer needs besides the price. Each confirmed row carries one of the fields of every group.
CHECKOUT_FACTS = (
    (("delivery_price", "delivered_price", "delivery_unknown"),
     "delivery cost (`delivery_price` or `delivered_price`), or `delivery_unknown` with the reason"),
    (("free_delivery_threshold",),
     "`free_delivery_threshold` (order value for free delivery, `none` or `unknown`)"),
    (("coupon_checked",),
     "`coupon_checked` (where discount codes were searched and what was found)"),
    (("image_url", "image_unavailable"),
     "`image_url` (product photo), or `image_unavailable` with the reason"),
)
THRESHOLD_WORDS = {"none", "unknown"}


def checkout_fact_errors(entry: dict) -> list[str]:
    entry_id = entry.get("id")
    errors = []
    for fields, label in CHECKOUT_FACTS:
        if all(entry.get(field) in (None, "") for field in fields):
            errors.append(f"{entry_id}: confirmed requires {label}")
    threshold = entry.get("free_delivery_threshold")
    if threshold not in (None, "") and str(threshold).strip().lower() not in THRESHOLD_WORDS:
        try:
            Decimal(str(threshold).replace(",", "."))
        except (InvalidOperation, ValueError):
            errors.append(f"{entry_id}: free_delivery_threshold must be an amount, `none` or `unknown`, "
                          f"not {threshold!r}")
    image = entry.get("image_url")
    if image not in (None, "") and urlsplit(str(image)).scheme not in {"http", "https"}:
        errors.append(f"{entry_id}: image_url must be an http(s) URL, not {image!r}")
    return errors


def validate_search(data: dict) -> list[str]:
    searched = [s for s in data["sources"] if s.get("kind") == "search" and s["status"] == "done"]
    if searched or any(q["status"] == "done" for q in data["queries"]):
        return []
    return ["no search engine searched: run the Google Shopping and web results in the browser with "
            "tools/google_shopping.js and import them (`import-console`)"]


SEARCH_PRICE = re.compile(r"(\d[\d\s\u00a0.]*(?:,\d{1,2})?|\d+(?:\.\d{1,2})?)")


def search_amount(entry: dict) -> Decimal | None:
    """The price shown on the search card, as a number; a hint only, never a ranked price."""
    match = SEARCH_PRICE.search(str(entry.get("search_price") or ""))
    if not match:
        return None
    text = match[1].replace("\u00a0", "").replace(" ", "")
    text = text.replace(".", "").replace(",", ".") if "," in text else text
    try:
        return Decimal(text)
    except InvalidOperation:
        return None


def price_errors(entry: dict) -> list[str]:
    """Prices are read by a model from the page, quoted, and checked against the search card."""
    entry_id, status = entry.get("id"), entry.get("status")
    errors = []
    if status == "confirmed" and not entry.get("price_quote"):
        errors.append(f"{entry_id}: confirmed requires price_quote (the price text exactly as the page shows "
                      "it, with the old price and the 30-day low when shown)")
    card, item = search_amount(entry), decimal(entry, "item_price")
    if status != "pending" and card is not None and item is not None and card > 0 \
            and abs(item - card) / card > Decimal("0.01") and not entry.get("price_note"):
        errors.append(f"{entry_id}: page price {item} differs from the search card {entry.get('search_price')}; "
                      "read the page again (browser) and explain the difference in price_note")
    reason = str(entry.get("reason") or "").lower()
    if status in {"unconfirmed", "rejected — evidence"} and card is not None and not entry.get("price_quote") \
            and re.search(r"\b(price|cen[aąy]|cenę)\b", reason):
        errors.append(f"{entry_id}: set aside over the price without price_quote; read the price on the page "
                      "in the browser and quote it")
    return errors


def validate_coverage(data: dict) -> list[str]:
    errors = []
    for lead in data.get("leads", []):
        if lead["status"] == "pending":
            errors.append(f"lead {lead['n']}: search card without a shop address ({lead['text'][:60]}…); open it in "
                          "the browser, `add` the offer and `lead done N --offer ID`, or `--reason`")
    for query in data["queries"]:
        if query["status"] == "pending":
            errors.append(f"query {query['engine']} {query['kind']} {query['text']!r}: not run")
    for source in data["sources"]:
        if source.get("kind") in LISTING_KINDS and source["status"] == "pending":
            errors.append(f"source {source['name']} [{source['kind']}]: not read (read every page, then "
                          "`source done`, or `source block` with the reason)")
    confirmed_domains = sorted({domain_of(e["raw_url"]) for e in data["entries"] if e["status"] == "confirmed"})
    for domain in confirmed_domains:
        source = find_source(data, domain) or {}
        if not source.get("terms") and not source.get("sellers"):
            errors.append(f"source {domain}: no delivery and coupon terms (`source terms {domain} --field …`)")
    if not data["families"]:
        errors.append("no product families registered (`family add`)")
    for family in data["families"]:
        if family["status"] == "pending":
            errors.append(f"family {family['name']}: sellers not checked (`family done --via`)")
    if not data["saturation"]:
        errors.append("no saturation round recorded (`saturation --new-rows N`)")
    elif data["saturation"][-1]["new_rows"] > 0:
        errors.append(f"last saturation round found {data['saturation'][-1]['new_rows']} new rows; "
                      "process them and run another round")
    return errors


def validate(data: dict) -> list[str]:
    return validate_entries(data) + validate_search(data) + validate_coverage(data)


def cmd_audit(args: argparse.Namespace) -> None:
    data = load_resolved(args.path)
    result = counts(data)
    errors = validate(data)
    output = {"counts": result, "errors": errors, "ok": not errors}
    if args.json:
        print(json.dumps(output, ensure_ascii=False, indent=2))
    else:
        print(" ".join(f"{key}={value}" for key, value in result.items()))
        for error in errors:
            print(f"ERROR {error}")
        if not errors:
            print("OK")
    raw = load(args.path)
    log_event(raw, "gate" if errors else "script", f"audit: {len(errors)} errors" if errors else "audit: OK")
    save(args.path, raw)
    if errors:
        raise SystemExit(1)


def decimal(entry: dict, field: str) -> Decimal | None:
    value = entry.get(field)
    if value in (None, ""):
        return None
    try:
        return Decimal(str(value).replace(",", "."))
    except (InvalidOperation, ValueError):
        die(f"{entry.get('id')}: invalid decimal {field}={value!r}")


def base_unit(entry: dict) -> tuple[str, Decimal]:
    """Base unit and conversion factor of the row's quantity_unit. A missing unit means the
    quantity is already in the base unit; the label then comes from scope.unit or 'unit'."""
    raw = str(entry.get("quantity_unit") or "").strip().lower().rstrip(".")
    if not raw:
        return "", Decimal("1")
    if raw not in UNITS:
        die(f"{entry.get('id')}: unknown quantity_unit {raw!r}; use one of {', '.join(sorted(UNITS))}")
    return UNITS[raw]


def delivery_cost(entry: dict) -> Decimal | None:
    delivery = decimal(entry, "delivery_price")
    if delivery is not None:
        return delivery
    delivered = decimal(entry, "delivered_price")
    item = decimal(entry, "item_price")
    if delivered is not None and item is not None:
        return delivered - item
    return None


# ---------------------------------------------------------------- promotions
# A multi-buy or conditional promotion is stored as a mechanic, never as a hand-computed price:
#   promo            2+1 | 1+1 (pay N, get N+M) · second:-50% | second:2.00 (second pack at a
#                    discount or a fixed price) · each:3@9.89 (each pack costs X when buying N)
#                    · price:10.99 (one pack at a promotional price)
#   promo_requires   none | app:<name> | card:<name> | membership:<name> | coupon:<name>
#   item_price       one pack at the regular price, quantity_value is one pack
# The tool computes the packs to buy and the total paid; rankings use them when the condition
# kind is allowed by scope.conditions (default: app, card, coupon; membership is excluded).

PROMO_KINDS = ("app", "card", "coupon", "membership")
DEFAULT_CONDITIONS = ("app", "card", "coupon")
PROMO_HINT = re.compile(
    r"(\b\d\s*\+\s*\d\b|\bdrug\w*\s+(za|-|\d|ta[ńn]sz)|\bsecond\b|\bgratis\b|\bprzy\s+zakupie\s+\d|"
    r"\bkup\s+\d|\bbuy\s+\d)", re.IGNORECASE)
CONDITION_HINT = re.compile(
    r"(aplikacj|\bapp\b|lidl\s*plus|z\s+kart[aą]|kart[aąy]\s+(lojal|moja|klubow)|kupon\w*\s+w\s+aplik|"
    r"loyalty|member\s*price)", re.IGNORECASE)


def promo_requires(entry: dict) -> tuple[str, str]:
    """(kind, name) of the promotion's condition; ("", "") when it needs nothing."""
    raw = str(entry.get("promo_requires") or "").strip()
    if not raw or raw.lower() == "none":
        return "", ""
    kind, _, name = raw.partition(":")
    return kind.strip().lower(), name.strip()


def allowed_conditions(data: dict | None) -> set[str]:
    conditions = (data or {}).get("scope", {}).get("conditions")
    if conditions is None:
        return set(DEFAULT_CONDITIONS)
    if isinstance(conditions, str):
        conditions = [part.strip() for part in conditions.split(",")]
    return {str(part).strip().lower() for part in conditions if str(part).strip()}


def promo_terms(entry: dict) -> tuple[int, Decimal] | None:
    """(packs bought, total paid) for the row's promo mechanic; None without a promo.
    Dies on a mechanic it cannot read, so a typo never ranks silently at the shelf price."""
    raw = str(entry.get("promo") or "").strip().lower().replace(" ", "").replace(",", ".")
    if not raw or raw == "none":
        return None
    item = decimal(entry, "item_price")
    if item is None:
        die(f"{entry.get('id')}: promo needs item_price (one pack at the regular price)")
    try:
        if match := re.fullmatch(r"(\d+)\+(\d+)", raw):
            paid, free = int(match[1]), int(match[2])
            return paid + free, item * paid
        if match := re.fullmatch(r"second:-(\d+(?:\.\d+)?)%", raw):
            second = (item * (100 - Decimal(match[1])) / 100).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            return 2, item + second
        if match := re.fullmatch(r"second:(\d+(?:\.\d+)?)", raw):
            return 2, item + Decimal(match[1])
        if match := re.fullmatch(r"each:(\d+)@(\d+(?:\.\d+)?)", raw):
            packs = int(match[1])
            return packs, Decimal(match[2]) * packs
        if match := re.fullmatch(r"price:(\d+(?:\.\d+)?)", raw):
            return 1, Decimal(match[1])
    except InvalidOperation:
        pass
    die(f"{entry.get('id')}: unreadable promo {entry.get('promo')!r}; use N+M, second:-P%, "
        "second:X, each:N@X or price:X")


def promo_counted(entry: dict, data: dict | None) -> bool:
    if promo_terms(entry) is None:
        return False
    kind, _ = promo_requires(entry)
    return not kind or kind in allowed_conditions(data)


def purchase(entry: dict, data: dict | None = None) -> tuple[int, Decimal] | None:
    """(packs, total paid) the ranking uses: the promo when counted, else one pack at item_price."""
    if promo_counted(entry, data):
        return promo_terms(entry)
    item = decimal(entry, "item_price")
    return (1, item) if item is not None else None


# Titles that read like a multipack: "6x50 ml", "6 x 50ml", "2x Old Spice", "50 ml x 6", "3 szt.",
# "6 sztuk", "4-pak", "zestaw 2 x", "pack of 6". One item ("1 szt.") is not a multipack.
_N = r"(?:[2-9]|[1-9]\d)"
MULTIPACK_HINT = re.compile(
    rf"(?<![\d.,]){_N}\s*[x×](?=\s|\d|$)|\d\s*(?:ml|g|gr)\s*[x×]\s*{_N}\b|(?<![\d.,]){_N}\s*-?\s*"
    rf"(?:szt\b|szt\.|sztuk|sztuki|pak\b|pack\b|pak\.|opak)|\bpack\s+of\s+{_N}\b|\b{_N}\s*-?\s*pack\b",
    re.IGNORECASE)


def pack_count(entry: dict) -> Decimal:
    """Identical items in one pack (6 for a 6 x 50 ml set); 1 when not set."""
    value = decimal(entry, "pack_count")
    return value if value is not None and value > 0 else Decimal(1)


def multipack_errors(entry: dict) -> list[str]:
    entry_id = entry.get("id")
    value = entry.get("pack_count")
    if value not in (None, ""):
        count = decimal(entry, "pack_count")
        if count is None or count < 1 or count != count.to_integral_value():
            return [f"{entry_id}: pack_count must be a whole number of items, at least 1, not {value!r}"]
        return []
    if entry.get("status") != "confirmed" or entry.get("pack_none"):
        return []
    text = " ".join(str(entry.get(key) or "") for key in ("title", "variant"))
    match = MULTIPACK_HINT.search(text)
    if match:
        return [f"{entry_id}: title reads like a multipack ({match[0].strip()!r}) but no `pack_count` is set; "
                "set pack_count=<items in the pack> with quantity_value as one item, or pack_none=<why it is "
                "one item>"]
    return []


def promo_errors(entry: dict) -> list[str]:
    entry_id = entry.get("id")
    errors = []
    kind, name = promo_requires(entry)
    if kind and kind not in PROMO_KINDS:
        errors.append(f"{entry_id}: promo_requires kind {kind!r} unknown; use none or one of "
                      f"{', '.join(PROMO_KINDS)} as kind:name")
    elif kind and not name:
        errors.append(f"{entry_id}: promo_requires needs a name, e.g. app:Lidl Plus")
    if entry.get("promo") not in (None, ""):
        try:
            promo_terms(entry)
        except SystemExit:
            errors.append(f"{entry_id}: unreadable promo {entry.get('promo')!r}")
        return errors
    if entry.get("promo_none"):
        return errors
    text = " ".join(str(entry.get(key) or "") for key in ("title", "variant", "coupon_note", "stock_status"))
    if entry.get("status") == "confirmed" and PROMO_HINT.search(text):
        errors.append(f"{entry_id}: text describes a multi-buy or conditional promotion but no `promo` is set; "
                      "store the mechanic (promo=2+1, second:-50%, each:3@9.89, price:X) with item_price "
                      "as one pack, or set promo_none=<why it does not apply>")
    reason = str(entry.get("reason") or "")
    if entry.get("status") in {"unconfirmed", "rejected — evidence"} and CONDITION_HINT.search(reason) \
            and kind != "membership":
        errors.append(f"{entry_id}: set aside for an app or loyalty-card condition; a promotion behind an app "
                      "or card is still an offer: confirm it with promo + promo_requires=app:<name> (it is "
                      "ranked when scope.conditions allows the kind), or set promo_none=<why not>")
    return errors


def rank_value(entry: dict, metric: str, data: dict | None = None) -> Decimal | None:
    bought = purchase(entry, data)
    if bought is None:
        return None
    packs, total = bought
    item = total / packs
    if metric == "item":
        return item
    if metric == "delivered":
        delivery = delivery_cost(entry)
        return total + delivery if delivery is not None else None
    if metric in {"unit", "active"}:
        field = "quantity_value" if metric == "unit" else "active_quantity_value"
        quantity = decimal(entry, field)
        if quantity is None or quantity <= 0:
            return None
        _, factor = base_unit(entry)
        return total / (quantity * packs * pack_count(entry) * factor)
    if metric in {"effective", "piece"}:
        final = decimal(entry, "final_price")
        if final is None:
            delivery = delivery_cost(entry)
            if delivery is None:
                return None
            coupon = decimal(entry, "coupon_price")
            final = (coupon if coupon is not None else total) + delivery
        return final if metric == "effective" else final / (packs * pack_count(entry))
    die(f"unsupported metric: {metric}")


def money(value: Decimal) -> str:
    return str(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def unit_label(entry: dict, data: dict) -> str:
    return base_unit(entry)[0] or data.get("scope", {}).get("unit", "unit")


def ranking(data: dict, metric: str, group: str | None = None) -> tuple[list[dict], list[str], str]:
    """Rank confirmed rows by metric. Returns (rows, ids missing the metric, unit label).

    Unit-based metrics never compare across base units (kg against l): the rows are ranked within
    one unit group, `group` or the largest one. The other groups' ids are in
    data['_unit_excluded'][metric] = {unit: [ids]} for the caller to report; they are not missing."""
    confirmed = [entry for entry in data["entries"] if entry["status"] == "confirmed"]
    ranked, missing, groups = [], [], {}
    for entry in confirmed:
        value = rank_value(entry, metric, data)
        if value is None:
            missing.append(entry["id"])
            continue
        ranked.append((value, entry))
        if metric in {"unit", "active"}:
            groups.setdefault(unit_label(entry, data), []).append(entry["id"])
    units = set(groups)
    if len(groups) > 1 or group:
        if group and group not in groups:
            die(f"ranking blocked; no {metric} rows in unit group {group!r} (groups: {', '.join(sorted(groups))})")
        chosen = group or max(sorted(groups), key=lambda key: len(groups[key]))
        ranked = [(v, e) for v, e in ranked if unit_label(e, data) == chosen]
        data.setdefault("_unit_excluded", {})[metric] = {k: ids for k, ids in groups.items() if k != chosen}
        units = {chosen}
    ranked.sort(key=lambda pair: (pair[0], pair[1]["id"]))
    best = ranked[0][0] if ranked else None
    rows = []
    for index, (value, entry) in enumerate(ranked, start=1):
        delta = value - best
        rows.append({
            "rank": index,
            "id": entry["id"],
            "title": entry["title"],
            "seller": entry.get("seller", ""),
            "value": money(value),
            "delta": money(delta),
            "delta_pct": str((delta / best * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
            if best else "0",
            "item_price": entry["item_price"],
            "packs": purchase(entry, data)[0],
            "pack_count": str(pack_count(entry).normalize()),
            "total": money(purchase(entry, data)[1]),
            "promo": entry.get("promo", "") if promo_counted(entry, data) else "",
            "promo_requires": entry.get("promo_requires", "") if promo_counted(entry, data) else "",
            "raw_url": entry["raw_url"],
        })
    return rows, missing, (units.pop() if units else "")


def require_rankable(data: dict) -> None:
    errors = validate(data)
    if errors:
        die("ranking blocked; run audit first and resolve: " + "; ".join(errors[:3]))
    if not any(entry["status"] == "confirmed" for entry in data["entries"]):
        die("ranking blocked; no confirmed offers")


def cmd_rank(args: argparse.Namespace) -> None:
    data = load_resolved(args.path)
    require_rankable(data)
    output, missing, unit = ranking(data, args.metric, args.unit_group)
    if missing:
        die(f"ranking blocked; metric {args.metric} missing for: {', '.join(missing)}")
    excluded = data.get("_unit_excluded", {}).get(args.metric, {})
    if args.json:
        print(json.dumps(output, ensure_ascii=False, indent=2))
    else:
        currency = data.get("scope", {}).get("currency", "")
        suffix = f" {currency}" if currency else ""
        if unit:
            suffix += f"/{unit}"
        for row in output:
            delta = f" (+{row['delta']}, +{row['delta_pct']}%)" if row["rank"] > 1 else ""
            pack = f" [{row['pack_count']}x]" if row["pack_count"] != "1" else ""
            print(f"{row['rank']}. {row['title']}{pack} | {row['seller']} | {row['value']}{suffix}{delta} "
                  f"| {row['raw_url']}")
        for other, ids in sorted(excluded.items()):
            print(f"not in this ranking (unit group {other}; rank with --unit-group {other}): {', '.join(ids)}")


# ---------------------------------------------------------------- CLI


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = root.add_subparsers(dest="command", required=True)

    init = sub.add_parser("init", help="create empty ledger")
    init.add_argument("path", type=Path)
    init.add_argument("--scope", help="scope JSON object: product, country, currency, metric, memberships…")
    init.add_argument("--run-id", help="run id for the dashboard (default: from the file name)")
    init.set_defaults(func=cmd_init)

    add = sub.add_parser("add", help="add one discovered offer URL")
    add.add_argument("path", type=Path)
    add.add_argument("--source", required=True)
    add.add_argument("--url", required=True)
    add.add_argument("--title", default="")
    add.add_argument("--product-id")
    add.add_argument("--variant")
    add.set_defaults(func=cmd_add)

    update = sub.add_parser("set", help="update one offer")
    update.add_argument("path", type=Path)
    update.add_argument("--id", required=True, action="append",
                        help="row id; repeat it or give a comma list to update many rows the same way")
    update.add_argument("--status", choices=STATUSES)
    update.add_argument("--reason")
    update.add_argument("--field", action="append", default=[], help="key=value; repeatable")
    update.set_defaults(func=cmd_set)

    rows = sub.add_parser("rows", help="compact row list for triage (id | card | domain | title)")
    rows.add_argument("path", type=Path)
    rows.add_argument("--status", choices=STATUSES)
    rows.add_argument("--match", help="regular expression on title and variant, case-insensitive")
    rows.add_argument("--domain")
    rows.add_argument("--width", type=int, default=110)
    rows.set_defaults(func=cmd_rows)

    imp = sub.add_parser("import", help="import a JSONL shard of offers, sources and families")
    imp.add_argument("path", type=Path)
    imp.add_argument("shard", type=Path, nargs="+", help="one or more JSONL shard files (parts)")
    imp.set_defaults(func=cmd_import)

    console = sub.add_parser("import-console",
                             help="import offers printed by tools/google_shopping.js to the browser console")
    console.add_argument("path", type=Path)
    console.add_argument("logs", nargs="*", type=Path,
                         help=f"console log files or folders (default {DEFAULT_CONSOLE_DIR})")
    console.add_argument("--batch", required=True, help="batch id the script returned")
    console.add_argument("--expect", type=int, help="offer count the script returned; a mismatch imports nothing")
    console.set_defaults(func=cmd_import_console)

    source = sub.add_parser("source", help="track shops, aggregators and marketplaces to search")
    source.add_argument("action", choices=("add", "done", "block", "list", "access", "terms"))
    source.add_argument("path", type=Path)
    source.add_argument("name", nargs="?", help="domain, e.g. sport-max.pl")
    source.add_argument("--kind", choices=SOURCE_KINDS)
    source.add_argument("--owner", help="worker label in deep mode")
    source.add_argument("--url", help="listing or search URL used")
    source.add_argument("--pages", type=int, help="listing pages read (done)")
    source.add_argument("--reason", help="why blocked, or why the domain needs the browser or the user")
    source.add_argument("--mode", choices=ACCESS_MODES, help="access: fetch, browser or user")
    source.add_argument("--seller", help="terms: a marketplace seller instead of the whole domain")
    source.add_argument("--field", action="append", default=[], help="terms: key=value; repeatable")
    source.add_argument("--note")
    source.add_argument("--status", choices=SOURCE_STATUSES, help="filter for list")
    source.add_argument("--json", action="store_true")
    source.set_defaults(func=cmd_source)

    family = sub.add_parser("family", help="track product families whose sellers must be checked")
    family.add_argument("action", choices=("add", "done", "skip", "list"))
    family.add_argument("path", type=Path)
    family.add_argument("name", nargs="?")
    family.add_argument("--via", help="where sellers were checked (done)")
    family.add_argument("--reason", help="why skipped")
    family.add_argument("--note")
    family.add_argument("--status", choices=FAMILY_STATUSES, help="filter for list")
    family.add_argument("--json", action="store_true")
    family.set_defaults(func=cmd_family)

    query = sub.add_parser("query", help="track search engine queries")
    query.add_argument("action", choices=("add", "done", "list", "batch"))
    query.add_argument("path", type=Path)
    query.add_argument("text", nargs="?")
    query.add_argument("--kind", choices=(*QUERY_KINDS, "both"), default="shopping",
                       help="add: shopping (default) or both for the few core product names")
    query.add_argument("--max", type=int, default=6, help="batch: queries per extractor run")
    query.add_argument("--engine", default="google.pl")
    query.add_argument("--found", type=int)
    query.add_argument("--new", type=int)
    query.add_argument("--pending", action="store_true")
    query.set_defaults(func=cmd_query)

    lead = sub.add_parser("lead", help="search cards the extractor could not resolve to a shop URL")
    lead.add_argument("action", choices=("list", "done"))
    lead.add_argument("path", type=Path)
    lead.add_argument("n", nargs="?", type=int)
    lead.add_argument("--offer")
    lead.add_argument("--reason")
    lead.add_argument("--pending", action="store_true")
    lead.set_defaults(func=cmd_lead)

    package = sub.add_parser("package", help="split pending rows into work packages for verification agents")
    package.add_argument("path", type=Path)
    package.add_argument("--out-dir", type=Path, required=True)
    package.add_argument("--per-agent", type=int, default=30)
    package.add_argument("--max", type=int, default=8)
    package.set_defaults(func=cmd_package)

    queue = sub.add_parser("queue", help="list pending rows the main agent must read in the browser")
    queue.add_argument("path", type=Path)
    queue.add_argument("--out", type=Path, help="write the list for tools/read_pages.js (JSON [[id, url], …])")
    queue.add_argument("--limit", type=int, help="with --out: only the first N rows")
    queue.add_argument("--terms", action="store_true",
                       help="list shops with confirmed offers but no delivery terms (homepage URLs)")
    queue.set_defaults(func=cmd_queue)

    stage = sub.add_parser("stage", help="set a run stage for the dashboard")
    stage.add_argument("path", type=Path)
    stage.add_argument("stage", choices=STAGES)
    stage.add_argument("state", choices=STAGE_STATES)
    stage.add_argument("--note", help="what is happening, e.g. 'CAPTCHA on allegro.pl'")
    stage.add_argument("--why", help="what the user should do or why it stopped")
    stage.add_argument("--link", help="E3 done: the report URL")
    stage.set_defaults(func=cmd_stage)

    event = sub.add_parser("event", help="add one line to the run log")
    event.add_argument("path", type=Path)
    event.add_argument("--who", choices=EVENT_WHO, default="llm")
    event.add_argument("--text", required=True)
    event.set_defaults(func=cmd_event)

    status = sub.add_parser("status", help="write the dashboard snapshot JSON")
    status.add_argument("path", type=Path)
    status.add_argument("--out", type=Path, required=True)
    status.set_defaults(func=cmd_status)

    saturation = sub.add_parser("saturation", help="record a saturation search round")
    saturation.add_argument("path", type=Path)
    saturation.add_argument("--new-rows", type=int, required=True)
    saturation.add_argument("--note")
    saturation.set_defaults(func=cmd_saturation)

    audit = sub.add_parser("audit", help="validate completeness and coverage")
    audit.add_argument("path", type=Path)
    audit.add_argument("--json", action="store_true")
    audit.set_defaults(func=cmd_audit)

    rank = sub.add_parser("rank", help="rank confirmed offers")
    rank.add_argument("path", type=Path)
    rank.add_argument("--metric", choices=METRICS, required=True)
    rank.add_argument("--unit-group", help="unit and active metrics: rank this base-unit group (kg, l, pcs …)")
    rank.add_argument("--json", action="store_true")
    rank.set_defaults(func=cmd_rank)
    return root


def main() -> None:
    args = parser().parse_args()
    if args.command in MUTATING and not (args.command in {"query", "lead", "source", "family"} and args.action == "list"):
        try:
            run_command(args)
        except SystemExit as exc:
            if exc.code in (None, 0, 1):
                maybe_push(args.path, args.command)
            raise
        maybe_push(args.path, args.command)
        return
    run_command(args)


def run_command(args: argparse.Namespace) -> None:
    if args.command in {"source", "family"} and args.action != "list" and not args.name:
        die(f"{args.command} {args.action} requires a name")
    args.func(args)


if __name__ == "__main__":
    main()
