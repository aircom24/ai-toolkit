"""Tests for the price-research ledger tool."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOL = Path(__file__).resolve().parent.parent / "tools" / "price_ledger.py"


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(TOOL), *args], capture_output=True, text=True, check=False
    )


class LedgerCase(unittest.TestCase):
    """Fresh ledger per test plus helpers to add, confirm and cover offers."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.ledger = str(Path(self.tmp.name) / "ledger.json")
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
            "--field", "image_url=https://shop.example/a.jpg")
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

    def test_init_rejects_unknown_depth(self) -> None:
        other = str(Path(self.tmp.name) / "other.json")
        self.assertEqual(run("init", other, "--scope", '{"depth":"huge"}').returncode, 2)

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
        self.assertIn("source shop.example: not searched", output)
        self.assertIn("no product families registered", output)
        self.assertIn("no saturation round recorded", output)
        run("source", "done", self.ledger, "shop.example", "--pages", "3")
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
        run("source", "done", self.ledger, "shop.example", "--pages", "1")
        run("family", "add", self.ledger, "Family")
        run("family", "done", self.ledger, "Family", "--via", "shop search")
        run("saturation", self.ledger, "--new-rows", "0")
        self.assertIn("no search engine searched", run("audit", self.ledger).stdout)
        run("source", "add", self.ledger, "bing.com", "--kind", "search")
        run("source", "done", self.ledger, "bing.com", "--pages", "1")
        self.assertEqual(run("audit", self.ledger).returncode, 0)

    def test_quick_depth_skips_coverage_gates(self) -> None:
        quick = str(Path(self.tmp.name) / "quick.json")
        run("init", quick, "--scope", '{"depth":"quick"}')
        entry_id = run("add", quick, "--source", "s", "--url", "https://shop.example/a").stdout.strip()
        run("set", quick, "--id", entry_id, "--status", "unconfirmed", "--reason", "no stock proof")
        self.assertIn("no search engine searched", run("audit", quick).stdout)
        self.search(quick)
        result = run("audit", quick)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("not exhaustive", result.stdout)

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
        self.assertIn("added=1 duplicates=1 sources=1 families=1", result.stdout)
        data = self.data()
        self.assertEqual(data["entries"][1]["item_price"], "59.90")
        self.assertEqual({s["name"]: s["status"] for s in data["sources"]},
                         {"shop.example": "pending", "other.example": "done"})
        self.assertEqual(data["families"][0]["status"], "done")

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

    def test_unit_rank_rejects_unknown_and_mixed_units(self) -> None:
        a = self.add("https://shop.example/a", "A")
        b = self.add("https://shop.example/b", "B")
        self.confirm(a, "10", quantity_value="1", quantity_unit="kg")
        self.confirm(b, "10", quantity_value="1", quantity_unit="l")
        self.cover("shop.example")
        result = run("rank", self.ledger, "--metric", "unit")
        self.assertEqual(result.returncode, 2)
        self.assertIn("mixes units", result.stderr)
        run("set", self.ledger, "--id", b, "--field", "quantity_unit=bag")
        self.assertIn("unknown quantity_unit", run("rank", self.ledger, "--metric", "unit").stderr)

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
