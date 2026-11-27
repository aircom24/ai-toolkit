"""Tests for the price-research ledger tool."""

from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOL = Path(__file__).resolve().parent.parent / "tools" / "price_ledger.py"


def run(*args: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "PRICE_RESEARCH_DASHBOARD": "/nonexistent/dashboard.json"}
    return subprocess.run(
        [sys.executable, str(TOOL), *args], capture_output=True, text=True, check=False, env=env
    )


class LedgerCase(unittest.TestCase):
    """Fresh ledger per test plus helpers to add, confirm and cover offers."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.ledger = str(Path(self.tmp.name) / "ledger.json")
        self.memory = Path(self.tmp.name) / "domains.json"
        os.environ["PRICE_RESEARCH_DOMAINS"] = str(self.memory)
        result = run("init", self.ledger, "--scope", '{"country":"PL","currency":"PLN"}')
        self.assertEqual(result.returncode, 0, result.stderr)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def add(self, url: str, title: str = "Offer") -> str:
        result = run("add", self.ledger, "--source", "test", "--url", url, "--title", title)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def confirm(self, entry_id: str, price: str, **extra: str) -> None:
        fields = {
            "title": "Offer",
            "item_price": price,
            "seller": "Shop",
            "stock_status": "in stock",
            "evidence_url": "https://shop.example/p",
            "checked_at": "2026-11-09",
            "delivery_unknown": "not shown before checkout",
            "free_delivery_threshold": "unknown",
            "coupon_checked": "shop promotions page: none",
            "image_unavailable": "no photo in the test",
            "price_quote": f"{price} zł",
            **extra,
        }
        args = ["set", self.ledger, "--id", entry_id, "--status", "confirmed"]
        for key, value in fields.items():
            args += ["--field", f"{key}={value}"]
        result = run(*args)
        self.assertEqual(result.returncode, 0, result.stderr)

    def cover(self, *domains: str) -> None:
        """Satisfy the search and coverage gates: a search engine and the sources done, one family
        checked, a zero saturation round."""
        self.search()
        for domain in domains:
            self.assertEqual(run("source", "done", self.ledger, domain, "--pages", "1").returncode, 0)
            self.assertEqual(run("source", "terms", self.ledger, domain, "--field",
                                 "coupon_checked=test: none").returncode, 0)
        run("family", "add", self.ledger, "Family")
        run("family", "done", self.ledger, "Family", "--via", "aggregator page")
        run("saturation", self.ledger, "--new-rows", "0")

    def search(self, ledger: str | None = None) -> None:
        ledger = ledger or self.ledger
        self.assertEqual(run("source", "add", ledger, "google.pl", "--kind", "search").returncode, 0)
        self.assertEqual(run("source", "done", ledger, "google.pl", "--pages", "2").returncode, 0)

    def data(self) -> dict:
        return json.loads(Path(self.ledger).read_text(encoding="utf-8"))



class LedgerTest(LedgerCase):
    def test_init_refuses_overwrite(self) -> None:
        self.assertEqual(run("init", self.ledger).returncode, 2)

    def test_init_rejects_invalid_scope_json(self) -> None:
        other = str(Path(self.tmp.name) / "other.json")
        result = run("init", other, "--scope", "{not json")
        self.assertEqual(result.returncode, 2)
        self.assertIn("--scope", result.stderr)

    def test_add_assigns_ids_and_strips_tracking(self) -> None:
        first = self.add("https://Shop.example/p?size=1kg&utm_source=x&gclid=1")
        second = self.add("https://shop.example/q")
        self.assertEqual((first, second), ("offer-0001", "offer-0002"))
        entry = self.data()["entries"][0]
        self.assertEqual(entry["canonical_url"], "https://shop.example/p?size=1kg")
        self.assertEqual(entry["raw_url"], "https://Shop.example/p?size=1kg&utm_source=x&gclid=1")
        self.assertEqual(entry["status"], "pending")

    def test_add_rejects_duplicate_and_non_http(self) -> None:
        self.add("https://shop.example/p")
        self.assertEqual(run("add", self.ledger, "--source", "s", "--url", "https://shop.example/p").returncode, 2)
        self.assertEqual(run("add", self.ledger, "--source", "s", "--url", "ftp://x/p").returncode, 2)

    def test_audit_fails_on_pending_in_both_modes(self) -> None:
        self.add("https://shop.example/p")
        self.assertEqual(run("audit", self.ledger).returncode, 1)
        result = run("audit", self.ledger, "--json")
        self.assertEqual(result.returncode, 1)
        self.assertFalse(json.loads(result.stdout)["ok"])

    def test_audit_requires_reason_and_confirmed_fields(self) -> None:
        a = self.add("https://shop.example/a")
        b = self.add("https://shop.example/b")
        run("set", self.ledger, "--id", a, "--status", "unconfirmed")
        run("set", self.ledger, "--id", b, "--status", "confirmed")
        output = run("audit", self.ledger).stdout
        self.assertIn(f"{a}: unconfirmed requires reason", output)
        self.assertIn(f"{b}: confirmed requires item_price", output)

    def test_audit_requires_checkout_facts(self) -> None:
        a = self.add("https://shop.example/a")
        args = ["set", self.ledger, "--id", a, "--status", "confirmed"]
        for key, value in {"title": "A", "item_price": "10", "seller": "Shop", "stock_status": "in stock",
                           "evidence_url": "https://shop.example/a", "checked_at": "2026-11-11"}.items():
            args += ["--field", f"{key}={value}"]
        run(*args)
        output = run("audit", self.ledger).stdout
        for needle in ("delivery cost", "free_delivery_threshold", "coupon_checked", "image_url"):
            self.assertIn(f"{a}: confirmed requires", output)
            self.assertIn(needle, output)
        run("set", self.ledger, "--id", a, "--field", "delivery_price=9.99", "--field",
            "free_delivery_threshold=lots", "--field", "coupon_checked=pepper.pl: none",
            "--field", "image_url=javascript:alert(1)")
        output = run("audit", self.ledger).stdout
        self.assertIn("free_delivery_threshold must be an amount", output)
        self.assertIn("image_url must be an http(s) URL", output)
        self.assertNotIn("requires delivery cost", output)
        run("set", self.ledger, "--id", a, "--field", "free_delivery_threshold=200",
            "--field", "image_url=https://shop.example/a.jpg", "--field", "price_quote=10,00 zł")
        self.cover("shop.example")
        self.assertEqual(run("audit", self.ledger).returncode, 0)

    def test_rank_blocked_until_audit_passes(self) -> None:
        self.add("https://shop.example/p")
        result = run("rank", self.ledger, "--metric", "item")
        self.assertEqual(result.returncode, 2)
        self.assertIn("ranking blocked", result.stderr)

    def test_rank_orders_by_metric_and_uses_scope_currency(self) -> None:
        a = self.add("https://shop.example/a", "A")
        b = self.add("https://shop.example/b", "B")
        c = self.add("https://shop.example/c", "C")
        self.confirm(a, "100", quantity_value="2", delivery_price="0")
        self.confirm(b, "60", quantity_value="1", delivery_price="15")
        run("set", self.ledger, "--id", c, "--status", "inaccessible", "--reason", "HTTP 429")
        self.cover("shop.example")
        self.assertEqual(run("audit", self.ledger).returncode, 0)

        def order(metric: str) -> list[str]:
            out = run("rank", self.ledger, "--metric", metric, "--json")
            self.assertEqual(out.returncode, 0, out.stderr)
            return [row["id"] for row in json.loads(out.stdout)]

        self.assertEqual(order("item"), [b, a])
        self.assertEqual(order("unit"), [a, b])
        self.assertEqual(order("delivered"), [b, a])
        self.assertIn("PLN", run("rank", self.ledger, "--metric", "item").stdout)

    def test_rank_blocked_when_metric_field_missing(self) -> None:
        a = self.add("https://shop.example/a")
        self.confirm(a, "10")
        self.cover("shop.example")
        result = run("rank", self.ledger, "--metric", "unit")
        self.assertEqual(result.returncode, 2)
        self.assertIn(a, result.stderr)

    def test_set_keeps_numbers_as_given(self) -> None:
        a = self.add("https://shop.example/a")
        run("set", self.ledger, "--id", a, "--field", "item_price=349.00", "--field", "flag=true")
        entry = self.data()["entries"][0]
        self.assertEqual(entry["item_price"], "349.00")
        self.assertIs(entry["flag"], True)

    def test_add_registers_source_domain(self) -> None:
        self.add("https://www.Sport-Max.pl/p1")
        self.add("https://sport-max.pl/p2")
        sources = self.data()["sources"]
        self.assertEqual([(s["name"], s["status"]) for s in sources], [("sport-max.pl", "pending")])

    def test_audit_coverage_gates(self) -> None:
        a = self.add("https://shop.example/a")
        self.confirm(a, "10")
        output = run("audit", self.ledger).stdout
        self.assertIn("source shop.example: no delivery and coupon terms", output)
        self.assertIn("no product families registered", output)
        self.assertIn("no saturation round recorded", output)
        run("source", "terms", self.ledger, "shop.example", "--field", "coupon_checked=pepper.pl: none")
        run("family", "add", self.ledger, "Brand Isolate")
        self.assertIn("family Brand Isolate: sellers not checked", run("audit", self.ledger).stdout)
        run("family", "done", self.ledger, "brand isolate", "--via", "aggregator offers list")
        run("saturation", self.ledger, "--new-rows", "2")
        self.assertIn("last saturation round found 2 new rows", run("audit", self.ledger).stdout)
        run("saturation", self.ledger, "--new-rows", "0")
        self.assertIn("no search engine searched", run("audit", self.ledger).stdout)
        self.search()
        self.assertEqual(run("audit", self.ledger).returncode, 0)

    def test_search_gate_needs_a_done_search_source(self) -> None:
        a = self.add("https://shop.example/a")
        self.confirm(a, "10")
        run("source", "add", self.ledger, "google.pl", "--kind", "search")
        run("source", "block", self.ledger, "google.pl", "--reason", "CAPTCHA, user away")
        run("source", "terms", self.ledger, "shop.example", "--field", "coupon_checked=pepper.pl: none")
        run("family", "add", self.ledger, "Family")
        run("family", "done", self.ledger, "Family", "--via", "shop search")
        run("saturation", self.ledger, "--new-rows", "0")
        self.assertIn("no search engine searched", run("audit", self.ledger).stdout)
        run("source", "add", self.ledger, "duckduckgo.com", "--kind", "search")
        run("source", "done", self.ledger, "duckduckgo.com", "--pages", "1")
        self.assertEqual(run("audit", self.ledger).returncode, 0)

    def test_source_done_and_block_need_evidence(self) -> None:
        self.add("https://shop.example/a")
        self.assertEqual(run("source", "done", self.ledger, "shop.example").returncode, 2)
        self.assertEqual(run("source", "block", self.ledger, "shop.example").returncode, 2)
        self.assertEqual(run("source", "done", self.ledger, "missing.example", "--pages", "1").returncode, 2)
        run("source", "block", self.ledger, "shop.example", "--reason", "HTTP 403")
        listed = json.loads(run("source", "list", self.ledger, "--json").stdout)
        self.assertEqual(listed[0]["status"], "blocked")

    def test_source_list_filters_by_owner(self) -> None:
        run("source", "add", self.ledger, "a.example", "--owner", "A")
        run("source", "add", self.ledger, "b.example", "--owner", "B", "--kind", "aggregator")
        listed = json.loads(run("source", "list", self.ledger, "--owner", "B", "--json").stdout)
        self.assertEqual([(s["name"], s["kind"]) for s in listed], [("b.example", "aggregator")])

    def test_import_is_atomic_and_skips_duplicates(self) -> None:
        self.add("https://shop.example/a")
        shard = Path(self.tmp.name) / "worker-A.jsonl"
        lines = [
            {"url": "https://shop.example/a", "source": "worker A"},
            {"url": "https://other.example/b", "source": "worker A", "title": "B",
             "status": "unconfirmed", "reason": "no stock proof", "item_price": "59.90"},
            {"type": "source", "name": "other.example", "status": "done", "pages": 2},
            {"type": "family", "name": "Brand Isolate", "status": "done", "via": "shop search"},
        ]
        bad = lines + [{"url": "ftp://x/y", "source": "worker A"}]
        shard.write_text("\n".join(json.dumps(line) for line in bad) + "\n", encoding="utf-8")
        result = run("import", self.ledger, str(shard))
        self.assertEqual(result.returncode, 2)
        self.assertIn("line 5", result.stderr)
        self.assertEqual(len(self.data()["entries"]), 1)

        shard.write_text("\n".join(json.dumps(line) for line in lines) + "\n", encoding="utf-8")
        result = run("import", self.ledger, str(shard))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("added=1 updated=0 duplicates=1 sources=1 families=1", result.stdout)
        data = self.data()
        self.assertEqual(data["entries"][1]["item_price"], "59.90")
        self.assertEqual({s["name"]: s["status"] for s in data["sources"]},
                         {"shop.example": "pending", "other.example": "done"})
        self.assertEqual(data["families"][0]["status"], "done")

    def write_console_log(self, batch: str, records: list[dict]) -> Path:
        """A Playwright MCP console log as tools/google_shopping.js leaves it."""
        log = Path(self.tmp.name) / "logs" / "console-2026-11-11T21-15-25-066Z.log"
        log.parent.mkdir(exist_ok=True)
        rows = ["[     816ms] [ERROR] Failed to load resource @ https://example.com/x:1"]
        rows += [f"[   45611ms] [LOG] PRICE_SHARD {batch} {json.dumps(r, ensure_ascii=False)} @ :1"
                 for r in records]
        rows.append(f"[   45612ms] [LOG] PRICE_SHARD other {json.dumps(records[0])} @ :1")
        log.write_text("\n".join(rows) + "\n", encoding="utf-8")
        return log

    def test_import_console_reads_one_batch(self) -> None:
        records = [
            {"type": "offer", "source": "R1: google shopping: x", "title": 'Proszek "XL" 4,4 kg',
             "url": "https://shop.example/p?offerId=1", "search_price": "54,99 zł"},
            {"type": "offer", "source": "R1: google shopping: x", "url": "https://other.example/q"},
            {"type": "source", "name": "listing.example", "found_via": "R1: google web: x"},
        ]
        log = self.write_console_log("gs1", records)
        result = run("import-console", self.ledger, str(log.parent), "--batch", "gs1", "--expect", "3")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("added=2 updated=0 duplicates=0 sources=1", result.stdout)
        self.assertIn("54,99 zł", result.stdout)
        data = self.data()
        self.assertEqual(data["entries"][0]["title"], 'Proszek "XL" 4,4 kg')
        self.assertEqual(data["entries"][0]["search_price"], "54,99 zł")
        self.assertIn("listing.example", {s["name"] for s in data["sources"]})

        again = run("import-console", self.ledger, f"{log}#L2-L4", "--batch", "gs1")
        self.assertIn("added=0 updated=0 duplicates=2", again.stdout)

    def test_import_console_rejects_missing_or_short_batch(self) -> None:
        log = self.write_console_log("gs2", [{"type": "offer", "source": "s", "url": "https://a.example/1"}])
        missing = run("import-console", self.ledger, str(log), "--batch", "nope")
        self.assertEqual(missing.returncode, 2)
        self.assertIn("no PRICE_SHARD lines", missing.stderr)
        short = run("import-console", self.ledger, str(log), "--batch", "gs2", "--expect", "5")
        self.assertEqual(short.returncode, 2)
        self.assertIn("expected 5", short.stderr)
        self.assertEqual(self.data()["entries"], [])

    def test_rank_unit_value_is_rounded(self) -> None:
        a = self.add("https://shop.example/a", "A")
        self.confirm(a, "339.90", quantity_value="1.816")
        self.cover("shop.example")
        out = json.loads(run("rank", self.ledger, "--metric", "unit", "--json").stdout)
        self.assertEqual(out[0]["value"], "187.17")


    def rank_json(self, metric: str) -> list[dict]:
        result = run("rank", self.ledger, "--metric", metric, "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_unit_rank_normalizes_grams_and_kilograms(self) -> None:
        a = self.add("https://shop.example/a", "A")
        b = self.add("https://shop.example/b", "B")
        self.confirm(a, "59.00", quantity_value="700", quantity_unit="g")
        self.confirm(b, "149.90", quantity_value="2", quantity_unit="kg")
        self.cover("shop.example")
        out = self.rank_json("unit")
        self.assertEqual([(r["id"], r["value"]) for r in out],
                         [(b, "74.95"), (a, "84.29")])
        self.assertEqual((out[1]["delta"], out[1]["delta_pct"]), ("9.34", "12"))
        self.assertIn("PLN/kg", run("rank", self.ledger, "--metric", "unit").stdout)

    def test_unit_rank_groups_mixed_units_and_rejects_unknown(self) -> None:
        a = self.add("https://shop.example/a", "A")
        b = self.add("https://shop.example/b", "B")
        c = self.add("https://shop.example/c", "C")
        self.confirm(a, "10", quantity_value="1", quantity_unit="kg")
        self.confirm(b, "10", quantity_value="1", quantity_unit="l")
        self.confirm(c, "12", quantity_value="500", quantity_unit="ml")
        self.cover("shop.example")
        result = run("rank", self.ledger, "--metric", "unit")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("PLN/l", result.stdout)
        self.assertIn(f"not in this ranking (unit group kg; rank with --unit-group kg): {a}", result.stdout)
        self.assertEqual([r["id"] for r in self.rank_json("unit")], [b, c])
        grams = run("rank", self.ledger, "--metric", "unit", "--unit-group", "kg", "--json")
        self.assertEqual([r["id"] for r in json.loads(grams.stdout)], [a])
        self.assertEqual(run("rank", self.ledger, "--metric", "unit", "--unit-group", "m").returncode, 2)
        run("set", self.ledger, "--id", b, "--field", "quantity_unit=bag")
        row = next(e for e in self.data()["entries"] if e["id"] == b)
        self.assertEqual((row.get("quantity_unit"), row["quantity_note"]), (None, "as written: 1 bag"))
        self.assertIn(f"missing for: {b}", run("rank", self.ledger, "--metric", "unit").stderr)

    def test_effective_uses_coupon_delivery_and_final_price(self) -> None:
        a = self.add("https://shop.example/a", "A")
        b = self.add("https://shop.example/b", "B")
        c = self.add("https://shop.example/c", "C")
        self.confirm(a, "100", coupon_price="80", delivery_price="15")
        self.confirm(b, "90", delivered_price="99.99")
        self.confirm(c, "120", final_price="94.50")
        self.cover("shop.example")
        self.assertEqual([(r["id"], r["value"]) for r in self.rank_json("effective")],
                         [(c, "94.50"), (a, "95.00"), (b, "99.99")])

    def test_effective_blocked_without_delivery(self) -> None:
        a = self.add("https://shop.example/a", "A")
        self.confirm(a, "100", coupon_price="80")
        self.cover("shop.example")
        result = run("rank", self.ledger, "--metric", "effective")
        self.assertEqual(result.returncode, 2)
        self.assertIn("missing for: offer-0001", result.stderr)

    def test_active_rank_uses_active_quantity(self) -> None:
        a = self.add("https://shop.example/a", "A")
        b = self.add("https://shop.example/b", "B")
        self.confirm(a, "100", quantity_value="1000", quantity_unit="g", active_quantity_value="600")
        self.confirm(b, "110", quantity_value="1", quantity_unit="kg", active_quantity_value="0.8")
        self.cover("shop.example")
        self.assertEqual([(r["id"], r["value"]) for r in self.rank_json("active")],
                         [(b, "137.50"), (a, "166.67")])


RENDER = Path(__file__).resolve().parent.parent / "tools" / "render_report.py"


class ReportTest(LedgerCase):

    def render(self, *extra: str) -> subprocess.CompletedProcess:
        out = str(Path(self.tmp.name) / "report.html")
        result = subprocess.run([sys.executable, str(RENDER), self.ledger, out, *extra],
                                capture_output=True, text=True, check=False)
        self.html = Path(out).read_text(encoding="utf-8") if result.returncode == 0 else ""
        return result

    def setup_offers(self) -> tuple[str, str]:
        a = self.add("https://shop.example/a", "A")
        b = self.add("https://shop.example/b", "B")
        self.confirm(a, "59.00", title="Whey <b>700 g</b>", seller="Shop A",
                     quantity_value="700", quantity_unit="g", lowest_30d="54.00",
                     evidence_url="javascript:alert(1)")
        self.confirm(b, "149.90", title="Whey 2 kg", seller="Shop B",
                     quantity_value="2", quantity_unit="kg", delivery_price="0")
        self.cover("shop.example")
        return a, b

    def test_report_blocked_until_audit_passes(self) -> None:
        self.add("https://shop.example/a")
        result = self.render()
        self.assertEqual(result.returncode, 2)
        self.assertIn("ranking blocked", result.stderr)

    def test_report_page_contract_and_escaping(self) -> None:
        self.setup_offers()
        result = self.render("--lang", "pl", "--title", "Białko WPC")
        self.assertEqual(result.returncode, 0, result.stderr)
        page = self.html
        self.assertTrue(page.startswith("<title>Białko WPC</title>"))
        self.assertNotIn("<html", page.lower())
        self.assertIn('@media (prefers-color-scheme: dark)', page)
        self.assertIn(':root[data-theme="dark"]', page)
        self.assertIn("Whey &lt;b&gt;700 g&lt;/b&gt;", page)
        self.assertNotIn("javascript:alert", page)
        self.assertIn("59,00\u00a0zł", page)
        self.assertIn("powyżej najniższej z 30 dni", page)
        for tag in ("<script src", "<img"):
            self.assertNotIn(tag, page)

    def test_report_lists_partly_supported_metrics_as_not_ranked(self) -> None:
        self.setup_offers()
        self.assertEqual(self.render().returncode, 0)
        self.assertIn('id="tab-item"', self.html)
        self.assertIn('id="tab-unit"', self.html)
        self.assertNotIn('id="tab-delivered"', self.html)
        self.assertIn("Not ranked: With delivery, data missing for offer-0001", self.html)

    def test_report_strict_metric_and_headline(self) -> None:
        a, b = self.setup_offers()
        result = self.render("--metric", "delivered")
        self.assertEqual(result.returncode, 2)
        self.assertIn("metric delivered missing for: offer-0001", result.stderr)
        self.assertEqual(self.render("--metric", "unit", "--metric", "item").returncode, 0)
        self.assertIn("Best verified offer · by price per unit", self.html)
        self.assertLess(self.html.index('id="tab-unit"'), self.html.index('id="tab-item"'))

    def test_report_shows_photo_delivery_threshold_and_code_search(self) -> None:
        a = self.add("https://shop.example/a", "A")
        b = self.add("https://shop.example/b", "B")
        c = self.add("https://shop.example/c", "C")
        png = Path(self.tmp.name) / "a.png"
        png.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 16)
        fake = Path(self.tmp.name) / "c.png"
        fake.write_bytes(b"<svg onload=alert(1)>")
        self.confirm(a, "45.00", title="Iso A", image_file="a.png", delivery_price="9.99",
                     free_delivery_threshold="200", coupon_checked="pepper.pl, shop banner")
        self.confirm(b, "50.00", title="Iso B", image_url="https://cdn.example/b.jpg",
                     free_delivery_threshold="none", coupon_code="SAVE10", coupon_price="45.00")
        self.confirm(c, "60.00", title="Iso C", image_file=str(fake))
        self.cover("shop.example")
        self.assertEqual(self.render("--lang", "pl").returncode, 0)
        page = self.html
        self.assertIn('src="data:image/png;base64,', page)
        self.assertIn('src="https://cdn.example/b.jpg"', page)
        self.assertNotIn("onload=alert", page)
        self.assertIn("gratis od 200,00\u00a0zł", page)
        self.assertIn("brak darmowej dostawy", page)
        self.assertIn("nie znaleziono", page)
        self.assertIn("pepper.pl, shop banner", page)
        self.assertIn("SAVE10", page)

    def test_report_renders_unconfirmed_and_rejected_rows(self) -> None:
        self.setup_offers()
        c = self.add("https://other.example/c", "C")
        d = self.add("https://other.example/d", "D")
        run("set", self.ledger, "--id", c, "--status", "unconfirmed", "--reason", "HTTP 403",
            "--field", "displayed_price=40")
        run("set", self.ledger, "--id", d, "--status", "rejected — evidence", "--reason", "other model")
        run("source", "done", self.ledger, "other.example", "--pages", "1")
        result = self.render()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("HTTP 403", self.html)
        self.assertIn("other model", self.html)


class PromoTest(LedgerCase):
    """Multi-buy and conditional promotions are priced by the tool from their mechanic."""

    def offer(self, url: str, price: str, rolls: str, **extra: str) -> str:
        entry = self.add(url, url)
        self.confirm(entry, price, title=url, quantity_value=rolls, quantity_unit="pcs", **extra)
        return entry

    def ranked(self, metric: str = "unit") -> dict[str, dict]:
        result = run("rank", self.ledger, "--metric", metric, "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        return {row["id"]: row for row in json.loads(result.stdout)}

    def test_mechanics_price_the_whole_purchase(self) -> None:
        plus = self.offer("https://shop.example/plus", "17.99", "10", promo="2+1")
        half = self.offer("https://shop.example/half", "7.99", "8", promo="second:-50%",
                          promo_requires="app:Lidl Plus")
        fixed = self.offer("https://shop.example/fixed", "25.99", "16", promo="second:2.00")
        each = self.offer("https://shop.example/each", "13.99", "10", promo="each:3@9.89")
        price = self.offer("https://shop.example/price", "12.99", "10", promo="price:10.99",
                           promo_requires="app:Mój Lewiatan")
        plain = self.offer("https://shop.example/plain", "7.99", "8")
        self.cover("shop.example")
        rows = self.ranked()
        self.assertEqual((rows[plus]["packs"], rows[plus]["total"], rows[plus]["value"]), (3, "35.98", "1.20"))
        self.assertEqual((rows[half]["packs"], rows[half]["total"], rows[half]["value"]), (2, "11.99", "0.75"))
        self.assertEqual((rows[fixed]["total"], rows[fixed]["value"]), ("27.99", "0.87"))
        self.assertEqual((rows[each]["packs"], rows[each]["total"], rows[each]["value"]), (3, "29.67", "0.99"))
        self.assertEqual((rows[price]["total"], rows[price]["value"]), ("10.99", "1.10"))
        self.assertEqual((rows[plain]["packs"], rows[plain]["total"]), (1, "7.99"))
        self.assertEqual(rows[half]["rank"], 1)
        self.assertEqual(self.ranked("item")[half]["value"], "6.00")

    def test_conditions_follow_scope(self) -> None:
        app = self.offer("https://shop.example/app", "7.99", "8", promo="second:-50%",
                         promo_requires="app:Lidl Plus")
        club = self.offer("https://shop.example/club", "20.00", "10", promo="price:10.00",
                          promo_requires="membership:Makro")
        self.cover("shop.example")
        rows = self.ranked()
        self.assertEqual(rows[app]["value"], "0.75")
        self.assertEqual((rows[club]["value"], rows[club]["promo"]), ("2.00", ""))
        data = self.data()
        data["scope"]["conditions"] = []
        Path(self.ledger).write_text(json.dumps(data), encoding="utf-8")
        self.assertEqual(self.ranked()[app]["value"], "1.00")

    def test_audit_catches_unpriced_and_set_aside_promotions(self) -> None:
        text = self.offer("https://shop.example/text", "17.99", "10", variant="2+1 gratis")
        aside = self.add("https://shop.example/aside", "Aside")
        run("set", self.ledger, "--id", aside, "--status", "unconfirmed",
            "--reason", "drugi -50% tylko z aplikacją Lidl Plus")
        bad = self.offer("https://shop.example/bad", "9.99", "8", promo="3 for 2")
        self.cover("shop.example")
        out = run("audit", self.ledger).stdout
        self.assertIn(f"{text}: text describes a multi-buy", out)
        self.assertIn(f"{aside}: set aside for an app or loyalty-card condition", out)
        self.assertIn(f"{bad}: unreadable promo", out)
        run("set", self.ledger, "--id", text, "--field", "promo=2+1")
        run("set", self.ledger, "--id", aside, "--field", "promo_none=no price in the leaflet")
        run("set", self.ledger, "--id", bad, "--field", "promo=each:3@6.66")
        result = run("audit", self.ledger)
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_report_marks_promotion_and_condition(self) -> None:
        self.offer("https://shop.example/app", "7.99", "8", promo="second:-50%",
                   promo_requires="app:Lidl Plus", promo_valid="12–14.11")
        self.offer("https://shop.example/club", "20.00", "10", promo="price:10.00",
                   promo_requires="membership:Makro")
        self.cover("shop.example")
        out = str(Path(self.tmp.name) / "r.html")
        result = subprocess.run([sys.executable, str(RENDER), self.ledger, out, "--lang", "pl"],
                                capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        page = Path(out).read_text(encoding="utf-8")
        self.assertIn("drugie −50% · kup 2", page)
        self.assertIn("aplikacja Lidl Plus", page)
        self.assertIn("nie wliczone: karta hurtowni Makro", page)
        self.assertIn("12–14.11", page)
        self.assertIn("zwykle 7,99", page)


if __name__ == "__main__":
    unittest.main()


class RunFlowTest(LedgerCase):
    """One procedure: queries, packages for agents, the browser queue, shop terms and the dashboard."""

    def test_price_must_be_quoted_and_match_the_search_card(self) -> None:
        shard = Path(self.tmp.name) / "r1.jsonl"
        shard.write_text(json.dumps({"type": "offer", "source": "R1: google shopping: vizir",
                                     "url": "https://allegro.pl/oferta/1", "title": "Vizir 4,4 kg",
                                     "search_price": "53,99 zł"}) + "\n", encoding="utf-8")
        run("import", self.ledger, str(shard))
        # The Allegro case: the page shows "-40% 89,99 zł, najniższa z 30 dni 53,99 zł".
        run("set", self.ledger, "--id", "offer-0001", "--status", "unconfirmed", "--reason", "could not read the price")
        output = run("audit", self.ledger).stdout
        self.assertIn("set aside over the price without price_quote", output)
        self.confirm("offer-0001", "89.99", price_quote="")
        output = run("audit", self.ledger).stdout
        self.assertIn("confirmed requires price_quote", output)
        self.assertIn("differs from the search card", output)
        run("set", self.ledger, "--id", "offer-0001", "--field", "price_quote=-40% 89,99 zł · najniższa z 30 dni 53,99 zł",
            "--field", "price_note=card showed the 30-day low, not the current price")
        output = run("audit", self.ledger).stdout
        self.assertNotIn("offer-0001: page price", output)
        self.assertNotIn("price_quote", output)

    def test_queries_are_tracked_and_closed_by_import(self) -> None:
        run("query", "add", self.ledger, "vizir proszek", "--kind", "both")
        self.assertIn("pending=2", run("query", "list", self.ledger).stdout)
        shard = Path(self.tmp.name) / "q.jsonl"
        lines = [{"type": "query", "text": "vizir  proszek", "kind": "shopping", "engine": "google.pl", "found": 2},
                 {"type": "offer", "source": "R1", "url": "https://a.example/1"},
                 {"type": "offer", "source": "R1", "url": "https://b.example/2"}]
        shard.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")
        run("import", self.ledger, str(shard))
        listing = run("query", "list", self.ledger).stdout
        self.assertIn("found=2 new=2", listing)
        self.assertIn("pending=1", listing)
        self.assertIn("query google.pl web 'vizir proszek': not run", run("audit", self.ledger).stdout)

    def test_terms_are_inherited_and_membership_delivery_applies(self) -> None:
        run("init", str(Path(self.tmp.name) / "m.json"))
        ledger = str(Path(self.tmp.name) / "smart.json")
        run("init", ledger, "--scope", '{"currency":"PLN","memberships":["allegro-smart"]}')
        self.ledger = ledger
        a = self.add("https://allegro.pl/oferta/a")
        b = self.add("https://allegro.pl/oferta/b")
        for entry_id, program in ((a, "allegro-smart"), (b, "")):
            fields = {"title": "X", "item_price": "50", "seller": "SklepX", "stock_status": "in stock",
                      "evidence_url": "https://allegro.pl", "checked_at": "2026-11-12", "price_quote": "50,00 zł",
                      "image_unavailable": "test", "program": program}
            args = ["set", ledger, "--id", entry_id, "--status", "confirmed"]
            for key, value in fields.items():
                args += ["--field", f"{key}={value}"]
            run(*args)
        run("source", "terms", ledger, "allegro.pl", "--field", "coupon_checked=pepper.pl: none",
            "--field", "free_delivery_threshold=none")
        run("source", "terms", ledger, "allegro.pl", "--seller", "SklepX", "--field", "delivery_price=9.99",
            "--field", "member_program=allegro-smart", "--field", "member_delivery_price=0",
            "--field", "member_free_from=45")
        bad = run("source", "terms", ledger, "allegro.pl", "--field", "smart=yes")
        self.assertEqual(bad.returncode, 2)
        self.cover("allegro.pl")
        self.assertEqual(run("audit", ledger).returncode, 0, run("audit", ledger).stdout)
        ranked = json.loads(run("rank", ledger, "--metric", "effective", "--json").stdout)
        self.assertEqual([(r["id"], r["value"]) for r in ranked], [(a, "50.00"), (b, "59.99")])

    def test_package_splits_by_domain_and_skips_browser_domains(self) -> None:
        for i in range(20):
            self.add(f"https://shop{i % 3}.example/p{i}")
        self.add("https://allegro.pl/oferta/1")
        run("source", "access", self.ledger, "allegro.pl", "--mode", "user", "--reason", "CAPTCHA (DataDome)")
        out_dir = Path(self.tmp.name) / "packages"
        result = run("package", self.ledger, "--out-dir", str(out_dir), "--per-agent", "8", "--max", "4")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("packages=3 offers=20 browser_queue=1", result.stdout)
        briefs = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(out_dir.glob("package-*.json"))]
        domains = [d for brief in briefs for d in brief["domains"]]
        self.assertEqual(sorted(domains), ["shop0.example", "shop1.example", "shop2.example"])
        self.assertIn("allegro.pl | user: CAPTCHA (DataDome)", run("queue", self.ledger).stdout)
        again = run("package", self.ledger, "--out-dir", str(out_dir))
        self.assertIn("packages=0 offers=0", again.stdout)

    def test_worker_shard_updates_rows_and_status_feeds_the_dashboard(self) -> None:
        run("query", "add", self.ledger, "vizir", "--kind", "both")
        a = self.add("https://shop.example/a")
        out_dir = Path(self.tmp.name) / "packages"
        run("package", self.ledger, "--out-dir", str(out_dir))
        shard = out_dir / "shard-A.jsonl"
        shard.write_text("\n".join(json.dumps(x) for x in [
            {"type": "offer", "id": a, "url": "https://shop.example/a", "source": "worker A",
             "status": "unconfirmed", "reason": "out of stock", "price_quote": "12,99 zł"},
            {"type": "source", "name": "shop.example", "access": "fetch",
             "terms": {"delivery_price": "11.99", "coupon_checked": "none"}},
        ]) + "\n", encoding="utf-8")
        self.assertIn("updated=1", run("import", self.ledger, str(shard)).stdout)
        run("stage", self.ledger, "C3", "waiting", "--note", "CAPTCHA on allegro.pl", "--why", "Solve it in the window")
        snap_path = Path(self.tmp.name) / "snap.json"
        result = run("status", self.ledger, "--out", str(snap_path))
        seq = int(result.stdout.split("doc_id=ledger-")[1][:4])
        snap = json.loads(snap_path.read_text(encoding="utf-8"))
        self.assertEqual(snap["status"]["kind"], "waiting")
        self.assertEqual(snap["agents"], [{"id": "A", "domains": ["shop.example"], "done": 1, "total": 1}])
        self.assertEqual(snap["counters"]["queries"], [0, 2])
        self.assertEqual(next(s for s in snap["stages"] if s["id"] == "C2")["progress"], "1/1")
        self.assertEqual(snap["log"][0][1], "user")
        second = run("status", self.ledger, "--out", str(snap_path))
        self.assertIn(f"doc_id=ledger-{seq + 1:04d}", second.stdout)

    def test_init_rejects_depth(self) -> None:
        other = str(Path(self.tmp.name) / "d.json")
        self.assertEqual(run("init", other, "--scope", '{"depth":"quick"}').returncode, 2)

    def test_changes_print_a_dashboard_push_when_due(self) -> None:
        first = run("stage", self.ledger, "B2", "active", "--note", "query 1 of 8")
        self.assertIn("DASHBOARD: push this update now", first.stderr)
        self.assertIn("collection=snapshots doc_id=ledger-0001", first.stderr)
        snapshot = Path(self.ledger).with_suffix("") / "snapshot.json"
        self.assertEqual(json.loads(snapshot.read_text(encoding="utf-8"))["status"]["what"], "query 1 of 8")
        quiet = run("add", self.ledger, "--source", "test", "--url", "https://shop.example/x")
        self.assertEqual(quiet.stdout.strip(), "offer-0001")
        self.assertNotIn("DASHBOARD", quiet.stderr)
        self.assertIn("doc_id=ledger-0002", run("stage", self.ledger, "B2", "done").stderr)
        self.assertNotIn("DASHBOARD", run("stage", self.ledger, "B2", "done").stderr)

    def test_query_batch_lists_pending_queries_for_the_extractor(self) -> None:
        for text in ("persil 10 kg", "vizir 7,15 kg", "ariel 5,5 kg"):
            run("query", "add", self.ledger, text)
        run("query", "add", self.ledger, "persil proszek", "--kind", "both")
        out = run("query", "batch", self.ledger, "--max", "3").stdout
        token = out.split("navigate: about:blank#pr=")[1].split()[0]
        spec = json.loads(base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)).decode("utf-8"))
        self.assertEqual(spec["engine"], "www.google.pl")
        self.assertEqual([q["text"] for q in spec["queries"]], ["persil 10 kg", "vizir 7,15 kg", "ariel 5,5 kg"])
        self.assertIn("2 left after this batch", out)

    def test_leads_that_repeat_known_cards_close_themselves(self) -> None:
        shard = Path(self.tmp.name) / "leads.jsonl"
        lines = [
            {"type": "offer", "source": "B2", "url": "https://allegro.pl/oferta/1",
             "title": "Vizir Proszek Do Prania Kolorowych Tkanin, 4.4 kg, 80 Prań 53,99 zł 90 zł Allegro +10,49 zł za wysyłkę",
             "search_price": "53,99 zł"},
            {"type": "lead", "text": "WyprzedażVizir Proszek Do Prania Kolorowych Tkanin, 4.4 kg, 80 Prań53,99 zł90 złAllegro+10,49 zł",
             "search_price": "53,99 zł"},
            {"type": "lead", "text": "Persil Color Proszek do prania 36,95 zł i inne ceny", "search_price": "36,95 zł"},
            {"type": "lead", "text": "Ariel 10 kg za 65 zł?! YouTube · Wyświetlenia: 3 tys.", "search_price": "65 zł"},
            {"type": "lead", "text": "CzystySklep.plhttps://www.czystysklep.pl/vizir-m1650Vizir proszek 39,99 zł",
             "search_price": "39,99 zł"},
            {"type": "lead", "text": "Omo Professional 5.4kg 49,99 zł Aston", "search_price": "49,99 zł"},
        ]
        shard.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in lines) + "\n", encoding="utf-8")
        self.assertIn("leads_closed=4", run("import", self.ledger, str(shard)).stdout)
        data = self.data()
        self.assertEqual([l["status"] for l in data["leads"]], ["done", "done", "done", "done", "pending"])
        self.assertEqual(data["leads"][0]["offer"], "offer-0001")
        self.assertEqual(data["families"][0]["name"], "Persil Color Proszek do prania")
        self.assertIn("czystysklep.pl", {s["name"] for s in data["sources"]})


class MultipackTest(LedgerCase):
    def rank_json(self, metric: str, *extra: str) -> list[dict]:
        result = run("rank", self.ledger, "--metric", metric, "--json", *extra)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_audit_catches_multipack_titles_without_pack_count(self) -> None:
        titles = ["Old Spice Whitewater 6 x 50ml", "2x Old Spice Epic Legend 50 ml", "Zestaw 3 szt. Old Spice",
                  "Old Spice 50 ml x 6", "Deo 4-pak"]
        ids = [self.add(f"https://shop.example/{i}", t) for i, t in enumerate(titles)]
        single = self.add("https://shop.example/single", "Old Spice Original 50 ml, 1 szt.")
        for entry_id, title in zip(ids + [single], titles + ["Old Spice Original 50 ml, 1 szt."]):
            self.confirm(entry_id, "60", title=title, delivery_price="0")
        self.cover("shop.example")
        output = run("audit", self.ledger).stdout
        for entry_id in ids:
            self.assertIn(f"{entry_id}: title reads like a multipack", output)
        self.assertNotIn(f"{single}: title reads like", output)
        run("set", self.ledger, "--id", ",".join(ids[:4]), "--field", "pack_count=6")
        run("set", self.ledger, "--id", ids[4], "--field", "pack_none=4-pak is the brand line name")
        self.assertEqual(run("audit", self.ledger).returncode, 0, run("audit", self.ledger).stdout)
        run("set", self.ledger, "--id", ids[0], "--field", "pack_count=1.5")
        self.assertIn("pack_count must be a whole number", run("audit", self.ledger).stdout)

    def test_piece_metric_compares_multipacks_per_item(self) -> None:
        single = self.add("https://shop.example/single", "Stick 50 ml")
        six = self.add("https://shop.example/six", "Stick 6 x 50 ml")
        self.confirm(single, "10.99", delivery_price="0", quantity_value="50", quantity_unit="ml",
                     title="Stick 50 ml")
        self.confirm(six, "63.00", delivery_price="4.50", pack_count="6",
                     quantity_value="50", quantity_unit="ml", title="Stick 6 x 50 ml")
        self.cover("shop.example")
        self.assertEqual([(r["id"], r["value"]) for r in self.rank_json("effective")],
                         [(single, "10.99"), (six, "67.50")])
        piece = self.rank_json("piece")
        self.assertEqual([(r["id"], r["value"], r["pack_count"]) for r in piece],
                         [(single, "10.99", "1"), (six, "11.25", "6")])
        unit = self.rank_json("unit")
        self.assertEqual([(r["id"], r["value"]) for r in unit], [(six, "210.00"), (single, "219.80")])
        self.assertIn("Stick 6 x 50 ml [6x]", run("rank", self.ledger, "--metric", "piece").stdout)

    def test_piece_uses_promo_packs_and_coupon(self) -> None:
        a = self.add("https://shop.example/a", "Stick 50 ml")
        self.confirm(a, "20", promo="2+1", delivery_price="3", coupon_price="35", quantity_value="50",
                     quantity_unit="ml")
        self.cover("shop.example")
        self.assertEqual(self.rank_json("piece")[0]["value"], "12.67")

    def test_report_shows_items_per_pack_and_per_item_price(self) -> None:
        single = self.add("https://shop.example/single", "Stick 50 ml")
        six = self.add("https://shop.example/six", "Stick 6 x 50 ml")
        self.confirm(single, "10.99", delivery_price="0", quantity_value="50", quantity_unit="ml")
        self.confirm(six, "63.00", delivery_price="4.50", pack_count="6", quantity_value="50", quantity_unit="ml")
        self.cover("shop.example")
        out = str(Path(self.tmp.name) / "report.html")
        result = subprocess.run([sys.executable, str(RENDER), self.ledger, out, "--metric", "piece",
                                 "--metric", "effective", "--lang", "pl"],
                                capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        html = Path(out).read_text(encoding="utf-8")
        self.assertIn("Za sztukę", html)
        self.assertIn("6 × 50 ml", html)
        self.assertIn("10,50\u00a0zł/szt.", html)


class ThroughputTest(LedgerCase):
    def test_same_marketplace_offer_under_two_urls_is_one_row(self) -> None:
        a = self.add("https://www.amazon.pl/Old-Spice-Whitewater/dp/B0059HA9HS/ref=asc_df?tag=x&psc=1")
        dup = run("add", self.ledger, "--source", "t", "--url", "https://www.amazon.pl/dp/B0059HA9HS?th=1")
        self.assertEqual(dup.returncode, 2)
        self.assertIn(f"same offer already exists: {a} (amazon.pl:B0059HA9HS)", dup.stderr)
        b = self.add("https://allegro.pl/oferta/old-spice-whitewater-50ml-15020782825")
        shard = Path(self.tmp.name) / "s.jsonl"
        shard.write_text(json.dumps({"type": "offer", "source": "B2", "url":
                                     "https://allegro.pl/produkt/old-spice-x?offerId=15020782825"}) + "\n",
                         encoding="utf-8")
        self.assertIn("duplicates=1", run("import", self.ledger, str(shard)).stdout)
        self.assertEqual(len(self.data()["entries"]), 2)
        self.assertEqual(self.data()["entries"][1]["product_key"], "allegro.pl:15020782825")
        self.assertNotEqual(a, b)

    def test_bulk_set_and_rows_triage(self) -> None:
        a = self.add("https://shop.example/a", "Old Spice spray 150 ml")
        b = self.add("https://shop.example/b", "Old Spice żel pod prysznic")
        c = self.add("https://shop.example/c", "Old Spice sztyft 50 ml")
        listing = run("rows", self.ledger, "--status", "pending", "--match", "spray|żel")
        self.assertIn(f"{a} | - | shop.example | Old Spice spray 150 ml", listing.stdout)
        self.assertNotIn(c, listing.stdout)
        self.assertIn("rows=2", listing.stdout)
        result = run("set", self.ledger, "--id", f"{a},{b}", "--status", "rejected — evidence",
                     "--reason", "not a stick (title)")
        self.assertEqual(result.stdout.split(), [a, b])
        statuses = {e["id"]: e["status"] for e in self.data()["entries"]}
        self.assertEqual((statuses[a], statuses[b], statuses[c]), ("rejected — evidence",) * 2 + ("pending",))
        self.assertEqual(run("set", self.ledger, "--id", "offer-0099", "--status", "pending").returncode, 2)

    def test_import_parts_fill_url_and_normalize_worker_terms(self) -> None:
        a = self.add("https://shop.example/a", "A")
        b = self.add("https://shop.example/b", "B")
        part1 = Path(self.tmp.name) / "shard-A-part1.jsonl"
        part2 = Path(self.tmp.name) / "shard-A-part2.jsonl"
        part1.write_text(json.dumps({"type": "offer", "id": a, "source": "worker A", "status": "unconfirmed",
                                     "reason": "out of stock", "delivery_price": "unknown",
                                     "quantity_value": "50", "quantity_unit": "unknown (title)"}) + "\n",
                         encoding="utf-8")
        part2.write_text("\n".join(json.dumps(x) for x in [
            {"type": "offer", "id": b, "source": "worker A", "status": "unconfirmed", "reason": "no seller"},
            {"type": "source", "name": "shop.example", "access": "browser", "note": "HTTP 403",
             "terms": {"delivery_price": "20.00 netto", "free_delivery_threshold": "199 (app only)",
                       "note": "blocked fetch", "coupon_checked": "none"},
             "sellers": {"S": {"delivery_price": "8,99", "note": "x"}}},
        ]) + "\n", encoding="utf-8")
        result = run("import", self.ledger, str(part1), str(part2))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("updated=2", result.stdout)
        data = self.data()
        row = data["entries"][0]
        self.assertNotIn("delivery_price", row)
        self.assertIn("delivery as written: unknown", row["delivery_unknown"])
        self.assertNotIn("quantity_unit", row)
        source = next(s for s in data["sources"] if s["name"] == "shop.example")
        self.assertNotIn("delivery_price", source["terms"])
        self.assertEqual(source["terms"]["free_delivery_threshold"], "unknown")
        self.assertIn("note: blocked fetch", source["terms"]["delivery_note"])
        self.assertEqual(source["sellers"]["S"]["delivery_price"], "8.99")
        self.assertEqual(run("source", "terms", self.ledger, "shop.example", "--field",
                             "delivery_price=9.90").returncode, 0)
        memory = json.loads(self.memory.read_text(encoding="utf-8"))
        self.assertEqual(memory["shop.example"]["access"], "browser")

    def test_remembered_browser_domains_skip_the_fetch_workers(self) -> None:
        self.add("https://hard.example/a", "A")
        run("source", "add", self.ledger, "hard.example")
        run("source", "access", self.ledger, "hard.example", "--mode", "browser", "--reason", "HTTP 403")
        other = str(Path(self.tmp.name) / "second.json")
        run("init", other)
        for i, price in enumerate(("19,99 zł", "9,99 zł", "14,99 zł")):
            run("add", other, "--source", "t", "--url", f"https://hard.example/p{i}", "--title", f"P{i}")
            run("set", other, "--id", f"offer-000{i + 1}", "--field", f"search_price={price}")
        run("add", other, "--source", "t", "--url", "https://easy.example/x", "--title", "X")
        run("set", other, "--id", "offer-0004", "--field", "search_price=5,00 zł")
        run("add", other, "--source", "t", "--url", "https://easy2.example/y", "--title", "Y")
        out_dir = Path(self.tmp.name) / "packages"
        result = run("package", other, "--out-dir", str(out_dir))
        self.assertIn("offers=2 browser_queue=3", result.stdout)
        listing = Path(self.tmp.name) / "list.json"
        queue = run("queue", other, "--out", str(listing), "--limit", "2")
        self.assertIn("remembered: HTTP 403", queue.stdout)
        self.assertEqual(json.loads(listing.read_text(encoding="utf-8")),
                         [["offer-0002", "https://hard.example/p1"], ["offer-0003", "https://hard.example/p2"]])
        run("source", "add", other, "hard.example")
        run("source", "access", other, "hard.example", "--mode", "fetch")
        self.assertNotIn("hard.example", json.loads(self.memory.read_text(encoding="utf-8")))

    def test_queue_interleaves_domains_and_lists_missing_terms(self) -> None:
        rows = [("a.example", "3,00 zł"), ("a.example", "1,00 zł"), ("b.example", "2,00 zł")]
        for i, (domain, price) in enumerate(rows):
            entry = self.add(f"https://{domain}/p{i}")
            run("set", self.ledger, "--id", entry, "--field", f"search_price={price}",
                "--field", "needs_browser=HTTP 403")
        listing = Path(self.tmp.name) / "list.json"
        run("queue", self.ledger, "--out", str(listing))
        self.assertEqual([item[0] for item in json.loads(listing.read_text(encoding="utf-8"))],
                         ["offer-0002", "offer-0003", "offer-0001"])
        self.confirm("offer-0003", "2.00")
        terms = Path(self.tmp.name) / "terms.json"
        out = run("queue", self.ledger, "--terms", "--out", str(terms))
        self.assertIn("terms:b.example | https://b.example/", out.stdout)
        self.assertEqual(json.loads(terms.read_text(encoding="utf-8")), [["terms:b.example", "https://b.example/"]])
