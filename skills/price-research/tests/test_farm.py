"""Tests of the agent farm (tools/farm): URL normalization, math, promo extraction, the pipeline, the server."""

from __future__ import annotations

import json
import sys
import threading
import unittest
import urllib.request
from decimal import Decimal
from http.server import ThreadingHTTPServer
from pathlib import Path

FARM = Path(__file__).resolve().parents[1] / "tools" / "farm"
sys.path.insert(0, str(FARM))

import math_engine as me  # noqa: E402
from agents import Run, extract_promo  # noqa: E402
from server import Farm, make_handler  # noqa: E402
from sources import SampleSource  # noqa: E402
from store import Store  # noqa: E402
from urlnorm import normalize_url, url_hash  # noqa: E402


def run_search(phrase: str, store: Store, pace: float = 0, **kwargs) -> tuple[dict, list[dict]]:
    kwargs.setdefault("domain_limit", 5)  # the sample data has six shops, so the limit is exercised
    events: list[dict] = []
    run = Run(phrase, source=SampleSource(), store=store, emit=events.append, pace=pace, **kwargs)
    return run.run(), events


class UrlTests(unittest.TestCase):
    def test_tracking_and_www_are_dropped(self):
        a = "https://www.sfd.pl/sklep/wpc-80-standard?utm_source=google&utm_medium=cpc"
        b = "https://sfd.pl/sklep/wpc-80-standard/?gclid=abc#opinie"
        self.assertEqual(normalize_url(a), "https://sfd.pl/sklep/wpc-80-standard")
        self.assertEqual(url_hash(a), url_hash(b))

    def test_real_parameters_are_kept_and_sorted(self):
        self.assertEqual(normalize_url("https://shop.pl/p?b=2&a=1&utm_x=3"), "https://shop.pl/p?a=1&b=2")


class MathTests(unittest.TestCase):
    def test_bundle_two_plus_one(self):
        q = me.quote("protein", "69.00", "900", "g", promo=me.parse_mechanic("2+1"),
                     delivery=me.Delivery(price=Decimal("14.99"), free_from=Decimal("199")))
        self.assertEqual((q.packs, me.money(q.total)), (3, Decimal("152.99")))
        self.assertEqual(me.money(q.unit_price), Decimal("56.66"))

    def test_three_for_two_is_two_plus_one(self):
        promo = me.parse_mechanic("3 za 2")
        self.assertEqual((promo.paid, promo.free, promo.packs), (2, 1, 3))

    def test_second_half_price_reaches_free_delivery(self):
        q = me.quote("protein", "69.99", "1", "kg", promo=me.parse_mechanic("second:-50%"),
                     delivery=me.Delivery(price=Decimal("9.99"), free_from=Decimal("99")))
        self.assertEqual((me.money(q.goods), q.delivery), (Decimal("104.99"), Decimal(0)))

    def test_membership_delivery(self):
        delivery = me.Delivery(price=Decimal("9.99"), programs={"allegro-smart": Decimal(0)})
        self.assertEqual(me.quote("protein", "199", "3", "kg", delivery=delivery).delivery, Decimal("9.99"))
        self.assertEqual(me.quote("protein", "199", "3", "kg", delivery=delivery,
                                  memberships={"allegro-smart"}).delivery, Decimal(0))

    def test_multipack_per_100_ml(self):
        q = me.quote("deodorant", "89.00", "150", "ml", pack_count=6, delivery=me.Delivery(price=Decimal(0)))
        self.assertEqual(me.money(q.unit_price), Decimal("9.89"))

    def test_best_quote_keeps_single_pack_when_promo_is_worse(self):
        q = me.best_quote("protein", "100", "1", "kg", promo=me.parse_mechanic("each:3@99"),
                          delivery=me.Delivery(price=Decimal(50), free_from=Decimal(200)))
        self.assertEqual(q.packs, 3)  # 297 with free delivery beats 150 for one pack
        q = me.best_quote("protein", "100", "1", "kg", promo=me.parse_mechanic("price:120"),
                          delivery=me.Delivery(price=Decimal(0)))
        self.assertEqual(me.money(q.total), Decimal("100.00"))

    def test_incomparable_unit_and_unknown_delivery_fail(self):
        with self.assertRaises(me.MathError):
            me.quote("protein", "10", "100", "ml", delivery=me.Delivery(price=Decimal(0)))
        with self.assertRaises(me.MathError):
            me.quote("protein", "10", "1", "kg", delivery=me.Delivery())


class AmountTests(unittest.TestCase):
    def test_pack_and_amount_text(self):
        self.assertEqual(me.pack_text("150", "ml", 6), "6 × 150 ml")
        self.assertEqual(me.pack_text("26", "pran"), "26 prań")
        self.assertEqual(me.amount_text("kg", Decimal("2.7")), "2,7 kg")
        self.assertEqual(me.amount_text("l", Decimal("0.9")), "900 ml")

    def test_ranking_rows_say_how_much_you_get(self):
        store = Store(":memory:")
        result, _ = run_search("odżywka białkowa", store, captcha_policy="skip")
        store.close()
        amounts = {row["shop"] + " " + row["variant"]: row["amount"] for row in result["ranking"]}
        self.assertEqual(amounts["sfd.pl Truskawka 900 g"], "3 × 900 g = 2,7 kg")
        self.assertEqual(amounts["kfd.pl Ciastko 2 kg"], "2 kg")
        self.assertEqual(result["metrics"]["shops_total"], 5)


class SettingsTests(unittest.TestCase):
    def test_settings_file(self):
        import tempfile
        from server import load_settings
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.json"
            self.assertEqual(load_settings(path), {})
            path.write_text('{"memberships": ["allegro-smart"], "domain_limit": 3}')
            self.assertEqual(load_settings(path)["memberships"], ["allegro-smart"])
            path.write_text('{"memberships": "allegro-smart"}')
            with self.assertRaises(SystemExit):
                load_settings(path)


class PromoExtractionTests(unittest.TestCase):
    def test_banners(self):
        self.assertEqual(extract_promo("Promocja: 2+1 gratis")[0].packs, 3)
        self.assertEqual(extract_promo("3 za 2 na dezodoranty")[0].paid, 2)
        self.assertEqual(extract_promo("Drugi produkt -50% przy zakupie")[0].kind, "second_pct")
        promo, coupon, text = extract_promo("Użyj kodu KFD10 i zapłać 10% mniej")
        self.assertEqual((coupon, promo.code), (Decimal("10"), "KFD10"))
        self.assertIn("-10%", text)
        self.assertEqual(extract_promo("Nowość w ofercie")[0].kind, "none")


class LivePageRulesTests(unittest.TestCase):
    """Rules that read real shop pages; checked on page text, without a browser."""

    def setUp(self):
        import live
        self.live = live

    def test_shop_unit_price_beats_a_wrong_size(self):
        size, how = self.live.page_size("11,06 zł\n22.12 zł / 100 ml, w tym VAT\nPojemność: 50 ml", 11.06)
        self.assertEqual(size, ("50", "ml", 1))
        self.assertIn("cena jednostkowa", how)
        self.assertEqual(self.live.page_size("Waga: 2,25 kg", 109.0)[0], ("2.25", "kg", 1))
        self.assertEqual(self.live.page_size("nic", 10)[0], None)

    def test_product_form_and_name_match(self):
        phrase = "Antyperspirant w sztyfcie Old Spice"
        self.assertEqual(self.live.other_form(phrase, "Old Spice Oasis w sprayu 6 x 150ml"), "spray")
        self.assertEqual(self.live.other_form(phrase, "Old Spice deo sztyft 50ml"), "")
        for typo in ("Antyperspirant w sztywcie old soice", "Antyperspirant w sztuwcie old spice"):
            self.assertEqual(self.live.other_form(typo, "Old Spice w sprayu 150ml"), "spray")
        self.assertEqual(self.live.wanted_forms("odżywka białkowa WPC 2kg"), [])
        self.assertTrue(self.live.matches("odżywka białkowa WPC", "ProActive Protein 80 Białko 2250g"))
        self.assertFalse(self.live.matches("Zegarek casio", "Oferta"))

    def test_model_verdicts_are_parsed(self):
        import llm
        answer = {"unit": "kg", "offers": [{"i": 1, "ok": True, "why": "", "packs": 1, "size": 10, "unit": "kg"},
                                          {"i": "2", "ok": False, "why": "karma dla psa"}, {"bad": 1}]}
        original = llm.ask_json
        llm.ask_json = lambda prompt, timeout=120: (answer, 1234, 0.01)
        try:
            verdicts, tokens, cost = llm.judge_cards("karma dla kota", [{"title": "a", "price": "1 zł"},
                                                                       {"title": "b", "price": ""}])
        finally:
            llm.ask_json = original
        self.assertEqual((verdicts["unit"], sorted(verdicts["offers"]), tokens), ("kg", [1, 2], 1234))
        self.assertFalse(verdicts["offers"][2]["ok"])

    def test_buying_quantity_and_rating(self):
        from agents import split_quantity
        self.assertEqual(split_quantity("opony zimowe 225/45/17 dwie sztuki"), ("opony zimowe 225/45/17", 2))
        self.assertEqual(split_quantity("opony 205/55 R16 komplet")[1], 4)
        self.assertEqual(split_quantity("odżywka białkowa WPC 2kg"), ("odżywka białkowa WPC 2kg", 1))
        self.assertEqual(self.live.rating_of({"aggregateRating": {"ratingValue": "9", "bestRating": "10",
                                                                  "reviewCount": "41"}}), {"rating": 4.5, "reviews": 41})
        self.assertEqual(self.live.rating_of({}), {})

    def test_reviews(self):
        from agents import GOOD_REVIEWS, model_key
        self.assertEqual(self.live.card_rating("Sprzedawca: Oponeo.pl | Ocena: 4,5 na 5, (1k+) opinie"),
                         {"rating": 4.5, "reviews": 1000})
        self.assertEqual(model_key("1x opona zimowa Yartu 225/45R17 SW608 94V XL M+S"),
                         model_key("Yartu 225/45R17 SW608 94V XL 180,00 zł Allegro"))
        self.assertTrue(GOOD_REVIEWS.search("opony zimowe 225/45/17 dobre opinie"))
        run = Run("opony zimowe dobre opinie", source=SampleSource(), store=Store(":memory:"), emit=lambda e: None)
        self.assertEqual((run.phrase, run.want_good), ("opony zimowe", True))

    def test_value_pick_prefers_well_rated_cheapest(self):
        run = Run("opony zimowe", source=SampleSource(), store=Store(":memory:"), emit=lambda e: None)
        run.ranking = [
            {"title": "Tania bez opinii", "variant": "a", "unit_price": "150.00", "total_for_qty": "300.00"},
            {"title": "Yartu SW608", "variant": "b", "unit_price": "180.00", "rating": 4.9, "reviews": 30,
             "total_for_qty": "360.00"},
            {"title": "Sentury WinterDragon", "variant": "c", "unit_price": "197.00", "rating": 4.9, "reviews": 156,
             "total_for_qty": "394.00"},
            {"title": "Słaba", "variant": "d", "unit_price": "170.00", "rating": 3.1, "reviews": 200,
             "total_for_qty": "340.00"}]
        run.use_advisor = False  # the balanced rule; the advisor model is not called in tests
        run.pick_value()
        # 4.9 from 156 reviews outweighs 4.9 from 30; unrated and poorly rated offers never win on quality
        self.assertEqual(run.value["title"], "Sentury WinterDragon")
        run.ranking[2]["rating"], run.ranking[2]["reviews"] = 4.6, 40   # now within 0.2 of Yartu: the cheaper wins
        run.pick_value()
        self.assertEqual(run.value["title"], "Yartu SW608")

    def test_balanced_pick_does_not_overpay_for_a_brand(self):
        run = Run("opony zimowe", source=SampleSource(), store=Store(":memory:"), emit=lambda e: None)
        run.use_advisor = False
        run.ranking = [
            {"title": "Sentury", "variant": "a", "unit_price": "197.29"},
            {"title": "Neolin NeoWinter", "variant": "b", "unit_price": "203.00", "rating": 4.4, "reviews": 48},
            {"title": "Firemax FM805+", "variant": "c", "unit_price": "204.00", "rating": 4.8, "reviews": 22},
            {"title": "Mazzini Snow Leopard", "variant": "d", "unit_price": "215.00", "rating": 4.3, "reviews": 252},
            {"title": "Dębica Frigo HP2", "variant": "e", "unit_price": "372.00", "rating": 4.7, "reviews": 3000}]
        run.pick_value()
        # 4.7 from 3000 reviews is not worth 83% more than a 4.8 tyre at 204 zł
        self.assertEqual((run.value["title"], run.value["picked_by"]), ("Firemax FM805+", "rule"))
        self.assertEqual([p["title"] for p in run.picks], ["Firemax FM805+", "Neolin NeoWinter", "Mazzini Snow Leopard"])
        self.assertTrue(all(p["label"] and p["why"] for p in run.picks))

    def test_product_photo_address(self):
        page = {"url": "https://www.oponeo.pl/dane-opony/x/1",
                "ld": [{"@type": "Product", "name": "Firemax", "image": "/ndcr/temp/19351/firemax.webp",
                        "offers": {"@type": "Offer", "price": "204", "priceCurrency": "PLN"}}],
                "meta": {"og:image": "https://www.oponeo.pl/ndcr/images/common/open_graph_logo.png"}}
        self.assertEqual(self.live.image_of(page), "https://www.oponeo.pl/ndcr/temp/19351/firemax.webp")
        self.assertEqual(self.live.image_of({"url": "https://x.pl/p", "ld": [], "meta": {"og:image": "https://x.pl/logo.png"}}), "")

    def test_listing_pages_and_offer_price(self):
        self.assertTrue(self.live.is_listing({"url": "https://eobuwie.com.pl/c/eobuwie/marka:casio"}))
        page = {"ld": [{"@type": "Product", "name": "X 2kg",
                        "offers": {"@type": "Offer", "priceSpecification": [{"price": "99.90", "priceCurrency": "PLN"}]}}]}
        self.assertEqual(self.live.product_of(page)["price"], "99.90")
        # Allegro: a product page that also lists other sellers is still a product page
        allegro = {"url": "https://allegro.pl/oferta/old-spice-deep-sea-6-x-50ml-10919132487",
                   "ld": [{"@type": "ItemList", "itemListElement": []},
                          {"@type": "Product", "name": "Old Spice 6 x 50ml", "offers": {"@type": "Offer", "price": "59.99",
                                                                                      "priceCurrency": "PLN"}}]}
        self.assertFalse(self.live.is_listing(allegro))


class HttpPageTests(unittest.TestCase):
    def test_reader_collects_structured_data_and_text(self):
        import http_page
        html = """<html><head><title>Old Spice sztyft | Sklep</title>
          <meta property="product:price:amount" content="10.99"><meta property="og:title" content="Old Spice">
          <script type="application/ld+json">{"@type": "Product", "name": "Old Spice sztyft 50 ml",
            "offers": {"@type": "Offer", "price": "10.99", "priceCurrency": "PLN"}}</script>
          <script>var ignored = "123 zł";</script></head>
          <body><h1>Old Spice Whitewater</h1><div>21,98 zł / 100 ml</div><p>Pojemność: 50 ml</p></body></html>"""
        reader = http_page._Reader()
        reader.feed(html)
        text = "".join(reader.text)
        self.assertEqual(reader.ld[0]["name"], "Old Spice sztyft 50 ml")
        self.assertEqual((reader.title, reader.h1, reader.meta["product:price:amount"]),
                         ("Old Spice sztyft | Sklep", ["Old Spice Whitewater"], "10.99"))
        self.assertIn("21,98 zł / 100 ml", text)
        self.assertNotIn("ignored", text)


    def test_a_ban_page_is_not_taken_for_a_product_page(self):
        import http_page
        self.assertTrue(http_page.BLOCKED.search("Zostałeś zablokowany. Dlaczego zostałeś zablokowany?"))
        self.assertTrue(http_page.BLOCKED.search('<iframe src="https://geo.captcha-delivery.com/captcha/?t=bv">'))


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")

    def tearDown(self):
        self.store.close()

    def test_protein_run_finds_the_cheapest_and_reports_every_step(self):
        result, events = run_search("odżywka białkowa WPC 2kg", self.store, pace=0.002, captcha_policy="skip")
        self.assertEqual(result["state"], "done")
        self.assertEqual((result["best_deal"]["shop"], result["best_deal"]["unit_price"]), ("amazon.pl", "52.50"))
        kinds = {e["kind"] for e in events}
        self.assertTrue({"dedupe", "limit", "captcha", "trap", "leader", "run_done"} <= kinds)
        self.assertEqual(result["metrics"]["duplicates"], 1)
        self.assertEqual([e["seq"] for e in events], list(range(1, len(events) + 1)))
        for event in events:
            self.assertTrue({"from_agent", "to_agent", "status", "human_message", "metrics", "best_deal"} <= set(event))
        agents = events[-1]["agents"]
        self.assertEqual({a for a, info in agents.items() if info["status"] == "NOT_SUPPORTED_YET"}, {"solver"})
        self.assertEqual(result["team"]["extractor-1"], "Ola Wiertło")
        workers = {e["from_agent"] for e in events if e["kind"] == "fetch"}
        self.assertGreater(len(workers), 1)  # shops are opened by more than one extractor

    def test_team_size_is_capped_by_names(self):
        result, _ = run_search("persil", self.store, extractors=99, analysts=0, captcha_policy="skip")
        roles = [aid.split("-")[0] for aid in result["team"]]
        self.assertEqual((roles.count("extractor"), roles.count("analyst")), (6, 1))

    def test_second_run_reads_pages_from_the_cache(self):
        first, _ = run_search("odżywka białkowa WPC", self.store, captcha_policy="resolve")
        second, events = run_search("odżywka białkowa WPC", self.store, captcha_policy="resolve")
        self.assertGreater(first["metrics"]["kb_total"], 0)
        self.assertEqual(second["metrics"]["kb_total"], 0)
        self.assertEqual(second["metrics"]["cache_hits"], 5)
        self.assertFalse(any(e["kind"] == "captcha" for e in events))

    def test_membership_and_domain_limit(self):
        result, _ = run_search("Old Spice antyperspirant", self.store, memberships=["allegro-smart"],
                               domain_limit=2, captcha_policy="skip")
        self.assertEqual(result["metrics"]["domains_limit"], 2)
        self.assertLessEqual(len({row["shop"] for row in result["ranking"]}), 2)

    def test_a_broken_page_does_not_stop_the_team(self):
        class Flaky(SampleSource):
            def fetch(self, url):
                if "kfd.pl" in url:
                    raise ValueError("unexpected page shape")
                return super().fetch(url)

        events: list[dict] = []
        run = Run("odżywka białkowa", source=Flaky(), store=self.store, emit=events.append, pace=0,
                  captcha_policy="skip")
        result = run.run()
        self.assertEqual(result["state"], "done")
        self.assertEqual(result["metrics"]["domains_done"], result["metrics"]["shops_total"])
        self.assertTrue(any("kfd.pl: nie udało się odczytać strony" in e["human_message"] for e in events))

    def test_a_banned_shop_is_skipped_without_asking_the_user(self):
        from sources import SiteBlocked

        class Banned(SampleSource):
            shown = []
            def fetch(self, url):
                if "kfd.pl" in url:
                    raise SiteBlocked(url)
                return super().fetch(url)
            def wait_for_shop(self, url):
                self.shown.append(url)
                return True

        events: list[dict] = []
        run = Run("odżywka białkowa", source=Banned(), store=self.store, emit=events.append, pace=0,
                  captcha_policy="watch")
        result = run.run()
        self.assertEqual(result["state"], "done")
        self.assertFalse([u for u in Banned.shown if "kfd.pl" in u])   # nothing to solve: no window shown
        self.assertIn("kfd.pl", run.blocked)
        self.assertEqual(result["metrics"]["rejected_by"].get("sklep zablokował farmę"), 1)
        self.assertTrue(any("kfd.pl zablokował farmę" in e["human_message"] for e in events))
        self.assertFalse(any(e["kind"] == "captcha" and "kfd.pl" in e["human_message"] for e in events))

    def test_pages_of_one_shop_are_never_fetched_at_once(self):
        import time as clock
        busy: dict[str, int] = {}
        overlap = []
        lock = threading.Lock()

        class Slow(SampleSource):
            DOMAIN_GAP = 0.01
            def fetch(self, url):
                host = url.split("/")[2]
                with lock:
                    busy[host] = busy.get(host, 0) + 1
                    if busy[host] > 1:
                        overlap.append(host)
                clock.sleep(0.02)
                with lock:
                    busy[host] -= 1
                return super().fetch(url)

        run = Run("odżywka białkowa", source=Slow(), store=self.store, emit=lambda e: None, pace=0,
                  captcha_policy="skip", extractors=6)
        self.assertEqual(run.run()["state"], "done")
        self.assertEqual(overlap, [])

    def test_watch_shows_the_captcha_and_waits_for_the_user(self):
        class Watched(SampleSource):
            shown = []
            def wait_for_shop(self, url):
                self.shown.append(url)
                return True   # the user solved it in Chrome's window

        events: list[dict] = []
        run = Run("odżywka białkowa", source=Watched(), store=self.store, emit=events.append, pace=0,
                  captcha_policy="watch")
        result = run.run()
        asked = [e for e in events if e["status"] == "CAPTCHA_WAIT"]
        self.assertTrue(asked and asked[0]["state"] == "waiting" and asked[0]["captcha"]["mode"] == "watch")
        self.assertIn("Otworzyłem okno Chrome", asked[0]["human_message"])
        self.assertTrue(Watched.shown)
        self.assertIn("allegro.pl", {row["shop"] for row in result["ranking"]})   # the blocked shop was read after all
        self.assertEqual(result["state"], "done")

    def test_shop_count_in_the_phrase(self):
        from agents import split_shop_limit
        self.assertEqual(split_shop_limit("opony zimowe 225/45/17 20 sklepów"), ("opony zimowe 225/45/17", 20))
        self.assertEqual(split_shop_limit("baterie AA"), ("baterie AA", None))
        self.assertEqual(split_shop_limit("odżywka białkowa wpi 100 sklepów"), ("odżywka białkowa wpi", 40))
        run = Run("odżywka białkowa 3 sklepy", source=SampleSource(), store=self.store, emit=lambda e: None)
        self.assertEqual((run.phrase, run.domain_limit), ("odżywka białkowa", 3))
        self.assertEqual(Run("odżywka białkowa", source=SampleSource(), store=self.store,
                             emit=lambda e: None).domain_limit, 15)

    def test_unknown_phrase_is_not_supported(self):
        result, events = run_search("rower górski", self.store)
        self.assertEqual(result["state"], "unsupported")
        self.assertEqual(events[-1]["status"], "NOT_SUPPORTED_YET")

    def test_captcha_waits_for_the_user(self):
        events: list[dict] = []
        run = Run("odżywka białkowa", source=SampleSource(), store=self.store, emit=events.append, pace=0,
                  captcha_timeout=5)
        thread = threading.Thread(target=run.run)
        thread.start()
        for _ in range(500):
            if run.captcha:
                break
            threading.Event().wait(0.01)
        self.assertEqual(run.state, "waiting")
        self.assertTrue(run.answer_captcha("resolve"))
        thread.join(5)
        self.assertEqual(run.state, "done")
        self.assertTrue(any(e["kind"] == "captcha" and e["status"] == "ACTIVE" for e in events))
        self.assertIn("allegro.pl", {row["shop"] for row in run.ranking})


class ServerTests(unittest.TestCase):
    def test_search_endpoint_and_state(self):
        store = Store(":memory:")
        farm = Farm(store, "sample", 5, 0)
        server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(farm))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_address[1]}"
        try:
            with urllib.request.urlopen(base + "/api/state") as response:
                self.assertEqual(json.load(response), {"state": "awaiting_command"})
            request = urllib.request.Request(base + "/api/search", data=json.dumps({"phrase": "persil"}).encode(),
                                             headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(request) as response:
                self.assertEqual(response.status, 202)
            farm.run.answer_captcha("skip")
            for _ in range(500):
                if farm.history and farm.history[-1]["kind"] == "run_done":
                    break
                if farm.run.captcha:
                    farm.run.answer_captcha("skip")
                threading.Event().wait(0.01)
            with urllib.request.urlopen(base + "/api/state") as response:
                state = json.load(response)
            self.assertEqual((state["state"], state["unit_label"]), ("done", "zł/pranie"))
            with urllib.request.urlopen(base + "/") as response:
                self.assertIn(b"DealHunter Farm", response.read())
        finally:
            server.shutdown()
            server.server_close()
            store.close()


class ProductProfileTests(unittest.TestCase):
    """One product, several metrics: a multipack of pouches is compared per kg and per piece at once."""

    def setUp(self):
        import live
        self.live = live

    def test_a_multipack_has_weight_and_pieces(self):
        self.assertEqual(me.amounts("85", "g", 80), {"kg": Decimal("6.800"), "szt": Decimal("80")})
        self.assertEqual(me.amounts("52", "szt"), {"szt": Decimal("52")})

    def test_quote_uses_the_first_metric_the_offer_has(self):
        q = me.quote("count", "163.80", "85", "g", pack_count=80, metrics=["kg", "szt"], unknown_delivery_ok=True)
        self.assertEqual((q.metric, q.unit_label, str(me.money(q.unit_price))), ("kg", "zł/kg", "24.09"))
        self.assertEqual(q.as_dict()["unit_prices"]["szt"]["price"], "2.05")
        only_pieces = me.quote("count", "163.80", "52", "szt", metrics=["kg", "szt"], unknown_delivery_ok=True)
        self.assertEqual((only_pieces.metric, str(me.money(only_pieces.unit_price))), ("szt", "3.15"))
        with self.assertRaises(me.MathError):
            me.quote("count", "10", "52", "szt", metrics=["kg"], unknown_delivery_ok=True)

    def test_sizes_are_completed_only_when_sources_agree(self):
        complete = self.live.complete_size
        self.assertEqual(complete(("52", "szt", 1), None, {}, ("4420", "g", 1)), ("85", "g", 52))
        self.assertEqual(complete(("6800", "g", 1), None, {"size": 85, "unit": "g", "packs": 80}, None),
                         ("85", "g", 80))
        self.assertEqual(complete(("6800", "g", 1), None, {"size": 50, "unit": "g", "packs": 80}, None),
                         ("6800", "g", 1))
        self.assertEqual(complete(("52", "szt", 1), None, {}, None), ("52", "szt", 1))

    def test_profile_without_the_model(self):
        titles = ["Sheba 80x85g", "Sheba 40x85g", "Sheba 52 szt", "Sheba 12x85 g", "Sheba 36x50 g"]
        self.assertEqual(self.live.metrics_from_titles(titles), ["kg", "szt"])
        self.assertEqual(self.live.metrics_from_titles(["Zegarek Casio", "Casio G-Shock"]), ["item"])

    def test_profile_from_the_model(self):
        import llm
        self.assertEqual(llm.profile_metrics({"metrics": ["g", "szt", "kg", "bogus"]}), ["kg", "szt"])
        self.assertEqual(llm.profile_metrics({"unit": "szt"}), ["szt"])
        self.assertEqual(llm.profile_metrics({"metrics": ["item", "szt"]}), ["item"])

    def test_ranking_keeps_the_analysts_metric_unless_few_offers_have_it(self):
        def row(name, prices):
            first = next(iter(prices))
            return {"variant": name, "metric": first, "unit_price": prices[first], "unit_label": "",
                    "unit_prices": {m: {"price": p, "label": me.METRICS[m][2]} for m, p in prices.items()}}

        def settle(rows):
            run = Run("karma", source=SampleSource(), store=Store(":memory:"), emit=lambda e: None, pace=0)
            run.category, run.profile, run.ranking = "count", ["kg", "szt"], rows
            run.settle_metric()
            return run

        run = settle([row("a", {"kg": "24.09", "szt": "2.05"}), row("b", {"kg": "36.00", "szt": "1.80"}),
                      row("c", {"szt": "3.15"}), row("d", {"kg": "20.00"})])
        self.assertEqual(run.primary(), "kg")
        self.assertEqual([r["variant"] for r in run.ranking], ["d", "a", "b", "c"])
        self.assertEqual(run.best["variant"], "d")
        run = settle([row("a", {"kg": "24.09", "szt": "2.05"}), row("b", {"szt": "1.80"}), row("c", {"szt": "3.15"})])
        self.assertEqual((run.primary(), run.unit_label, run.best["variant"]), ("szt", "zł/szt.", "b"))

class TrapWordsTests(unittest.TestCase):
    def test_a_trap_word_the_user_asked_for_is_the_product(self):
        def run(phrase, judged=None):
            source = SampleSource()
            source.card_info = {"u": judged} if judged else {}
            return Run(phrase, source=source, store=Store(":memory:"), emit=lambda e: None)
        self.assertFalse(run("karma dla kota w zaszetkach sheba").is_trap("Sheba Saszetki 120x85g", {"url": "u"}))
        self.assertTrue(run("karma dla kota sheba").is_trap("Sheba próbka 85g", {"url": "u"}))
        self.assertTrue(run("odżywka białkowa WPC").is_trap("WPC saszetka 30g", {"url": "u"}))
        self.assertFalse(run("odżywka białkowa WPC", {"ok": True}).is_trap("WPC saszetka 30g", {"url": "u"}))


class DeliveryAndCardsTests(unittest.TestCase):
    def setUp(self):
        import live
        self.live = live

    def test_delivery_is_read_from_structured_data(self):
        offer = {"@type": "Offer", "price": "41.92", "priceCurrency": "PLN", "shippingDetails": [
            {"@type": "OfferShippingDetails", "shippingRate": {"value": "49.99", "currency": "PLN"}},
            {"@type": "OfferShippingDetails", "shippingRate": {"value": "59,99", "currency": "PLN"}},
            {"@type": "OfferShippingDetails", "shippingRate": {"value": "5", "currency": "EUR"}}]}
        self.assertEqual(self.live.shipping_of(offer), {"price": "49.99"})
        self.assertIsNone(self.live.shipping_of({"price": "1"}))
        page = {"ld": [{"@type": "Product", "name": "Sheba 40x85 g", "offers": offer}]}
        self.assertEqual(self.live.product_of(page)["shipping"], {"price": "49.99"})
        free_from = {"shippingDetails": {"shippingRate": {"value": "0.00", "currency": "PLN"},
                                         "freeShippingThreshold": {"value": "99.00", "currency": "PLN"}}}
        self.assertEqual(self.live.shipping_of(free_from), {"free_from": "99.00"})
        small = me.quote("count", "20", "85", "g", pack_count=12, delivery=me.Delivery.from_dict({"free_from": "99"}),
                         unknown_delivery_ok=True)
        self.assertEqual(small.delivery_note, "dostawa nie wliczona (jeszcze nieznana)")

    def test_the_paid_price_beats_msrp_and_list_price(self):
        offer = {"@type": "Offer", "availability": "InStock", "priceSpecification": [
            {"priceType": "https://schema.org/MSRP", "price": "2.04", "priceCurrency": "PLN"},
            {"priceType": "https://schema.org/ListPrice", "price": "122.50", "priceCurrency": "PLN"},
            {"priceType": "https://schema.org/SalePrice", "price": "108.99", "priceCurrency": "PLN"}]}
        page = {"ld": [{"@type": "Product", "name": "Sheba 80x85g", "offers": [offer]}]}
        self.assertEqual(self.live.product_of(page)["price"], "108.99")
        self.assertEqual(self.live.paid_spec([{"priceType": "MSRP", "price": "2"}, {"price": "99"}])["price"], "99")
        q = me.quote("count", "41.92", "85", "g", pack_count=40, metrics=["kg", "szt"],
                     delivery=me.Delivery.from_dict({"price": "49.99"}))
        self.assertEqual((str(me.money(q.total)), q.delivery_note), ("91.91", "dostawa 49,99 zł"))

    def test_several_sizes_in_several_prices(self):
        # bulk.com: one page, sizes 450 g to 4 kg; the cheapest price is the 450 g bag, not the card's 1 kg
        offers = [{"@type": "Offer", "sku": f"BPB-WPI9-{flavour}-{grams:04d}", "price": price,
                   "priceCurrency": "PLN", "availability": "InStock"}
                  for flavour in ("CHOC", "VANI") for grams, price in ((450, 119), (900, 229), (4000, 925))]
        text = "Rozmiar\n450g\n900g\n1kg\n4kg\nOpis"
        page = {"ld": [{"@type": "Product", "name": "Pure Whey Isolate", "offers": offers}], "text": text,
                "title": "Pure Whey Isolate", "url": "https://bulk.example/wpi"}
        count, sized = self.live.offer_sizes(offers, text)
        self.assertEqual(count, 3)
        self.assertEqual(sorted(sized), [("119.00", ("450", "g", 1)), ("229.00", ("900", "g", 1)),
                                         ("925.00", ("4", "kg", 1))])
        source = self.live.GoogleShoppingSource.__new__(self.live.GoogleShoppingSource)
        url = "https://bulk.example/wpi"
        source.card_titles, source.card_prices = {url: "Pure Whey Isolate WPI 1kg"}, {url: "119,00 zł"}
        source.card_info, source.phrase, source.category = {url: {"size": 1, "unit": "kg"}}, "wpi", "protein"
        source.read = lambda _: dict(page, via="http")
        result = source.fetch(url)
        self.assertEqual({(v["price"], v["quantity"], v["unit"]) for v in result["variants"]},
                         {("119.00", "450", "g"), ("229.00", "900", "g"), ("925.00", "4", "kg")})
        # the same page without sizes in its offers: the card's size must not be pinned to the cheapest price
        for offer in offers:
            offer["sku"] = "WPI"
        result = source.fetch(url)
        self.assertEqual(result["variants"], [])
        self.assertIn("kilka rozmiarów", result["problem"])

    def test_every_card_is_judged_in_batches(self):
        import llm
        seen = []

        def fake(prompt, timeout=120):
            seen.append(prompt.count(" | "))
            return {"metrics": ["kg", "szt"], "offers": [{"i": 1, "ok": False, "why": "inna marka"},
                                                        {"i": 99, "ok": True}]}, 10, 0.001
        original = llm.ask_json
        llm.ask_json = fake
        try:
            cards = [{"title": f"karta {i}", "price": "1 zł"} for i in range(llm.MAX_CARDS + 27)]
            verdicts, tokens, cost = llm.judge_cards("karma", cards)
        finally:
            llm.ask_json = original
        self.assertEqual(sorted(seen), [27, llm.MAX_CARDS])
        self.assertEqual(sorted(verdicts["offers"]), [1, llm.MAX_CARDS + 1])
        self.assertEqual((verdicts["judged"], verdicts["metrics"], tokens), (llm.MAX_CARDS + 27, ["kg", "szt"], 20))


if __name__ == "__main__":
    unittest.main()


class ReaderTests(unittest.TestCase):
    """The reader finds a price and size in a page's text; the code accepts only what is quoted and agrees."""

    def setUp(self):
        import live
        import reader
        self.reader, self.size_of = reader, live.size_of

    def test_excerpt_keeps_prices_and_sizes_of_a_long_page(self):
        text = "menu " * 3000 + "Białko WPC 80 Cena: 129,00 zł Waga netto: 2000 g " + "stopka " * 3000
        cut = self.reader.excerpt(text, ["Białko"])
        self.assertLessEqual(len(cut), self.reader.EXCERPT_LIMIT + 20)
        self.assertIn("129,00 zł", cut)
        self.assertIn("2000 g", cut)

    def test_quotes_and_numbers_are_checked(self):
        source = "Cena 129,00 zł brutto. Masa netto: 2 kg. Stara cena 159,00 zł"
        ok = self.reader.check_price({"value": 129, "quote": "129,00 zł"}, source, 129.0)
        self.assertEqual(ok, (129.0, ""))
        made_up = self.reader.check_price({"value": 99, "quote": "99,00 zł"}, source, 99.0)
        self.assertIn("cytatu", made_up[1])
        off_card = self.reader.check_price({"value": 159, "quote": "159,00 zł"}, source, 129.0)
        self.assertIn("kartą Google", off_card[1])
        self.assertEqual(self.reader.check_size({"value": "2 kg", "quote": "Masa netto: 2 kg"}, source, self.size_of),
                         (("2", "kg", 1), ""))
        self.assertIn("w cytacie", self.reader.check_size({"value": "3 kg", "quote": "Masa netto: 2 kg"}, source,
                                                          self.size_of)[1])

    def test_resolve_builds_a_variant_with_evidence(self):
        page = {"title": "Białko WPC 80", "problem": "na stronie nie ma danych produktu z ceną",
                "reading": {"need": ["price", "size"], "excerpt": "Białko WPC 80 129,00 zł Masa netto: 2 kg",
                            "card_price": 129.0, "card_title": "WPC 80 2kg"}}
        answer = {"fields": {"price": {"value": "129,00", "quote": "129,00 zł"},
                             "size": {"value": "2 kg", "quote": "Masa netto: 2 kg"}}}
        variants, evidence, why = self.reader.resolve(page, answer, self.size_of)
        self.assertEqual(why, "")
        self.assertEqual((variants[0]["price"], variants[0]["quantity"], variants[0]["unit"]), ("129.00", "2", "kg"))
        self.assertEqual(set(evidence), {"cena", "ilość"})
        self.assertEqual(self.reader.resolve(page, None, self.size_of)[0], [])

    def test_order_names_the_fields(self):
        task = self.reader.order("odżywka białkowa", ["size"])
        self.assertEqual([f["name"] for f in task["fields"]], ["size"])
        self.assertIn("ilość w opakowaniu", task["goal"])


class ReaderPipelineTests(unittest.TestCase):
    """A shop page without structured data goes to the reader instead of being dropped; the run counts everything."""

    URL = "https://www.muscle-power.pl/wpc-2kg"

    def setUp(self):
        import llm
        self.store = Store(":memory:")
        self.llm, self.calls = llm, []
        self.real = llm.read_pages

    def tearDown(self):
        self.llm.read_pages = self.real
        self.store.close()

    def source(self):
        url = self.URL

        class NoStructuredData(SampleSource):
            def fetch(self, address):
                page = super().fetch(address)
                if address != url:
                    return page
                return {"title": page["title"], "variants": [], "live": True, "page_kb": 12,
                        "problem": "na stronie nie ma danych produktu z ceną", "problem_code": "no_price",
                        "reading": {"need": ["price", "size"], "card_title": page["title"], "card_price": 129.0,
                                    "excerpt": "Muscle Power WPC 2 kg. Cena: 129,00 zł. Waga: 2 kg."}}
        return NoStructuredData()

    def answer(self, quote="129,00 zł"):
        def read_pages(task, pages):
            self.calls.append((task, pages))
            return {1: {"fields": {"price": {"value": 129, "quote": quote},
                                   "size": {"value": "2 kg", "quote": "Waga: 2 kg"}}}}, 900, 0.001
        self.llm.read_pages = read_pages

    def run_farm(self):
        events: list[dict] = []
        run = Run("odżywka białkowa WPC", source=self.source(), store=self.store, emit=events.append, pace=0,
                  captcha_policy="skip", domain_limit=6)
        run.use_advisor = False
        return run.run(), events

    def test_the_reader_prices_a_page_without_structured_data(self):
        self.answer()
        result, events = self.run_farm()
        self.assertEqual(result["state"], "done")
        row = next(r for r in result["ranking"] if r["shop"] == "muscle-power.pl")
        self.assertEqual((row["base_price"], row["from_text"]["cena"]), ("129.00", "129,00 zł"))
        task, pages = self.calls[0]
        self.assertEqual([f["name"] for f in task["fields"]], ["price", "size"])
        m = result["metrics"]
        self.assertEqual((m["reader_tasks"], m["reader_ok"], m["reader_failed"]), (1, 1, 0))
        self.assertEqual(m["llm"]["reader"]["calls"], 1)
        reader = events[-1]["agents"]["reader"]
        self.assertEqual((reader["given"], reader["done"]), (1, 1))
        self.assertEqual(reader["orders"][0]["spec"]["strony"][0]["sklep"], "muscle-power.pl")

    def test_a_quote_not_on_the_page_is_rejected_and_counted(self):
        self.answer(quote="99,00 zł")
        result, events = self.run_farm()
        self.assertNotIn("muscle-power.pl", {r["shop"] for r in result["ranking"]})
        m = result["metrics"]
        self.assertEqual((m["reader_ok"], m["reader_failed"]), (0, 1))
        self.assertEqual(m["rejected_by"].get("Czytelnik nie potwierdził"), 1)
        self.assertEqual(result["metrics"]["domains_done"], result["metrics"]["shops_total"])
        self.assertTrue(any(e["kind"] == "read" and e["status"] == "REJECTED" for e in events))

    def test_statistics_add_up(self):
        self.answer()
        result, events = self.run_farm()
        m = result["metrics"]
        self.assertEqual(m["rejected"], sum(m["rejected_by"].values()))
        self.assertGreaterEqual(m["links_found"], m["links_kept"])
        self.assertEqual(m["ranked"], len(result["ranking"]))
        self.assertTrue({"Wyszukiwanie Google", "Sklepy i ceny", "Razem"} <= set(m["phases"]))
        self.assertGreaterEqual(m["captcha_shown"], 1)       # allegro.pl asks in the sample data
        self.assertEqual(m["captcha_skipped"], m["captcha_shown"] - m["captcha_solved"])
        agents = events[-1]["agents"]
        for aid in ("scout", "extractor-1", "analyst-1", "judge"):
            self.assertGreater(agents[aid]["done"], 0, aid)
        self.assertEqual(agents["judge"]["done"], len(result["ranking"]))
        self.assertTrue(all(len(a["orders"]) <= 15 for a in agents.values()))


WHEY_BRIEF = {
    "text": "licz białko na 100 g, bez roślinnych",
    "understood": "tylko białko serwatkowe, ranking w zł za kg białka",
    "checks": [{"name": "tylko serwatka", "what": "jedynym źródłem białka w składzie jest serwatka (WPC, WPI); "
                                                  "bez soi, grochu, ryżu ani innych roślinnych"}],
    "measure": {"name": "białko w 100 g", "what": "białko w 100 g produktu z tabeli wartości odżywczych",
                "per": "100g", "label": "białka"},
    "keywords": ["skład", "wartość odżywcza", "białko"],
}


class BriefTests(unittest.TestCase):
    """The user's extra requirements: a brief the user confirms, then checked page by page with quotes."""

    def setUp(self):
        import brief
        import reader
        self.brief, self.reader = brief, reader

    def test_a_brief_is_normalized_and_summarized(self):
        data = self.brief.normalize(WHEY_BRIEF)
        self.assertEqual(self.brief.unit_label(data), "zł/kg białka")
        text = self.brief.summary(data)
        self.assertIn("tylko serwatka", text)
        self.assertIn("Czego nie sprawdzę", text)
        self.assertIn("zł/kg białka", text)

    def test_an_unusable_brief_says_why(self):
        with self.assertRaises(ValueError) as caught:
            self.brief.normalize({"text": "tanio", "measure": {"name": "białko", "what": "x", "per": "porcja"}})
        self.assertIn("per musi być", str(caught.exception))
        with self.assertRaises(ValueError):
            self.brief.normalize({"text": "coś"})

    def test_the_command_line_check(self):
        import tempfile
        from contextlib import redirect_stdout
        from io import StringIO
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "brief.json"
            path.write_text(json.dumps(WHEY_BRIEF, ensure_ascii=False), encoding="utf-8")
            out = StringIO()
            with redirect_stdout(out):
                code = self.brief.main(["brief.py", str(path)])
        self.assertEqual(code, 0)
        self.assertTrue(out.getvalue().startswith("BRIEF=ok"))

    def test_order_carries_checks_and_measure(self):
        task = self.reader.order("odżywka białkowa", [], self.brief.normalize(WHEY_BRIEF))
        kinds = {f["name"]: f["kind"] for f in task["fields"]}
        self.assertEqual(kinds, {"tylko serwatka": "warunek", "białko w 100 g": "miara"})

    def test_verdict_needs_quotes_on_the_page(self):
        data = self.brief.normalize(WHEY_BRIEF)
        page = {"reading": {"excerpt": "Skład: koncentrat białek serwatki. W 100 g: białko 80 g, tłuszcz 6 g"}}
        good = self.reader.verdict(page, {"fields": {
            "tylko serwatka": {"value": "tak", "quote": "koncentrat białek serwatki"},
            "białko w 100 g": {"value": 80, "quote": "białko 80 g"}}}, data)
        self.assertEqual((good["checks"], good["measure"], good["failed"]), ({"tylko serwatka": "tak"}, 80.0, []))
        made_up = self.reader.verdict(page, {"fields": {
            "tylko serwatka": {"value": "tak", "quote": "100% serwatki bez dodatków"},
            "białko w 100 g": {"value": 90, "quote": "białko 90 g"}}}, data)
        self.assertEqual((made_up["unknown"], made_up["measure"]), (["tylko serwatka"], None))


class BriefPipelineTests(unittest.TestCase):
    """With a brief the reader checks every priced page: a contradiction drops the offer, an unknown cannot lead,
    and the ranking is per kg of protein."""

    TEXTS = {
        "amazon.pl": "Skład: koncentrat białek serwatki, izolat białka sojowego. Wartość odżywcza w 100 g: białko 70 g",
        "sfd.pl": "Skład: koncentrat białek serwatki (WPC 80). Wartość odżywcza w 100 g: białko 75 g",
        "kfd.pl": "Skład: koncentrat białek serwatki. Wartość odżywcza w 100 g: białko 80 g",
        "muscle-power.pl": "Opis: świetne białko dla sportowców, smaczne i rozpuszczalne.",
    }

    def setUp(self):
        import llm
        import re as regex
        self.store, self.llm, self.real = Store(":memory:"), llm, llm.read_pages
        texts = self.TEXTS

        def read_pages(task, pages):
            answers = {}
            for i, page in enumerate(pages, 1):
                text = page["excerpt"]
                if "sojow" in text:
                    check = {"value": "nie", "quote": "izolat białka sojowego"}
                elif "serwatki" in text:
                    check = {"value": "tak", "quote": "koncentrat białek serwatki"}
                else:
                    check = {"value": None, "quote": ""}
                found = regex.search(r"białko (\d+) g", text)
                measure = {"value": int(found[1]), "quote": found[0]} if found else {"value": None, "quote": ""}
                answers[i] = {"fields": {"tylko serwatka": check, "białko w 100 g": measure}}
            return answers, 500, 0.001
        llm.read_pages = read_pages

        class WithText(SampleSource):
            def fetch(self, url):
                page = super().fetch(url)
                shop = next((s for s in texts if s in url), "")
                return dict(page, page_text=texts.get(shop, ""))
        self.source = WithText

    def tearDown(self):
        self.llm.read_pages = self.real
        self.store.close()

    def test_whey_only_ranked_per_kg_of_protein(self):
        import brief
        events: list[dict] = []
        run = Run("odżywka białkowa WPC", source=self.source(), store=self.store, emit=events.append, pace=0,
                  captcha_policy="skip", domain_limit=6, brief=brief.normalize(WHEY_BRIEF))
        run.use_advisor = False
        result = run.run()
        self.assertEqual(result["state"], "done")
        shops = {r["shop"] for r in result["ranking"]}
        self.assertNotIn("amazon.pl", shops)                     # soy in the ingredients
        best = result["best_deal"]
        self.assertEqual(best["unit_label"], "zł/kg białka")
        self.assertIn(best["shop"], {"sfd.pl", "kfd.pl"})
        self.assertTrue(best["brief"]["verified"])
        self.assertAlmostEqual(float(best["unit_price"]),
                               float(best["plain_unit_price"]) / (best["measure"] / 100), delta=0.01)
        unknown = [r for r in result["ranking"] if r["shop"] == "muscle-power.pl"]
        self.assertTrue(unknown and not unknown[0]["brief"]["verified"])
        self.assertNotEqual(unknown[0]["unit_label"], "zł/kg białka")   # no protein figure: plain price, at the end
        m = result["metrics"]
        self.assertEqual(m["brief_failed"], 1)
        self.assertEqual(m["rejected_by"].get("nie spełnia wymagań"), 1)
        self.assertGreaterEqual(m["brief_unknown"], 1)
        self.assertEqual(m["domains_done"], m["shops_total"])
        self.assertEqual(events[-1]["brief"]["label"], "zł/kg białka")
        order = events[-1]["agents"]["reader"]["orders"][0]["spec"]
        self.assertIn("tylko serwatka", [f["name"] for f in order["fields"]])


class WebResultsTests(unittest.TestCase):
    """Google's ordinary web results add shops that Google Shopping does not list."""

    RESULTS = [
        {"title": "Odżywka białkowa WPC 80 2 kg – Sklep Mocarz", "url": "https://mocarz.pl/odzywka-bialkowa-wpc-2kg",
         "snippet": "Odżywka białkowa WPC 80, 2 kg. 119,00 zł · Dostępny"},
        {"title": "Białko – Wikipedia", "url": "https://pl.wikipedia.org/wiki/Bia%C5%82ko", "snippet": ""},
        {"title": "Ranking odżywek białkowych 2026", "url": "https://fitblog.pl/blog/ranking-odzywek", "snippet": ""},
        {"title": "Odżywki białkowe – Ceneo", "url": "https://www.ceneo.pl/Odzywki_bialkowe", "snippet": ""},
        {"title": "Odżywki białkowe – kategoria", "url": "https://sklep.pl/kategoria/odzywki", "snippet": ""},
    ]

    def test_only_shop_product_pages_pass_and_the_snippet_price_is_kept(self):
        import live
        results = self.RESULTS

        class FakeChrome:
            def web(self, query, limit=10):
                return {"results": results, "kb": 40}

        source = live.GoogleShoppingSource(use_model=False)
        source.chrome = lambda: FakeChrome()
        source.close = lambda: None
        links = source.web_candidates("odżywka białkowa WPC")
        by_shop = {l["shop"]: l for l in links}
        self.assertEqual(len(links), 5)   # the second query returns the same pages: no duplicates
        self.assertEqual(by_shop["mocarz.pl"]["skip"], "")
        self.assertEqual((by_shop["mocarz.pl"]["card_price"], by_shop["mocarz.pl"]["source"]), ("119,00 zł", "web"))
        self.assertEqual(by_shop["pl.wikipedia.org"]["skip"], "to nie sklep")
        self.assertIn("forum", by_shop["fitblog.pl"]["skip"])
        self.assertIn("porównywarka", by_shop["ceneo.pl"]["skip"])
        self.assertIn("listą", by_shop["sklep.pl"]["skip"])
        self.assertEqual(source.card_prices["https://mocarz.pl/odzywka-bialkowa-wpc-2kg"], "119,00 zł")


FIXTURES = Path(__file__).with_name("fixtures")


class FlyerTests(unittest.TestCase):
    """The flyer scout: blix.pl search pages, the model's reading of the pictures, and offers in the ranking."""

    def test_search_page_lists_current_flyer_pages_once(self):
        import flyers
        from datetime import date
        pages = flyers.parse_search((FIXTURES / "blix_search.html").read_text(encoding="utf-8"), date(2026, 11, 20))
        self.assertEqual([(p["chain"], p["page"]) for p in pages], [("Biedronka", 8), ("Netto", 26)])
        self.assertEqual((pages[0]["valid_from"], pages[0]["valid_to"]), ("2026-11-19", "2026-11-25"))
        self.assertIn("bucket=1200", pages[0]["image"])

    def test_dates_cross_new_year(self):
        import flyers
        from datetime import date
        self.assertEqual(flyers.validity("od poniedziałku 28.12 do soboty 02.01", date(2026, 12, 29)),
                         ("2026-12-28", "2027-01-02"))
        self.assertEqual(flyers.validity("od poniedziałku 28.12 do soboty 02.01", date(2027, 1, 1)),
                         ("2026-12-28", "2027-01-02"))
        self.assertEqual(flyers.validity("bez dat", date(2026, 11, 20)), ("", ""))

    def test_head_word_is_searched_only_when_the_phrase_finds_few(self):
        import flyers
        self.assertEqual(flyers.queries("ananas w puszce"), ["ananas w puszce", "ananas"])
        self.assertEqual(flyers.queries("persil"), ["persil"])
        page = lambda chain, n: {"chain": chain, "url": f"https://blix.pl/{chain}/{n}"}
        picked = flyers.pick([[page("Biedronka", n) for n in range(5)], [page("Lidl", 1), page("Biedronka", 9)]],
                             limit=4, per_chain=3)
        self.assertEqual([p["url"] for p in picked], ["https://blix.pl/Biedronka/0", "https://blix.pl/Biedronka/1",
                                                      "https://blix.pl/Biedronka/2", "https://blix.pl/Lidl/1"])

    def test_offers_without_a_printed_price_or_with_a_net_price_are_leads(self):
        import flyers
        from datetime import date
        html_page = (FIXTURES / "blix_search.html").read_text(encoding="utf-8")
        asked = []

        def read(phrase, pages, brief):
            asked.append([p["chain"] for p in pages])
            return {1: [{"name": "Ananas kawałki Nasza Spiżarnia", "price": None, "mechanic": "second:-50%",
                         "condition": "drugi 50% taniej", "ok": True},
                        {"name": "Ananas świeży", "price": 7.99, "size": 1, "unit": "kg", "ok": False}],
                    2: [{"name": "Ananas w puszce Harvest Best", "price": "4,99", "size": 340, "unit": "g",
                         "mechanic": "none", "ok": True},
                        {"name": "Ananas plastry", "price": 4.0, "size": 565, "unit": "g", "net": True, "ok": True}]}, 900, 0.01

        def image(url, folder, name):
            path = folder / f"{name}.jpg"
            path.write_bytes(b"jpg")
            return path, 50.0

        found = flyers.offers("ananas w puszce", today=date(2026, 11, 20), read=read,
                              fetch=lambda url: (html_page, 10.0), get_image=image)
        self.assertEqual(asked, [["Biedronka", "Netto"]])
        self.assertEqual(found["tokens"], 900)
        self.assertEqual([(o["chain"], o["priced"]) for o in found["offers"]],
                         [("Biedronka", False), ("Netto", True), ("Netto", False)])
        self.assertEqual(found["offers"][1]["price"], 4.99)

    def test_flyer_offers_join_the_ranking_and_leads_are_reported(self):
        class WithFlyers(SampleSource):
            def flyer_offers(self, phrase, brief=None):
                base = {"valid_from": "2026-11-19", "valid_to": "2026-11-25", "card": False, "net": False,
                        "url": "https://blix.pl/sklep/x/gazetka/1/?pageNumber=2", "image": "", "flyer": "gazetka",
                        "regular_price": None, "packs": 1, "quote": ""}
                return {"pages": [{"chain": "Biedronka"}, {"chain": "Netto"}], "kb": 120, "tokens": 500,
                        "cost": 0.01, "offers": [
                            dict(base, chain="Netto", name="Odżywka białkowa WPC 2 kg", price=39.99, size=2,
                                 unit="kg", mechanic="price:39.99", condition="", priced=True),
                            dict(base, chain="Biedronka", name="Odżywka białkowa WPC", price=None, size=None,
                                 unit=None, mechanic="second:-50%", condition="drugi 50% taniej", priced=False)]}

        events: list[dict] = []
        store = Store(":memory:")
        try:
            run = Run("odżywka białkowa WPC 2kg", source=WithFlyers(), store=store, emit=events.append, pace=0,
                      captcha_policy="skip")
            result = run.run()
        finally:
            store.close()
        self.assertEqual(result["state"], "done")
        self.assertEqual(result["team"]["flyers"], "Gosia Gazetka")
        row = next(r for r in result["ranking"] if r.get("source") == "flyer")
        self.assertEqual((row["shop"], row["unit_price"], row["delivery"]), ("Netto", "20.00", "0.00"))
        self.assertEqual(row["delivery_note"], "w sklepie stacjonarnym, bez dostawy")
        self.assertEqual(row["flyer"]["valid_to"], "2026-11-25")
        self.assertEqual(result["best_deal"]["shop"], "Netto")   # cheaper than every online shop in the sample
        self.assertEqual([(l["chain"], l["why"]) for l in result["flyer_leads"]],
                         [("Biedronka", "gazetka nie podaje ceny")])
        self.assertEqual(result["metrics"]["by_source"]["Gazetki"]["ranked"], 1)
        self.assertTrue(any(e["from_agent"] == "flyers" and "sprawdź cenę w sklepie" in e["human_message"]
                            for e in events))

    def test_a_price_for_two_pieces_is_never_shown_as_a_single_price(self):
        class TwoOnly(SampleSource):
            def flyer_offers(self, phrase, brief=None):
                return {"pages": [], "offers": [{
                    "chain": "Lidl", "name": "Odżywka białkowa WPC 1 kg", "price": 30.0, "regular_price": None,
                    "size": 1, "unit": "kg", "packs": 1, "mechanic": "each:2@30", "condition": "przy zakupie 2 szt.",
                    "card": False, "net": False, "quote": "", "valid_from": "", "valid_to": "", "image": "",
                    "url": "https://blix.pl/sklep/lidl/gazetka/2/", "flyer": "", "priced": True}]}

        store = Store(":memory:")
        try:
            result = Run("odżywka białkowa WPC", source=TwoOnly(), store=store, emit=lambda e: None, pace=0,
                         captcha_policy="skip").run()
        finally:
            store.close()
        row = next(r for r in result["ranking"] if r.get("source") == "flyer")
        self.assertEqual((row["packs"], row["total"]), (2, "60.00"))

    def test_without_flyer_support_there_is_no_flyer_agent(self):
        store = Store(":memory:")
        try:
            result, _ = run_search("persil", store, captcha_policy="skip")
        finally:
            store.close()
        self.assertNotIn("flyers", result["team"])
        self.assertNotIn("Gazetki", result["metrics"]["by_source"])


class ChromeWindowTests(unittest.TestCase):
    """Chrome starts once per run (each start flashes its window) and hides again after a solved CAPTCHA."""

    def test_chrome_stays_open_from_the_search_to_the_shop_pages(self):
        import live
        started, closed = [], []

        class FakeChrome:
            def __init__(self, **kwargs):
                started.append(kwargs)

            def search(self, phrase):
                return {"cards": [], "kb": 10}

            def web(self, query, limit=10):
                return {"results": [], "kb": 5}

            def close(self):
                closed.append(True)

        real = live.Browser
        live.Browser = FakeChrome
        try:
            source = live.GoogleShoppingSource(use_model=False)
            source.search("odżywka białkowa WPC", "weight")
            source.web_candidates("odżywka białkowa WPC")
            self.assertEqual((len(started), closed), (1, []))
            self.assertTrue(started[0]["minimized"])
            source.close()
            self.assertEqual(closed, [True])
        finally:
            live.Browser = real

    def test_a_ban_ends_the_wait_at_once(self):
        import live
        calls = []

        class FakeChrome:
            def show(self, url):
                calls.append("show")
                return {"shown": True, "tab": 1, "captcha": True}

            def check(self, tab):
                calls.append("check")
                return {"captcha": False, "blocked": True}

            def release(self, tab):
                calls.append(f"release {tab}")

        source = live.GoogleShoppingSource(browser=FakeChrome(), use_model=False)
        live.time.sleep, real = (lambda seconds: None), live.time.sleep
        try:
            self.assertFalse(source.wait_for_shop("https://allegro.pl/oferta/1", timeout=5, poll=0))
        finally:
            live.time.sleep = real
        self.assertEqual(calls, ["show", "check", "release 1"])

    def test_a_solved_captcha_closes_its_tab_and_hides_the_window_again(self):
        import live
        calls = []

        class FakeChrome:
            def show(self, url):
                calls.append("show")
                return {"shown": True, "tab": 1, "captcha": True}

            def check(self, tab):
                calls.append("check")
                return {"captcha": False}

            def release(self, tab):
                calls.append(f"release {tab}")

        source = live.GoogleShoppingSource(browser=FakeChrome(), use_model=False)
        live.time.sleep, real = (lambda seconds: None), live.time.sleep
        try:
            self.assertTrue(source.wait_for_shop("https://sklep.pl/p/1", timeout=5, poll=0))
        finally:
            live.time.sleep = real
        self.assertEqual(calls, ["show", "check", "release 1"])

class WebPipelineTests(unittest.TestCase):
    URL = "https://mocarz.pl/odzywka-bialkowa-wpc-2kg"

    def setUp(self):
        self.store = Store(":memory:")

    def tearDown(self):
        self.store.close()

    def run_farm(self, web=True):
        url = self.URL

        class WithWeb(SampleSource):
            def web_candidates(self, phrase):
                return [{"url": url, "shop": "mocarz.pl", "title": "Odżywka białkowa WPC 2 kg", "card_price": "99,00 zł",
                         "skip": "", "source": "web"},
                        {"url": "https://pl.wikipedia.org/wiki/Bialko", "shop": "pl.wikipedia.org", "title": "Białko",
                         "card_price": "", "skip": "to nie sklep", "source": "web"}]

            def fetch(self, address):
                if address == url:
                    return {"title": "Mocarz WPC 2 kg", "variants": [{"name": "Mocarz WPC 2 kg", "price": "99.00",
                                                                      "quantity": "2", "unit": "kg"}],
                            "delivery": {"price": "0"}}
                return super().fetch(address)

        events: list[dict] = []
        run = Run("odżywka białkowa WPC", source=WithWeb(), store=self.store, emit=events.append, pace=0,
                  captcha_policy="skip", domain_limit=6, web=web)
        run.use_advisor = False
        return run.run(), events

    def test_a_shop_found_only_in_web_results_can_win(self):
        result, events = self.run_farm()
        self.assertEqual(result["state"], "done")
        self.assertEqual((result["best_deal"]["shop"], result["best_deal"]["source"]), ("mocarz.pl", "web"))
        web = result["metrics"]["by_source"]["Wyniki Google"]
        self.assertEqual((web["links"], web["kept"], web["priced"], web["ranked"]), (2, 1, 1, 1))
        self.assertEqual(result["metrics"]["by_source"]["Google Shopping"]["links"], 7)
        self.assertEqual(result["metrics"]["links_found"], 9)
        self.assertEqual(result["metrics"]["rejected_by"].get("nie sklep (artykuł, forum, serwis)"), 1)
        agents = events[-1]["agents"]
        self.assertEqual((agents["webscout"]["given"], agents["webscout"]["done"]), (1, 1))
        self.assertTrue(any(e["from_agent"] == "webscout" and e["kind"] == "filter" for e in events))

    def test_web_results_can_be_switched_off(self):
        result, events = self.run_farm(web=False)
        self.assertNotIn("mocarz.pl", {r["shop"] for r in result["ranking"]})
        self.assertNotIn("webscout", events[-1]["agents"])
        self.assertEqual(list(result["metrics"]["by_source"]), ["Google Shopping"])


class CardPriceCheckTests(unittest.TestCase):
    """Shops such as erli.pl serve a plain download a stale price and show visitors different prices."""
    URL = "https://erli.pl/produkt/odkurzacz-do-popiolu,1"

    @staticmethod
    def page(price: float) -> dict:
        return {"captcha": False, "title": "Odkurzacz do popiołu 2000W", "h1": ["Odkurzacz do popiołu 2000W"],
                "text": "Odkurzacz do popiołu", "meta": {}, "kb": 10,
                "ld": [{"@type": "Product", "name": "Odkurzacz do popiołu 2000W",
                        "offers": {"@type": "Offer", "price": price, "priceCurrency": "PLN",
                                   "availability": "InStock"}}]}

    def fetch(self, http_price: float, chrome_price: float, card: str) -> tuple[dict, list]:
        import http_page
        import live
        source = live.GoogleShoppingSource.__new__(live.GoogleShoppingSource)
        source.card_prices, source.card_titles, source.card_info = {self.URL: card}, {self.URL: "Odkurzacz do popiołu"}, {}
        source.pages_http = source.pages_browser = 0
        source.category, source.phrase = "item", "odkurzacz do popiołu"
        opened = []

        class Chrome:
            def page(_, url, **params):
                opened.append(url)
                return self.page(chrome_price)
        source.chrome = Chrome
        original = http_page.fetch
        http_page.fetch = lambda url: self.page(http_price)
        try:
            return source.fetch(self.URL), opened
        finally:
            http_page.fetch = original

    def test_card_prices_with_thousands(self):
        from live import card_number
        self.assertEqual([card_number(t) for t in ("155,60 zł", "1 299,00 zł", "1 299,00 zł", "2 199 zł", "")],
                         [155.6, 1299.0, 1299.0, 2199.0, None])

    def test_a_download_that_agrees_with_the_card_needs_no_chrome(self):
        result, opened = self.fetch(155.6, 155.6, "155,60 zł")
        self.assertEqual((result["variants"][0]["price"], result["via"], opened), ("155.60", "http", []))

    def test_a_stale_download_is_read_again_in_chrome(self):
        result, opened = self.fetch(180.96, 155.6, "155,60 zł")
        self.assertEqual((result["variants"][0]["price"], result["via"], len(opened)), ("155.60", "browser", 1))
        self.assertNotIn("price_note", result)

    def test_a_price_chrome_still_disagrees_on_takes_the_card_with_a_note(self):
        result, _ = self.fetch(180.96, 180.96, "155,60 zł")
        self.assertEqual(result["variants"][0]["price"], "155.60")
        self.assertIn("strona pokazała 180.96 zł, karta Google 155.60 zł", result["price_note"])

    def test_without_a_card_price_the_page_stands(self):
        result, opened = self.fetch(180.96, 155.6, "")
        self.assertEqual((result["variants"][0]["price"], opened), ("180.96", []))
