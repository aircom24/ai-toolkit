#!/usr/bin/env python3
"""Small, deterministic ledger for price research.

Usage:
  price_ledger.py init <ledger.json> [--scope JSON]
  price_ledger.py add <ledger.json> --source S --url URL [--title T] [--product-id ID] [--variant V]
  price_ledger.py set <ledger.json> --id offer-0001 [--status S] [--reason R] [--field key=value ...]
  price_ledger.py import <ledger.json> <shard.jsonl>
  price_ledger.py source add|done|block|list <ledger.json> ...
  price_ledger.py family add|done|skip|list <ledger.json> ...
  price_ledger.py saturation <ledger.json> --new-rows N [--note TEXT]
  price_ledger.py audit <ledger.json> [--json]
  price_ledger.py rank <ledger.json> --metric item|delivered|unit|effective|active [--json]

Metrics (confirmed rows only):
  item       item_price
  delivered  delivered_price, or item_price + delivery_price
  unit       item_price per base unit of quantity_value + quantity_unit (g, kg, ml, l, pcs, m ...)
  active     item_price per base unit of active_quantity_value (same unit as quantity_unit),
             e.g. price per kg of protein
  effective  final_price, or (coupon_price or item_price) + delivery cost: what the user pays

Promotions: a multi-buy or conditional deal is stored as `promo` (2+1, 1+1, second:-50%,
second:2.00, each:3@9.89, price:10.99) with `promo_requires` (none, app:<name>, card:<name>,
coupon:<name>, membership:<name>) and item_price as one pack at the regular price. The tool
computes packs and total; every metric then uses the total paid for the bundle (unit: per base
unit of all packs) when the condition kind is in scope.conditions (default app, card, coupon).
The audit fails when a confirmed row describes such a deal in its text without `promo`, and when
a row is set aside for an app or loyalty-card condition (`promo_none=<why>` overrides both).

Search gate (every depth):
  - at least one source of kind `search` (a search engine such as google.pl, read in a
    browser: Shopping results and web results) is `done`. Searches are the primary discovery
    source; a ledger built only from shops and aggregators fails the audit.

Coverage gates (scope.depth "standard" or "deep"; default "standard"; "quick" skips them):
  - every source (shop domain, aggregator, marketplace) is done or blocked; `add` registers
    the domain of every new URL as a pending source automatically;
  - every product family is done (its sellers were checked) or skipped with a reason;
  - the last saturation round found no new rows.

Exit codes: 0 success, 1 audit found errors, 2 invalid input or blocked ranking.

No network access. Search/browser tools provide evidence; this tool stores,
audits, and ranks the resulting offer records.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from typing import NoReturn
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

STATUSES = ("pending", "confirmed", "unconfirmed", "inaccessible", "rejected — evidence")
SOURCE_KINDS = ("search", "shop", "aggregator", "marketplace", "brand")
SOURCE_STATUSES = ("pending", "done", "blocked")
FAMILY_STATUSES = ("pending", "done", "skipped")
DEPTHS = ("quick", "standard", "deep")
TRACKING_PARAMS = {"fbclid", "gclid", "msclkid"}
OFFER_KEYS = {"url", "source", "title", "product_id", "variant"}
METRICS = ("item", "delivered", "unit", "effective", "active")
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
    return data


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


def depth(data: dict) -> str:
    return data.get("scope", {}).get("depth", "standard")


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
    """Append an offer row; return None when the exact URL is already in the ledger."""
    canonical = canonical_url(raw_url)
    if any(entry.get("raw_url") == raw_url for entry in data["entries"]):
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
    if scope.get("depth", "standard") not in DEPTHS:
        die(f"scope.depth must be one of {', '.join(DEPTHS)}")
    save(
        args.path,
        {
            "schema_version": 2,
            "created_at": today(),
            "scope": scope,
            "entries": [],
            "sources": [],
            "families": [],
            "saturation": [],
        },
    )
    print(args.path)


def cmd_add(args: argparse.Namespace) -> None:
    data = load(args.path)
    try:
        entry = new_entry(data, args.url, args.source, args.title, args.product_id, args.variant)
    except ValueError as exc:
        die(str(exc))
    if entry is None:
        existing = next(e for e in data["entries"] if e.get("raw_url") == args.url)
        die(f"exact URL already exists: {existing['id']}")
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
    data = load(args.path)
    entry = find_entry(data, args.id)
    if args.status:
        entry["status"] = args.status
    if args.reason:
        entry["reason"] = args.reason
    apply_fields(entry, args.field)
    entry["updated_at"] = today()
    save(args.path, data)
    print(entry["id"])


# ---------------------------------------------------------------- import


def read_shard(path: Path) -> list[tuple[int, dict]]:
    if not path.exists():
        die(f"shard not found: {path}")
    records = []
    errors = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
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


def cmd_import(args: argparse.Namespace) -> None:
    """Import a worker shard atomically: all lines are validated before anything is written."""
    data = load(args.path)
    added = duplicates = sources = families = 0
    for _, record in read_shard(args.shard):
        kind = record.get("type", "offer")
        if kind == "offer":
            entry = new_entry(data, record["url"], record["source"], record.get("title", ""),
                              record.get("product_id"), record.get("variant"))
            if entry is None:
                duplicates += 1
                continue
            for key, value in record.items():
                if key not in OFFER_KEYS | {"type"}:
                    entry[key] = value
            added += 1
        elif kind == "source":
            source = register_source(data, record["name"], record.get("kind", "shop"))
            for key, value in record.items():
                if key not in {"type", "name"}:
                    source[key] = value
            sources += 1
        else:
            family = find_family(data, record["name"])
            if family is None:
                family = {"name": record["name"].strip(), "status": "pending", "added_at": today()}
                data["families"].append(family)
            for key, value in record.items():
                if key not in {"type", "name"}:
                    family[key] = value
            families += 1
    save(args.path, data)
    print(f"added={added} duplicates={duplicates} sources={sources} families={families}")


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
                print(f"{s['name']} [{s['kind']}] {s['status']}{owner}")
        return
    if args.action == "add":
        source = register_source(data, args.name, args.kind or "shop")
        if args.kind:
            source["kind"] = args.kind
        if args.owner:
            source["owner"] = args.owner
        if args.url:
            source["url"] = args.url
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
        errors += promo_errors(entry)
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
    if searched:
        return []
    return ["no search engine searched: run the Shopping and web results of a search engine in the "
            "browser (`source add google.pl --kind search`, then `source done --pages N`)"]


def validate_coverage(data: dict) -> list[str]:
    if depth(data) == "quick":
        return []
    errors = []
    for source in data["sources"]:
        if source["status"] == "pending":
            errors.append(f"source {source['name']}: not searched (run its own search or category, "
                          "all pages, then `source done`)")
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
    data = load(args.path)
    result = counts(data)
    errors = validate(data)
    output = {"depth": depth(data), "counts": result, "errors": errors, "ok": not errors}
    if args.json:
        print(json.dumps(output, ensure_ascii=False, indent=2))
    else:
        print(f"depth={depth(data)} " + " ".join(f"{key}={value}" for key, value in result.items()))
        if depth(data) == "quick":
            print("NOTE coverage gates skipped (depth=quick; the search gate still applies); "
                  "the result is not exhaustive")
        for error in errors:
            print(f"ERROR {error}")
        if not errors:
            print("OK")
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
        return total / (quantity * packs * factor)
    if metric == "effective":
        final = decimal(entry, "final_price")
        if final is not None:
            return final
        delivery = delivery_cost(entry)
        if delivery is None:
            return None
        coupon = decimal(entry, "coupon_price")
        return (coupon if coupon is not None else total) + delivery
    die(f"unsupported metric: {metric}")


def money(value: Decimal) -> str:
    return str(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def ranking(data: dict, metric: str) -> tuple[list[dict], list[str], str]:
    """Rank confirmed rows by metric. Returns (rows, ids missing the metric, unit label).
    Dies when unit-based rows mix base units (kg against l)."""
    confirmed = [entry for entry in data["entries"] if entry["status"] == "confirmed"]
    ranked, missing, units = [], [], set()
    for entry in confirmed:
        value = rank_value(entry, metric, data)
        if value is None:
            missing.append(entry["id"])
            continue
        ranked.append((value, entry))
        if metric in {"unit", "active"}:
            units.add(base_unit(entry)[0] or data.get("scope", {}).get("unit", "unit"))
    if len(units) > 1:
        die(f"ranking blocked; metric {metric} mixes units: {', '.join(sorted(units))}")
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
    data = load(args.path)
    require_rankable(data)
    output, missing, unit = ranking(data, args.metric)
    if missing:
        die(f"ranking blocked; metric {args.metric} missing for: {', '.join(missing)}")
    if args.json:
        print(json.dumps(output, ensure_ascii=False, indent=2))
    else:
        currency = data.get("scope", {}).get("currency", "")
        suffix = f" {currency}" if currency else ""
        if unit:
            suffix += f"/{unit}"
        for row in output:
            delta = f" (+{row['delta']}, +{row['delta_pct']}%)" if row["rank"] > 1 else ""
            print(f"{row['rank']}. {row['title']} | {row['seller']} | {row['value']}{suffix}{delta} "
                  f"| {row['raw_url']}")


# ---------------------------------------------------------------- CLI


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = root.add_subparsers(dest="command", required=True)

    init = sub.add_parser("init", help="create empty ledger")
    init.add_argument("path", type=Path)
    init.add_argument("--scope", help="scope JSON object, e.g. country, currency, depth")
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
    update.add_argument("--id", required=True)
    update.add_argument("--status", choices=STATUSES)
    update.add_argument("--reason")
    update.add_argument("--field", action="append", default=[], help="key=value; repeatable")
    update.set_defaults(func=cmd_set)

    imp = sub.add_parser("import", help="import a JSONL shard of offers, sources and families")
    imp.add_argument("path", type=Path)
    imp.add_argument("shard", type=Path)
    imp.set_defaults(func=cmd_import)

    source = sub.add_parser("source", help="track shops, aggregators and marketplaces to search")
    source.add_argument("action", choices=("add", "done", "block", "list"))
    source.add_argument("path", type=Path)
    source.add_argument("name", nargs="?", help="domain, e.g. sport-max.pl")
    source.add_argument("--kind", choices=SOURCE_KINDS)
    source.add_argument("--owner", help="worker label in deep mode")
    source.add_argument("--url", help="listing or search URL used")
    source.add_argument("--pages", type=int, help="listing pages read (done)")
    source.add_argument("--reason", help="why blocked")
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
    rank.add_argument("--json", action="store_true")
    rank.set_defaults(func=cmd_rank)
    return root


def main() -> None:
    args = parser().parse_args()
    if args.command in {"source", "family"} and args.action != "list" and not args.name:
        die(f"{args.command} {args.action} requires a name")
    args.func(args)


if __name__ == "__main__":
    main()
