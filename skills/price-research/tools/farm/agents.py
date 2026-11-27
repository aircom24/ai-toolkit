"""The agent farm: a brain (orchestrator) and a named team that reports every step as an event.

  orchestrator   "Rabacik": reads the phrase, picks the category and comparison unit, hands out work
  scout          one: finds candidate links, normalizes and deduplicates them, enforces the shop limit
  webscout       one: adds shop product pages from Google's ordinary web results, which list shops Google Shopping
                 does not; they get a few shops of their own on top of the limit
  flyers         one: reads the promotional flyers (gazetki) of chains such as Biedronka, Lidl or Netto: offers with
                 a printed price and size go to the analysts like a shop page (no delivery, valid until a date);
                 promotions without a printed price ("drugi 50% taniej") are reported as leads, never priced
  extractor-N    several, in parallel: each opens one shop at a time (text only, from the URL cache
                 when fresh), switches every variant and reports CAPTCHA
  analyst-N      several, in parallel: reads promotion banners (Stage 1: rules standing in for a small
                 LLM), rejects traps (samples, accessories) and computes the unit price with math_engine
  reader         one: on the brain's order finds facts in a page's text (the price and size a page lacks in its
                 structured data), each proved by a quote that the code checks
  judge          one: compares every priced variant with the session leader, so there is one ranking

The mock node `solver` (automatic CAPTCHA solving) carries status
NOT_SUPPORTED_YET so the dashboard knows they are not built yet.

Every agent keeps the orders it was given (the last few, with the brain's task spec) and counts its tasks given and
done; metrics count every rejection by reason, CAPTCHAs, pages, model calls per agent and time per phase.

Every event carries the whole small state (agents, metrics, best deal, ranking), so a dashboard
that connects late renders correctly from the last event alone. Events are numbered under one lock,
so `seq` is gapless even though agents work in parallel threads.
"""

from __future__ import annotations

import copy
import math
import queue
import re
import threading
import time
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Callable

import math_engine as me
from sources import CaptchaRequired, SiteBlocked, SourceNotSupported
from store import Store
from urlnorm import domain_of, normalize_url, url_hash

ROLES = {"orchestrator": "Szef farmy", "scout": "Zwiadowca", "webscout": "Zwiadowca sieci", "flyers": "Gazeciarka",
         "extractor": "Ekstraktor", "analyst": "Analityk",
         "reviewer": "Recenzent", "reader": "Czytelnik", "judge": "Sędzia"}
# Names given to the team, in order; the team size is capped by the number of names.
NAMES = {"scout": ["Zenek Lornetka"], "webscout": ["Wiesia Wyszukiwarka"], "flyers": ["Gosia Gazetka"],
         "extractor": ["Ola Wiertło", "Kuba Kilof", "Iga Łopatka", "Bartek Świder", "Tosia Szpadel", "Igor Dłuto"],
         "analyst": ["Ewa Liczydło", "Marek Procent", "Nina Tabelka"], "reviewer": ["Piotr Lupa"],
         "reader": ["Zofia Szkiełko"], "judge": ["Anna Młotek"]}
BRAIN = "Rabacik"
MOCK_AGENTS = {"solver": "Auto-CAPTCHA"}
SOURCE_NAMES = {"shopping": "Google Shopping", "web": "Wyniki Google", "flyer": "Gazetki"}
STATUSES = ("ACTIVE", "CACHED", "CAPTCHA_WAIT", "NOT_SUPPORTED_YET", "REJECTED", "DONE", "IDLE")
TRAP = re.compile(r"próbk|probk|saszetk|sample|tester|miark|shaker|pust[ya]\b|akcesori", re.IGNORECASE)
LLM_PROMPT_OVERHEAD = 150
DEFAULT_EXTRACTORS = 3
DEFAULT_ANALYSTS = 2
ORDERS_KEPT = 15          # orders an agent remembers for the dashboard
READ_BATCH = 4            # pages per reader call
READ_WAIT = 1.5           # seconds the reader waits for more pages before it reads a smaller batch
# Why an offer was dropped; the dashboard counts them by these labels.
REJECT_LABELS = {"aggregator": "porównywarka", "analyst": "Analityk: inny produkt", "rules": "inny produkt (reguły)",
                 "form": "inna forma produktu", "limit": "limit sklepów", "listing": "lista produktów zamiast karty",
                 "no_price": "brak ceny na stronie", "no_size": "brak ilości w opakowaniu",
                 "sizes": "kilka rozmiarów, niejasna cena", "mismatch": "nie pasuje do frazy",
                 "unavailable": "niedostępny", "captcha": "CAPTCHA: sklep pominięty",
                 "blocked": "sklep zablokowany wcześniej", "banned": "sklep zablokował farmę", "error": "błąd strony", "trap": "próbka lub akcesorium",
                 "math": "nie da się policzyć", "reader": "Czytelnik nie potwierdził",
                 "brief": "nie spełnia wymagań", "not_shop": "nie sklep (artykuł, forum, serwis)",
                 "other": "inne"}
READ_WORKERS = 3          # reader calls running at once


def skip_code(reason: str) -> str:
    """The rejection code of a reason the source gave a Google card."""
    low = reason.lower()
    if low.startswith("porównywarka"):
        return "aggregator"
    if low.startswith("według analityka"):
        return "analyst"
    if low.startswith("inna forma"):
        return "form"
    if low.startswith(("to nie sklep", "artykuł")):
        return "not_shop"
    if low.startswith("strona z listą"):
        return "listing"
    return "rules"


def estimate_tokens(text: str) -> int:
    return LLM_PROMPT_OVERHEAD + math.ceil(len(text) / 4) if text else 0


def extract_promo(text: str) -> tuple[me.Promo, Decimal | None, str]:
    """(promotion, coupon percent, what was understood) from banner text.

    Stage 1 stands in for the small LLM extractor with rules; Stage 2 swaps in the model and keeps
    this signature, so the math never sees free text."""
    if not text:
        return me.Promo(), None, ""
    low = text.lower()
    if re.search(r"\bkod|kupon", low) and (m := re.search(r"(\d+(?:[.,]\d+)?)\s*%", low)):
        coupon = me.dec(m[1])
        code = re.search(r"\bkod\w*\s+([A-Z0-9]{3,})", text)
        return me.Promo(code=code[1] if code else ""), coupon, \
            f"kupon -{me.plain(coupon)}%" + (f" (kod {code[1]})" if code else "")
    if m := re.search(r"(\d+)\s*\+\s*(\d+)", low):
        promo = me.parse_mechanic(f"{m[1]}+{m[2]}")
        return promo, None, promo.text()
    if m := re.search(r"\b(\d+)\s*za\s*(\d+)\b", low):
        promo = me.parse_mechanic(f"{m[1]}za{m[2]}")
        return promo, None, promo.text()
    if m := re.search(r"drug\w*\s+(?:\w+\s+)?-\s*(\d+(?:[.,]\d+)?)\s*%", low):
        promo = me.parse_mechanic(f"second:-{m[1]}%")
        return promo, None, promo.text()
    return me.Promo(), None, ""


pln = me.zl
GOOD_REVIEWS = re.compile(r"\b(?:z\s+)?(?:dobr\w*|wysok\w*|świetn\w*)\s+(?:opini\w*|ocen\w*|recenzj\w*)|"
                          r"\bdobrze\s+ocenian\w*|\bz\s+opiniami\b", re.IGNORECASE)
GOOD_RATING, GOOD_REVIEW_COUNT = 4.3, 10


MODEL_NOISE = {"opona", "opony", "zimowa", "zimowe", "letnia", "letnie", "całoroczna", "całoroczne", "szt", "sztuk",
               "wyprzedaż", "komplet", "zestaw", "xl", "fr", "rf", "rft", "runflat", "nowa", "nowe", "dot", "m+s",
               "3pmsf", "the", "dla", "do", "na", "w", "z", "i"}


def model_key(title: str) -> str:
    """One product model across shops and offers: brand and model words, without sizes, prices and noise
    ('Neolin NeoWinter 225/45 R17 94 V XL' and 'Neolin NeoWinter 225/45R17 94V XL' are one model)."""
    text = re.sub(r"\d+[.,]?\d*\s*zł.*$", "", title.lower())
    words = [w for w in re.findall(r"[a-ząćęłńóśźż][\wąćęłńóśźż+-]*", text)
             if len(w) >= 2 and w not in MODEL_NOISE
             and not re.fullmatch(r"r\d{2}|\d*[a-z]?\d+[a-z]?|dot\d*|pmsf|xl\d*|m\+s", w)]
    return " ".join(words[:3])
NUMBERS = {"jedna": 1, "jeden": 1, "dwie": 2, "dwa": 2, "trzy": 3, "cztery": 4, "pięć": 5, "piec": 5, "sześć": 6,
           "szesc": 6, "osiem": 8}
QUANTITY = re.compile(r"\b(?:(\d{1,2})|(jedn[aey]|dw[ai]e?|trzy|cztery|pięć|piec|sześć|szesc|osiem))\s*"
                      r"(?:sztuk[iy]?|szt\.?|opon[yę]?|komplet[y]?)\b|\bkomplet\b|\bx\s?(\d{1,2})\b", re.IGNORECASE)


SHOP_LIMIT = re.compile(r"\b(\d{1,3})\s*sklep(?:ów|ow|y|i|ach)?\b", re.IGNORECASE)


def split_shop_limit(phrase: str) -> tuple[str, int | None]:
    """('opony zimowe 225/45/17', 20) from 'opony zimowe 225/45/17 20 sklepów'; None when the phrase names no number."""
    match = SHOP_LIMIT.search(phrase)
    if not match:
        return phrase, None
    rest = re.sub(r"\s{2,}", " ", (phrase[:match.start()] + phrase[match.end():])).strip(" ,")
    return (rest or phrase), max(1, min(int(match[1]), 40))


def split_quantity(phrase: str) -> tuple[str, int]:
    """('opony zimowe 225/45/17', 2) from 'opony zimowe 225/45/17 dwie sztuki'; a komplet is 4."""
    match = QUANTITY.search(phrase)
    if not match:
        return phrase, 1
    if match[1] or match[3]:
        quantity = int(match[1] or match[3])
    elif match[2]:
        word = match[2].lower()
        quantity = next((n for w, n in NUMBERS.items() if word.startswith(w[:3])), 1)
    else:
        quantity = 4
    rest = (phrase[:match.start()] + phrase[match.end():]).strip(" ,")
    return (re.sub(r"\s{2,}", " ", rest) or phrase), max(1, min(quantity, 20))
SIZE_TOKEN = re.compile(r"\d+(?:[.,]\d+)?\s*(?:kg|g|gr|ml|l)\b", re.IGNORECASE)


def product_key(shop: str, title: str) -> str:
    """Shop plus the product name up to its pack size: flavours and gifts of one product share it."""
    text = title.lower()
    match = SIZE_TOKEN.search(text)
    if not match:
        return ""
    words = re.findall(r"[\wąćęłńóśźż]+", text[:match.end()])
    return shop + ":" + " ".join(words[-6:])


def team(extractors: int, analysts: int, web: bool = True, flyers: bool = False) -> dict[str, dict]:
    """Agent id -> {name, role, role_name, status, task} for the brain, the team and the mock nodes."""
    agents = {"orchestrator": {"name": BRAIN, "role": "orchestrator"}}
    agents["scout"] = {"name": NAMES["scout"][0], "role": "scout"}
    if web:
        agents["webscout"] = {"name": NAMES["webscout"][0], "role": "webscout"}
    if flyers:
        agents["flyers"] = {"name": NAMES["flyers"][0], "role": "flyers"}
    for index, name in enumerate(NAMES["extractor"][:extractors], start=1):
        agents[f"extractor-{index}"] = {"name": name, "role": "extractor"}
    for index, name in enumerate(NAMES["analyst"][:analysts], start=1):
        agents[f"analyst-{index}"] = {"name": name, "role": "analyst"}
    agents["reviewer"] = {"name": NAMES["reviewer"][0], "role": "reviewer"}
    agents["reader"] = {"name": NAMES["reader"][0], "role": "reader"}
    agents["judge"] = {"name": NAMES["judge"][0], "role": "judge"}
    for agent in agents.values():
        agent.update(role_name=ROLES[agent["role"]], status="IDLE", task="", given=0, done=0, orders=[])
    for aid, name in MOCK_AGENTS.items():
        agents[aid] = {"name": name, "role": aid, "role_name": "makieta", "status": "NOT_SUPPORTED_YET",
                       "task": "Etap 2"}
    return agents


class Run:
    def __init__(self, phrase: str, *, source, store: Store, emit: Callable[[dict], None],
                 domain_limit: int = 15, memberships=(), pace: float = 0.6, captcha_policy: str = "ask",
                 captcha_timeout: float = 600, command_id: str = "", extractors: int = DEFAULT_EXTRACTORS,
                 analysts: int = DEFAULT_ANALYSTS, reviews: str = "basic", brief: dict | None = None,
                 web: bool = True, flyers: bool = True):
        # "dwie sztuki", "4 szt.", "komplet" say how many the user buys, not what a pack holds: keep them out of
        # the search and multiply the leader's price instead
        # "20 sklepów" in the phrase sets how many shops to check; it is not a search word either
        phrase, asked_shops = split_shop_limit(phrase.strip())
        self.phrase, self.want_qty = split_quantity(phrase)
        # "dobre opinie" asks the judge to crown only well-rated products; it is not a search word
        self.want_good = bool(GOOD_REVIEWS.search(self.phrase))
        if self.want_good:
            self.phrase = re.sub(r"\s{2,}", " ", GOOD_REVIEWS.sub("", self.phrase)).strip(" ,") or self.phrase
        self.reviews: dict[str, dict] = {}       # model -> {rating, reviews, source}
        # basic: ratings on Google and shop pages; full: also tests, forums and reviews on the web; none: no ratings
        self.review_depth = reviews if reviews in ("basic", "full", "none") else "basic"
        self.expert: dict[str, dict] = {}        # model -> {score, verdict, evidence, sources}
        self.value: dict | None = None           # the best price-quality offer
        self.source = source
        self.store = store
        self.emit = emit
        self.domain_limit = max(1, int(asked_shops or domain_limit))
        self.memberships = {m.strip() for m in memberships if m and m.strip()}
        self.pace = pace
        self.captcha_policy = captcha_policy
        self.captcha_timeout = captcha_timeout
        self.command_id = command_id
        self.run_id = datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
        self.seq = 0
        self.state = "running"
        self.category: str | None = None
        self.unit_label = ""
        self.profile: list[str] = []             # metrics the product is compared in, the ranking's one first
        # Google's ordinary web results add shops Google Shopping does not list, a few on top of the shop limit
        self.use_web = bool(web) and hasattr(source, "web_candidates")
        self.web_limit = max(3, self.domain_limit // 3)
        # chains' promotional flyers (Biedronka, Lidl, Netto ...): offers in shops, not online
        self.use_flyers = bool(flyers) and hasattr(source, "flyer_offers")
        self.flyer_leads: list[dict] = []        # flyer promotions without a printed price, for the user to check
        self.agents = team(max(1, min(int(extractors), len(NAMES["extractor"]))),
                           max(1, min(int(analysts), len(NAMES["analyst"]))), self.use_web, self.use_flyers)
        self.extractor_ids = [aid for aid, a in self.agents.items() if a["role"] == "extractor"]
        self.analyst_ids = [aid for aid, a in self.agents.items() if a["role"] == "analyst"]
        self.metrics = {"tokens_op": 0, "tokens_total": 0, "tokens_mode": "szacowane (makieta LLM)",
                        "kb_op": 0, "kb_total": 0, "domains_done": 0, "domains_limit": self.domain_limit,
                        "shops_total": 0, "active_shops": [], "links_found": 0, "duplicates": 0,
                        "cache_hits": 0, "pages_opened": 0, "pages_http": 0, "pages_browser": 0,
                        "variants_checked": 0, "rejected": 0, "rejected_by": {}, "links_kept": 0,
                        "offers_priced": 0, "ranked": 0, "captcha_shown": 0, "captcha_solved": 0,
                        "captcha_skipped": 0, "shops_blocked": 0, "reader_tasks": 0, "reader_ok": 0,
                        "reader_failed": 0, "llm": {}, "llm_cost_usd": 0.0, "phases": {},
                        "brief_checked": 0, "brief_passed": 0, "brief_failed": 0, "brief_unknown": 0,
                        "measure_found": 0,
                        "by_source": {name: {"links": 0, "kept": 0, "priced": 0, "ranked": 0}
                                      for key, name in SOURCE_NAMES.items()
                                      if key == "shopping" or (key == "web" and self.use_web)
                                      or (key == "flyer" and self.use_flyers)}}
        self.best: dict | None = None
        self.ranking: list[dict] = []
        self.captcha: dict | None = None
        self.cancelled = threading.Event()
        self.lock = threading.RLock()            # state, metrics, numbering and emitting
        self.judge_lock = threading.Lock()       # one judge, one ranking
        self.captcha_lock = threading.Lock()     # one CAPTCHA question to the user at a time
        self._captcha_event = threading.Event()
        self._captcha_decision = "skip"
        self.domains_done: set[str] = set()
        self._open: dict[str, int] = {}          # domain -> candidates not finished yet
        self.blocked: set[str] = set()           # shops whose CAPTCHA the user skipped, or that banned the farm
        # one page per shop at a time, DOMAIN_GAP seconds apart: parallel extractors must not burst on one shop
        self.domain_gap = float(getattr(source, "DOMAIN_GAP", 0) or 0)
        self._domain_gates: dict[str, threading.Lock] = {}
        self._domain_last: dict[str, float] = {}
        self.reader_jobs: queue.Queue | None = None   # pages the extractors hand to the reader
        # the user's confirmed requirements beyond the product: checks on every page and a measure to rank by
        self.brief = brief if brief and (brief.get("checks") or brief.get("measure")) else None
        self.measure = (self.brief or {}).get("measure")
        if self.brief:
            import brief as brief_module
            self.measure_label = brief_module.unit_label(self.brief)
            source.brief = self.brief
        self.started = time.monotonic()
        if hasattr(source, "notify"):
            source.notify = self.source_says

    # ------------------------------------------------------------------ state and events
    def name(self, aid: str) -> str:
        return self.agents[aid]["name"]

    def set_agent(self, aid: str, status: str, task: str = "") -> None:
        with self.lock:
            self.agents[aid].update(status=status, task=task)

    def bump(self, key: str, by: int = 1) -> None:
        with self.lock:
            self.metrics[key] += by

    def count_source(self, link: dict, key: str) -> None:
        name = SOURCE_NAMES.get(link.get("source") or "shopping", SOURCE_NAMES["shopping"])
        with self.lock:
            if name in self.metrics["by_source"]:
                self.metrics["by_source"][name][key] += 1

    def reject(self, code: str) -> None:
        """Count one dropped offer under its reason."""
        label = REJECT_LABELS.get(code, REJECT_LABELS["other"])
        with self.lock:
            self.metrics["rejected"] += 1
            self.metrics["rejected_by"][label] = self.metrics["rejected_by"].get(label, 0) + 1

    def give(self, aid: str, text: str, spec: dict | None = None, by: str = "orchestrator", tasks: int = 1,
             record: bool = True) -> None:
        """An order for an agent: counted as `tasks` tasks and, when recorded, kept with its spec for the dashboard."""
        with self.lock:
            agent = self.agents[aid]
            agent["given"] += tasks
            if record:
                agent["orders"].append({"ts": datetime.now().strftime("%H:%M:%S"), "from": by, "text": text,
                                        "spec": spec or {}})
                del agent["orders"][:-ORDERS_KEPT]

    def did(self, aid: str, tasks: int = 1) -> None:
        with self.lock:
            self.agents[aid]["done"] += tasks

    def spend(self, aid: str, tokens: int, cost: float, calls: int = 1) -> None:
        """One or more model calls of an agent: counted per agent and in the run's total cost."""
        with self.lock:
            used = self.metrics["llm"].setdefault(aid, {"calls": 0, "tokens": 0, "cost": 0.0})
            used["calls"] += calls
            used["tokens"] += int(tokens or 0)
            used["cost"] = round(used["cost"] + float(cost or 0), 4)
            self.metrics["llm_cost_usd"] = round(sum(u["cost"] for u in self.metrics["llm"].values()), 4)

    def phase(self, name: str, seconds: float, add: bool = False) -> None:
        with self.lock:
            phases = self.metrics["phases"]
            phases[name] = round((phases.get(name, 0) if add else 0) + seconds, 1)

    def event(self, kind: str, src: str, dst: str, status: str, message: str, *, tokens: int = 0,
              kb: float = 0, detail: dict | None = None, pause: float = 1.0) -> dict:
        assert status in STATUSES, status
        with self.lock:
            self.seq += 1
            self.metrics["tokens_op"] = tokens
            self.metrics["tokens_total"] += tokens
            self.metrics["kb_op"] = round(kb, 1)
            self.metrics["kb_total"] = round(self.metrics["kb_total"] + kb, 1)
            self.metrics["domains_done"] = len(self.domains_done)
            metrics = copy.deepcopy(self.metrics)
            event = {
                "type": "event", "seq": self.seq, "ts": datetime.now().strftime("%H:%M:%S"),
                "run_id": self.run_id, "command_id": self.command_id, "phrase": self.phrase,
                "state": self.state, "kind": kind, "from_agent": src, "to_agent": dst, "status": status,
                "human_message": message, "detail": detail or {}, "category": self.category,
                "unit_label": self.unit_label, "metrics": metrics,
                "agents": {aid: dict(info, orders=list(info.get("orders", []))) for aid, info in self.agents.items()},
                "best_deal": self.best, "value_deal": self.value, "picks": getattr(self, "picks", []),
                "review_depth": self.review_depth, "brief": self.brief_view(),
                "ranking": [dict(r) for r in self.ranking[:30]], "captcha": self.captcha,
                "flyer_leads": list(self.flyer_leads),
            }
            self.emit(event)
        if pause and self.pace:
            self.cancelled.wait(self.pace * pause)
        return event

    def brief_view(self) -> dict | None:
        """What the dashboard shows of the brief."""
        if not self.brief:
            return None
        return {"understood": self.brief.get("understood") or self.brief.get("text", ""),
                "checks": [c["name"] for c in self.brief.get("checks") or []],
                "measure": (self.measure or {}).get("name", ""), "label": getattr(self, "measure_label", "")}

    def source_says(self, status: str, message: str) -> None:
        """The live source reports a wait (Google's CAPTCHA window) or the end of one; the dashboard turns red."""
        with self.lock:
            waiting = status == "CAPTCHA_WAIT"
            if waiting:
                self.metrics["captcha_shown"] += 1
            elif self.captcha:
                self.metrics["captcha_solved"] += 1
            self.state = "waiting" if waiting else "running"
            self.captcha = {"agent": "scout", "shop": "Google", "url": "", "mode": "watch"} if waiting else None
        self.set_agent("scout", status, "czeka na Ciebie" if status == "CAPTCHA_WAIT" else "szuka linków")
        self.event("captcha", "scout", "user" if status == "CAPTCHA_WAIT" else "scout", status, message, pause=0)

    # ------------------------------------------------------------------ captcha
    def answer_captcha(self, decision: str) -> bool:
        if not self.captcha or decision not in ("resolve", "skip"):
            return False
        self._captcha_decision = decision
        self._captcha_event.set()
        return True

    def cancel(self) -> None:
        self.cancelled.set()
        self._captcha_decision = "skip"
        self._captcha_event.set()

    def wait_captcha(self, aid: str, url: str, shop: str) -> bool:
        with self.captcha_lock:
            with self.lock:
                self.captcha = {"agent": aid, "shop": shop, "url": url}
                self.state = "waiting"
                self.metrics["captcha_shown"] += 1
            self.set_agent(aid, "CAPTCHA_WAIT", f"czeka na CAPTCHA w {shop}")
            others = " Reszta zespołu pracuje dalej." if len(self.extractor_ids) > 1 else ""
            watch = self.captcha_policy == "watch" and hasattr(self.source, "wait_for_shop")
            if watch:
                with self.lock:
                    self.captcha["mode"] = "watch"
                self.event("captcha", aid, "user", "CAPTCHA_WAIT",
                           f"Sklep {shop} prosi o potwierdzenie, że nie jesteś robotem. Otworzyłem okno Chrome na Macu: "
                           f"rozwiąż test, a {self.name(aid)} sama ruszy dalej (czekam do 5 min).{others}",
                           detail={"url": url}, pause=0)
            else:
                self.event("captcha", aid, "user", "CAPTCHA_WAIT",
                           f"Sklep {shop} pokazał test „czy jesteś robotem”. Rozwiąż go w przeglądarce i kliknij "
                           f"„Rozwiązałem” albo „Pomiń sklep”.{others}", detail={"url": url}, pause=0)
            if watch:
                decision = "resolve" if self.source.wait_for_shop(url) else "skip"
            elif self.captcha_policy == "ask":
                if hasattr(self.source, "show"):
                    self.source.show(url)
                self._captcha_event.wait(self.captcha_timeout)
                decision = self._captcha_decision if self._captcha_event.is_set() else "skip"
            else:
                decision = self.captcha_policy
            self._captcha_event.clear()
            with self.lock:
                self.captcha = None
                self.state = "running"
        if decision == "resolve" and not self.cancelled.is_set():
            self.bump("captcha_solved")
            self.source.mark_solved(url)
            self.set_agent(aid, "ACTIVE", f"wraca do {shop}")
            self.event("captcha", "user", aid, "ACTIVE", f"Dziękuję! {self.name(aid)} wraca do sklepu {shop}.")
            return True
        self.set_agent(aid, "IDLE")
        self.bump("captcha_skipped")
        self.reject("captcha")
        self.event("captcha", "user", "orchestrator", "REJECTED", f"Pomijam sklep {shop}, bo strona była zablokowana.")
        return False

    # ------------------------------------------------------------------ pipeline
    def run(self) -> dict:
        try:
            self._run()
        except CaptchaRequired:
            with self.lock:
                self.state = "failed"
            self.event("run_done", "orchestrator", "user", "REJECTED",
                       "Google zablokował wyszukiwanie i nie udało się go odblokować.", pause=0)
        except Exception as error:  # the dashboard must always learn that a run ended
            with self.lock:
                self.state = "failed"
            self.set_agent("orchestrator", "REJECTED", "błąd")
            self.event("run_done", "orchestrator", "user", "REJECTED",
                       f"Coś poszło nie tak i przerwałem wyszukiwanie: {error}", pause=0)
        finally:
            if hasattr(self.source, "close"):
                try:
                    self.source.close()
                except Exception:
                    pass
        return self.result()

    def result(self) -> dict:
        return {"run_id": self.run_id, "phrase": self.phrase, "state": self.state, "category": self.category,
                "unit_label": self.unit_label, "best_deal": self.best, "ranking": self.ranking,
                "brief": self.brief, "flyer_leads": self.flyer_leads,
                "metrics": self.metrics, "team": {aid: a["name"] for aid, a in self.agents.items()
                                                  if aid not in MOCK_AGENTS}}

    def _run(self) -> None:
        self.store.start_session(self.run_id, self.phrase)
        self.set_agent("orchestrator", "ACTIVE", "czyta polecenie")
        self.event("run_started", "user", "orchestrator", "ACTIVE", f"Otrzymałem polecenie: znajdź „{self.phrase}”.")
        try:
            self.category = self.source.category_of(self.phrase)
        except SourceNotSupported as error:
            return self.finish("NOT_SUPPORTED_YET", f"To źródło jeszcze nie działa: {error}")
        if not self.category:
            names = ", ".join(spec["name"] for spec in me.CATEGORIES.values())
            return self.finish("NOT_SUPPORTED_YET",
                               f"Na danych testowych umiem szukać tylko: {names}. Spróbuj np. „odżywka białkowa WPC 2kg”.")
        spec = me.CATEGORIES[self.category]
        self.unit_label = spec["label"]
        self.profile = [me.CATEGORY_METRIC[self.category]]
        crew = ", ".join(self.name(a) for a in self.extractor_ids)
        if self.want_qty > 1:
            self.event("plan", "orchestrator", "orchestrator", "ACTIVE",
                       f"Kupujesz {self.want_qty} szt., więc szukam „{self.phrase}” i na końcu podam cenę za "
                       f"{self.want_qty} szt.", pause=0.5)
        what = (f"To {spec['name']}. Porównam wszystko w {spec['label']} z dostawą i promocjami. "
                if self.category != "item" else
                "Nie znam tej kategorii z góry: jednostkę porównania dobiorę po wynikach wyszukiwania. ")
        self.event("plan", "orchestrator", "orchestrator", "ACTIVE",
                   what +
                   f"Sprawdzę najwyżej {self.domain_limit} sklepów; strony otwierają równolegle: {crew}.")

        if self.brief:
            parts = [f"„{c['name']}”" for c in self.brief.get("checks") or []]
            told = (f"sprawdzę warunki {', '.join(parts)}" if parts else "") + \
                   (("; " if parts else "") + f"ranking ułożę w {self.measure_label}" if self.measure else "")
            self.event("plan", "orchestrator", "orchestrator", "ACTIVE",
                       f"Masz dodatkowe wymagania: {self.brief.get('understood') or self.brief.get('text')}. "
                       f"Czytelnik {told}, każdą odpowiedź z cytatem ze strony.", pause=0.5)
        searching = time.monotonic()
        candidates = self.scout()
        self.phase("Wyszukiwanie Google", time.monotonic() - searching)
        if self.measure:
            self.unit_label = self.measure_label
        shopping = time.monotonic()
        if self.cancelled.is_set():
            return self.finish("REJECTED", "Wyszukiwanie przerwane — dostałem nowe polecenie.")
        fetch_jobs: queue.Queue = queue.Queue()
        for candidate in candidates:
            self._open[candidate["domain"]] = self._open.get(candidate["domain"], 0) + 1
            fetch_jobs.put(candidate)
        analysis_jobs: queue.Queue = queue.Queue()
        self.reader_jobs = queue.Queue()
        reader = threading.Thread(target=self.reader_loop, args=(self.reader_jobs, analysis_jobs), daemon=True)
        extractors = [threading.Thread(target=self.extractor_loop, args=(aid, fetch_jobs, analysis_jobs), daemon=True)
                      for aid in self.extractor_ids]
        analysts = [threading.Thread(target=self.analyst_loop, args=(aid, analysis_jobs), daemon=True)
                    for aid in self.analyst_ids]
        self.set_agent("orchestrator", "ACTIVE", "rozdziela sklepy")
        rules = {"metryka": self.unit_label, "tylko dobrze oceniane": "tak" if self.want_good else "nie"}
        if self.want_qty > 1:
            rules["kupujesz sztuk"] = self.want_qty
        self.give("judge", "Porównuj każdą policzoną ofertę z liderem i prowadź jeden ranking.", spec=rules, tasks=0)
        reviewer = threading.Thread(target=self.review, args=(candidates,), daemon=True)
        reviewer.start()
        flyers = [threading.Thread(target=self.flyer_scout, args=(analysis_jobs,), daemon=True)] \
            if self.use_flyers else []
        for thread in extractors + analysts + [reader] + flyers:
            thread.start()
        for thread in extractors + flyers:
            thread.join()
        self.reader_jobs.put(None)
        reader.join()
        for _ in analysts:
            analysis_jobs.put(None)
        for thread in analysts:
            thread.join()
        self.phase("Sklepy i ceny", time.monotonic() - shopping)
        reviewer.join()
        if self.cancelled.is_set():
            return self.finish("REJECTED", "Wyszukiwanie przerwane — dostałem nowe polecenie.")
        self.finish("DONE", self.summary())

    def scout(self) -> list[dict]:
        zenek = self.name("scout")
        self.set_agent("orchestrator", "ACTIVE", "koordynuje")
        self.set_agent("scout", "ACTIVE", "szuka linków")
        self.give("scout", "Znajdź oferty w Google Shopping i odsiej powtórki.",
                  spec={"fraza": self.phrase, "limit sklepów": self.domain_limit})
        self.event("dispatch", "orchestrator", "scout", "ACTIVE", f"{zenek}, znajdź oferty i odsiej powtórki.")
        try:
            links = self.source.search(self.phrase, self.category)
        except CaptchaRequired as blocked:
            if not self.wait_captcha("scout", blocked.url, "Google"):
                raise
            links = self.source.search(self.phrase, self.category)
        note = getattr(self.source, "llm_note", "")
        if note:
            analyst = self.analyst_ids[0]
            tokens = getattr(self.source, "llm_tokens", 0)
            with self.lock:
                self.metrics["tokens_mode"] = "prawdziwe (Haiku)" if tokens else self.metrics["tokens_mode"]
            self.give(analyst, "Oceń karty z Google: czy to szukany produkt, ile sztuk, jaki rozmiar; ustal profil.",
                      spec={"fraza": self.phrase, "kart": len(links)})
            self.did(analyst)
            if tokens:
                self.spend(analyst, tokens, getattr(self.source, "llm_cost", 0.0))
            self.event("judge", analyst, "scout", "ACTIVE" if tokens else "REJECTED",
                       f"{self.name(analyst)}: {note}.", tokens=tokens)
        corrected = getattr(self.source, "corrected", "")
        if corrected and corrected.lower() != self.phrase.lower():
            self.event("plan", "scout", "orchestrator", "ACTIVE",
                       f"Google poprawił literówkę: szukam „{corrected}” zamiast „{self.phrase}”.")
        refined = getattr(self.source, "category", None)
        profile = [m for m in (getattr(self.source, "metrics", None) or []) if m in me.METRICS]
        if refined and refined != self.category and refined in me.CATEGORIES:
            self.category = refined
            self.unit_label = me.CATEGORIES[refined]["label"]
        if profile:
            self.profile = profile
            self.unit_label = me.METRICS[profile[0]][2]
            labels = [me.METRICS[m][2].rstrip(".") for m in profile]
            also = f", a pomocniczo w {', '.join(labels[1:])}" if len(labels) > 1 else ""
            why = getattr(self.source, "metrics_why", "")
            analyst = self.analyst_ids[0]
            self.event("plan", analyst, "orchestrator", "ACTIVE",
                       f"{self.name(analyst)}: profil produktu: porównam ceny w {labels[0]}{also}"
                       f"{f' ({why.rstrip(chr(46))})' if why else ''}.")
        with self.lock:
            self.metrics["links_found"] = len(links)
        self.event("search", "scout", "orchestrator", "ACTIVE", f"Wyszukiwarka zwróciła {len(links)} linków.",
                   kb=getattr(self.source, "search_kb", 0))
        if self.use_web and not self.cancelled.is_set():
            links = links + self.search_web()
            with self.lock:
                self.metrics["links_found"] = len(links)
        for link in links:
            self.count_source(link, "links")
        seen, domains, kept, products = set(), [], [], set()
        web_domains = 0
        for link in links:
            norm, key, domain = normalize_url(link["url"]), url_hash(link["url"]), domain_of(link["url"])
            if link.get("skip"):
                self.reject(skip_code(link["skip"]))
                who_found = "webscout" if link.get("source") == "web" else "scout"
                self.event("filter", who_found, who_found, "REJECTED", f"{link['shop']}: „{link['title'][:70]}”: "
                           f"{link['skip']}, pomijam.", detail={"url": norm}, pause=0.3)
                continue
            # flavours of one product at the same price are opened once; a different price may be the cheapest
            product = product_key(link["shop"], link["title"]) + "|" + str(link.get("card_price", ""))
            if product.split("|")[0] and product in products:
                self.bump("duplicates")
                self.event("dedupe", "scout", "scout", "REJECTED",
                           f"{link['shop']}: ten sam produkt w innym smaku lub zestawie, otworzę go tylko raz.",
                           detail={"url": norm}, pause=0.3)
                continue
            if key in seen:
                self.bump("duplicates")
                self.event("dedupe", "scout", "scout", "REJECTED",
                           f"{link['shop']}: to ten sam produkt co link wyżej (różni się tylko śledzeniem reklamy), "
                           "nie otwieram drugi raz.", detail={"url": norm}, pause=0.5)
                continue
            from_web = link.get("source") == "web"
            if domain not in domains and from_web and web_domains >= self.web_limit:
                self.reject("limit")
                self.event("limit", "webscout", "webscout", "REJECTED",
                           f"Pomijam {link['shop']}: z wyników Google biorę najwyżej {self.web_limit} nowych sklepów.",
                           detail={"url": norm}, pause=0.3)
                continue
            if domain not in domains and not from_web and len(domains) >= self.domain_limit:
                self.reject("limit")
                self.event("limit", "scout", "scout", "REJECTED",
                           f"Pomijam {link['shop']}: limit {self.domain_limit} sklepów na to wyszukiwanie.",
                           detail={"url": norm}, pause=0.5)
                continue
            seen.add(key)
            if product.split("|")[0]:
                products.add(product)
            if domain not in domains:
                domains.append(domain)
                web_domains += from_web
            self.count_source(link, "kept")
            kept.append({**link, "norm": norm, "hash": key, "domain": domain})
        with self.lock:
            self.metrics["shops_total"] = len(domains)
            self.metrics["links_kept"] = len(kept)
        self.did("scout")
        self.set_agent("scout", "DONE", f"{len(kept)} ofert z {len(domains)} sklepów")
        self.event("search", "scout", "orchestrator", "DONE",
                   f"Do sprawdzenia: {len(kept)} ofert z {len(domains)} sklepów.")
        return kept

    def search_web(self) -> list[dict]:
        """Wiesia searches Google's ordinary results for shops that Google Shopping does not list."""
        wiesia, began = self.name("webscout"), time.monotonic()
        self.give("webscout", "Znajdź w zwykłych wynikach Google sklepy, których nie ma w Google Shopping.",
                  spec={"zapytania": [q.format(phrase=self.phrase) for q in ("{phrase} sklep", "{phrase} cena")],
                        "nowych sklepów najwyżej": self.web_limit})
        self.set_agent("webscout", "ACTIVE", "przegląda wyniki Google")
        self.event("dispatch", "orchestrator", "webscout", "ACTIVE",
                   f"{wiesia}, poszukaj w zwykłych wynikach Google sklepów spoza Google Shopping "
                   f"(najwyżej {self.web_limit} nowych).", pause=0.3)
        try:
            links = self.source.web_candidates(self.phrase)
        except Exception as error:  # the web results are a bonus: Shopping alone still makes a ranking
            self.did("webscout")
            self.set_agent("webscout", "IDLE", "wyniki niedostępne")
            self.event("search", "webscout", "orchestrator", "REJECTED",
                       f"{wiesia}: nie udało się przejrzeć wyników Google ({str(error)[:80]}); zostaję przy Shopping.")
            return []
        tokens = getattr(self.source, "web_tokens", 0)
        if tokens:
            analyst = self.analyst_ids[-1]
            self.give(analyst, "Oceń wyniki Google: czy to strona produktu, którego szukasz.",
                      spec={"fraza": self.phrase, "wyników": sum(1 for l in links if not l.get("skip"))})
            self.did(analyst)
            self.spend(analyst, tokens, getattr(self.source, "web_cost", 0.0))
        note = getattr(self.source, "web_note", "")
        fresh = sum(1 for l in links if not l.get("skip"))
        self.did("webscout")
        self.phase("Wyniki Google", time.monotonic() - began)
        self.set_agent("webscout", "DONE", f"{fresh} stron sklepów z {len(links)} wyników")
        self.event("search", "webscout", "orchestrator", "ACTIVE" if not note else "REJECTED",
                   f"{wiesia}: w zwykłych wynikach Google {len(links)} stron, z tego {fresh} wyglądają na karty "
                   f"produktów w sklepach.{f' ({note}.)' if note else ''}", kb=getattr(self.source, "web_kb", 0),
                   tokens=tokens)
        return links

    def flyer_scout(self, out: queue.Queue) -> None:
        """Gosia reads the chains' promotional flyers: priced offers go to the analysts, the rest become leads."""
        gosia, began = self.name("flyers"), time.monotonic()
        self.give("flyers", "Sprawdź gazetki sieci (Biedronka, Lidl, Netto i inne): cena, gramatura, warunki, daty.",
                  spec={"fraza": self.phrase, "źródło": "blix.pl, strony gazetek"})
        self.set_agent("flyers", "ACTIVE", "przegląda gazetki")
        self.event("dispatch", "orchestrator", "flyers", "ACTIVE",
                   f"{gosia}, sprawdź aktualne gazetki sieci sklepów: może w sklepie stacjonarnym jest taniej.",
                   pause=0.3)
        try:
            found = self.source.flyer_offers(self.phrase, self.brief)
        except Exception as error:  # flyers are a bonus: the online ranking stands without them
            self.did("flyers")
            self.set_agent("flyers", "IDLE", "gazetki niedostępne")
            self.event("flyer", "flyers", "orchestrator", "REJECTED",
                       f"{gosia}: nie udało się przejrzeć gazetek ({str(error)[:80]}).")
            return
        tokens, pages, offers = found.get("tokens", 0), found.get("pages", []), found.get("offers", [])
        if tokens:
            self.spend("flyers", tokens, found.get("cost", 0.0))
        chains = sorted({p["chain"] for p in pages})
        self.event("flyer", "flyers", "flyers", "ACTIVE",
                   f"{gosia}: {len(pages)} stron gazetek wspomina ten produkt"
                   + (f" ({', '.join(chains)})" if chains else "") + f"; ofert pasujących: {len(offers)}."
                   + (f" ({found['note']}.)" if found.get("note") else ""),
                   kb=found.get("kb", 0), tokens=tokens)
        priced = 0
        for offer in offers:
            if self.cancelled.is_set():
                break
            until = f"do {offer['valid_to'][8:10]}.{offer['valid_to'][5:7]}" if offer.get("valid_to") else ""
            meta = {"chain": offer["chain"], "valid_from": offer.get("valid_from", ""),
                    "valid_to": offer.get("valid_to", ""), "condition": offer.get("condition", ""),
                    "card": offer.get("card", False), "flyer": offer.get("flyer", ""), "url": offer["url"]}
            if not offer.get("priced"):
                why = ("cena netto (hurtownia), bez VAT" if offer.get("net")
                       else "gazetka nie podaje ceny" if not (offer.get("price") or offer.get("regular_price"))
                       else "gazetka nie podaje gramatury")
                lead = {**meta, "name": offer["name"], "mechanic": offer.get("mechanic", "none"),
                        "price": offer.get("price"), "why": why, "quote": offer.get("quote", "")}
                with self.lock:
                    self.flyer_leads.append(lead)
                promo = offer.get("condition") or offer.get("quote") or ""
                self.event("flyer", "flyers", "user", "ACTIVE",
                           f"{offer['chain']}: {offer['name']}" + (f", {promo}" if promo else "")
                           + (f" ({until})" if until else "") + f": {why}, więc nie liczę zł/{self.unit_label[3:] or 'kg'}; "
                           "sprawdź cenę w sklepie.", detail={"url": offer["url"]})
                continue
            price = offer.get("regular_price") or offer["price"]
            mechanic = offer.get("mechanic") or "none"
            if offer.get("regular_price") and offer.get("price") and mechanic in ("none", ""):
                mechanic = f"price:{offer['price']}"
            elif not offer.get("regular_price") and mechanic.startswith("price:"):
                mechanic = "none"   # the printed price is the price; no regular one to discount from
            page = {"title": f"{offer['chain']}: {offer['name']}", "live": True, "via": "flyer", "page_kb": 0,
                    "image": "", "promo_text": offer.get("condition", ""),
                    "mechanic": "" if mechanic == "none" else mechanic,
                    "delivery": {"in_store": True},
                    # "przy zakupie 2 szt. po X": X is no single-piece price, so the promotion is the only price
                    "promo_only": not offer.get("regular_price") and mechanic.startswith("each:"),
                    "variants": [{"name": offer["name"], "price": f"{float(price):.2f}",
                                  "quantity": me.plain(me.dec(offer["size"])), "unit": offer["unit"],
                                  "pack_count": offer.get("packs") or 1}],
                    "flyer": meta}
            key = f"{offer['url']}#{offer['name']}"
            link = {"url": offer["url"], "norm": offer["url"], "hash": url_hash(key), "shop": offer["chain"],
                    "title": offer["name"], "card_price": "", "source": "flyer",
                    "domain": f"gazetka:{offer['chain'].lower()}"}
            with self.lock:
                self._open[link["domain"]] = self._open.get(link["domain"], 0) + 1
            self.count_source(link, "links")
            self.count_source(link, "kept")
            priced += 1
            self.event("flyer", "flyers", self.analyst_ids[0], "ACTIVE",
                       f"{offer['chain']}: {offer['name']}, {pln(me.dec(offer['price'] or price))}"
                       f" za {me.plain(me.dec(offer['size']))} {offer['unit']}"
                       + (f", {offer['condition']}" if offer.get("condition") else "")
                       + (f" ({until})" if until else "") + ". Przekazuję do policzenia.",
                       detail={"url": offer["url"]}, pause=0.3)
            out.put(("flyers", link, page))
        self.did("flyers")
        self.phase("Gazetki", time.monotonic() - began)
        self.set_agent("flyers", "DONE", f"{priced} ofert z cenami, {len(self.flyer_leads)} tropów")

    def review(self, links: list[dict]) -> None:
        """Piotr gathers what buyers think of each product model, from Google's rating (collected from reviews on many
        sites) and later from the shops' own pages; one look per model, not per offer."""
        piotr = self.name("reviewer")
        if self.review_depth == "none":
            self.set_agent("reviewer", "IDLE", "opinie wyłączone")
            return
        began = time.monotonic()
        self.give("reviewer", "Zbierz oceny modeli z kart Google" + (", potem testy i fora najtańszych modeli."
                                                                     if self.review_depth == "full" else "."),
                  spec={"głębokość": {"basic": "oceny z portali", "full": "oceny, testy i fora"}[self.review_depth],
                        "ofert": len(links)})
        self.set_agent("reviewer", "ACTIVE", "zbiera opinie z Google")
        found = 0
        for link in links:
            if self.cancelled.is_set():
                return
            if not link.get("card_rating"):
                continue
            key = model_key(link["title"])
            known = self.reviews.get(key)
            if known and known["reviews"] >= link.get("card_reviews", 0):
                continue
            with self.lock:
                self.reviews[key] = {"rating": link["card_rating"], "reviews": link.get("card_reviews", 0),
                                     "source": "Google, zbiorczo z wielu serwisów"}
            found += 1
        good = sum(1 for r in self.reviews.values() if r["rating"] >= GOOD_RATING and r["reviews"] >= GOOD_REVIEW_COUNT)
        rule = (f" Sędzia wybierze lidera tylko spośród ocenionych na co najmniej {str(GOOD_RATING).replace('.', ',')}"
                f" przy {GOOD_REVIEW_COUNT}+ opiniach." if self.want_good else "")
        self.event("reviews", "reviewer", "judge", "ACTIVE",
                   f"{piotr}: zebrałem opinie o {len(self.reviews)} modelach z Google (oceny z wielu serwisów), "
                   f"dobrze ocenionych: {good}.{rule}")
        if self.review_depth == "full" and hasattr(self.source, "web"):
            self.research(links)
        self.did("reviewer")
        self.phase("Opinie", time.monotonic() - began)
        self.set_agent("reviewer", "DONE", f"opinie o {len(self.reviews) + len(self.expert)} modelach")

    EXPERT_MODELS = 5

    def research(self, links: list[dict]) -> None:
        """Full review mode: tests, forums and reviews on the web for the cheapest few models, judged by the model."""
        import llm
        piotr = self.name("reviewer")
        def card_price(link):
            try:
                return float(str(link.get("card_price", "")).split()[0].replace(",", "."))
            except (ValueError, IndexError):
                return float("inf")
        models: list[str] = []
        for link in sorted((l for l in links if not l.get("skip")), key=card_price):
            key = model_key(link["title"])
            if key and key not in models:
                models.append(key)
            if len(models) >= self.EXPERT_MODELS:
                break
        if not models:
            return
        self.set_agent("reviewer", "ACTIVE", "szuka testów i forów")
        self.event("reviews", "reviewer", "reviewer", "ACTIVE",
                   f"{piotr}: szukam testów, forów i recenzji dla {len(models)} najtańszych modeli: {', '.join(models)}.")
        found: dict[str, list[dict]] = {}
        for key in models:
            if self.cancelled.is_set():
                return
            results = []
            for query in (f"{key} test opinie", f"{key} forum opinie"):
                try:
                    results += self.source.web(query)
                except Exception:
                    continue
            seen, unique = set(), []
            for r in results:
                if r["title"] not in seen:
                    seen.add(r["title"])
                    unique.append(r)
            found[key] = unique[:12]
            self.set_agent("reviewer", "ACTIVE", f"czyta opinie: {key}")
        try:
            verdicts, tokens, cost = llm.judge_reviews(self.phrase, found)
        except llm.ModelUnavailable as error:
            self.spend("reviewer", 0, 0)
            self.event("reviews", "reviewer", "judge", "REJECTED", f"{piotr}: nie udało się ocenić testów ({error}).")
            return
        with self.lock:
            self.expert.update(verdicts)
        self.spend("reviewer", tokens, cost)
        for key, verdict in verdicts.items():
            stars = f"{str(verdict['score']).replace('.', ',')}/5" if verdict["score"] else "brak danych"
            self.event("reviews", "reviewer", "judge", "ACTIVE" if verdict["score"] else "IDLE",
                       f"{piotr}: {key}: {stars} ({verdict['evidence']}). {verdict['verdict']}", tokens=tokens, pause=0.3)
            tokens = 0

    def rating_for(self, title: str, page: dict, link: dict | None = None) -> dict:
        """The best-supported rating of an offer: its own Google card, the model's rating from Google, or the shop's
        own, whichever has the most reviews behind it."""
        options = []
        if link and link.get("card_rating"):
            options.append({"rating": link["card_rating"], "reviews": link.get("card_reviews") or 0,
                            "source": "Google, zbiorczo z wielu serwisów"})
        if page.get("rating"):
            options.append({"rating": page["rating"], "reviews": page.get("reviews") or 0, "source": "opinie w sklepie"})
        with self.lock:
            model = self.reviews.get(model_key(title))
        if model:
            options.append(model)
        return max(options, key=lambda o: o["reviews"]) if options else {}

    def quality(self, row: dict) -> float | None:
        """How good the product is, 1-5: its rating pulled toward 4.0 when few people rated it (20 virtual votes),
        averaged with the verdict from tests and forums when the full review search ran."""
        parts = []
        if row.get("rating"):
            votes = row.get("reviews") or 0
            parts.append((row["rating"] * votes + 4.0 * 20) / (votes + 20))
        expert = row.get("expert_score")
        if expert:
            parts.append(float(expert))
        return round(sum(parts) / len(parts), 2) if parts else None

    def pick_value(self) -> None:
        """The price-quality pick: the advisor model (Sonnet) weighs price, ratings, review counts and tests among
        the cheapest and the best-rated offers and explains its choice; without it, the balanced rule decides."""
        with self.lock:
            for row in self.ranking:
                verdict = self.expert.get(model_key(row["title"])) or self.expert.get(model_key(row["variant"]))
                if verdict:
                    row.update(expert_score=verdict["score"], expert_note=verdict["verdict"],
                               expert_sources=verdict["sources"], expert_evidence=verdict["evidence"])
                row["quality"] = self.quality(row)
            offers = [r for r in self.ranking if self.in_metric(r) and self.brief_ok(r)
                      and (self.want_qty == 1 or r.get("total_for_qty"))]
            rated = [r for r in offers if r["quality"]]
        if not rated:
            self.value = None
            return
        offers.sort(key=lambda r: me.dec(r["unit_price"]))
        # the advisor sees the cheapest offers plus the best rated ones, at most 16 in all
        shortlist = offers[:12] + [r for r in sorted(rated, key=lambda r: -r["quality"])[:4] if r not in offers[:12]]
        self.picks = []
        began = time.monotonic()
        if getattr(self, "use_advisor", True):
            import llm
            try:
                advice, tokens, cost = llm.recommend(self.phrase, self.unit_label, shortlist)
                for pick in advice["picks"]:
                    choice = shortlist[pick["index"]]
                    if choice.get("quality") or not rated:
                        self.picks.append(dict(choice, label=pick["label"], short=pick["short"], why=pick["why"],
                                               picked_by="model"))
                with self.lock:
                    self.metrics["tokens_total"] += tokens
                self.spend("judge", tokens, cost)
            except Exception:
                self.picks = []
        self.phase("Rekomendacje", time.monotonic() - began)
        if not self.picks:
            self.picks = self.balanced_picks(rated)
        self.value = self.picks[0] if self.picks else None

    def add_thumbnails(self) -> None:
        """Small photos for the cheapest offer and the recommendations, embedded so any dashboard can show them."""
        if not hasattr(self.source, "thumbnail"):
            return
        rows = [r for r in [self.best] + list(getattr(self, "picks", [])) if r and r.get("image")]
        done: dict[str, str] = {}
        for row in rows:
            if row["image"] not in done:
                done[row["image"]] = self.source.thumbnail(row["image"])
            row["thumb"] = done[row["image"]]
        if self.value and self.picks:
            self.value = self.picks[0]

    def balanced_picks(self, rated: list[dict], count: int = 3) -> list[dict]:
        """Fallback when the advisor is unavailable: quality minus a penalty for paying more than the cheapest rated
        offer (the natural log of the price ratio), so a slightly better rating never justifies twice the price; the
        best three different models."""
        import math
        cheapest = min(float(r["unit_price"]) for r in rated)
        def score(r):
            return r["quality"] - math.log(float(r["unit_price"]) / cheapest)
        labels = ["Najlepszy stosunek ceny do jakości", "Druga propozycja", "Trzecia propozycja"]
        picks, models = [], set()
        for r in sorted(rated, key=score, reverse=True):
            key = model_key(r["title"]) or r["title"]
            if key in models:
                continue
            models.add(key)
            extra = round(float(r["unit_price"]) / cheapest * 100 - 100)
            why = (f"Jakość {str(r['quality']).replace('.', ',')}/5 (ocena ważona liczbą opinii) przy cenie "
                   + (f"{extra}% wyższej od najtańszej ocenionej oferty." if extra else "najniższej wśród ocenionych."))
            picks.append(dict(r, picked_by="rule", label=labels[len(picks)], short=why, why=why))
            if len(picks) == count:
                break
        return picks

    def well_rated(self, row: dict) -> bool:
        return (row.get("rating") or 0) >= GOOD_RATING and (row.get("reviews") or 0) >= GOOD_REVIEW_COUNT

    def finished(self, link: dict) -> None:
        with self.lock:
            self._open[link["domain"]] -= 1
            if self._open[link["domain"]] == 0:
                self.domains_done.add(link["domain"])
                if link["shop"] in self.metrics["active_shops"]:
                    self.metrics["active_shops"].remove(link["shop"])

    def extractor_loop(self, aid: str, jobs: queue.Queue, out: queue.Queue) -> None:
        while not self.cancelled.is_set():
            try:
                link = jobs.get_nowait()
            except queue.Empty:
                break
            with self.lock:
                if link["shop"] not in self.metrics["active_shops"]:
                    self.metrics["active_shops"].append(link["shop"])
            try:
                page = self.open_page(aid, link)
            except Exception as error:  # one broken page must not stop this agent
                self.reject("error")
                self.set_agent(aid, "IDLE", "czeka na następny sklep")
                self.event("fetch", aid, "orchestrator", "REJECTED",
                           f"{link['shop']}: nie udało się odczytać strony ({str(error)[:80]}), pomijam.")
                page = None
            self.did(aid)
            if page is None:
                self.finished(link)
            elif self.reader_jobs is not None and (page.get("reading") or (self.brief and page.get("page_text"))):
                self.reader_jobs.put((aid, link, page))
            else:
                out.put((aid, link, page))
        self.set_agent(aid, "DONE" if not self.cancelled.is_set() else "IDLE", "nie ma więcej sklepów")

    def analyst_loop(self, aid: str, jobs: queue.Queue) -> None:
        while True:
            item = jobs.get()
            if item is None:
                break
            source, link, page = item
            try:
                if not self.cancelled.is_set():
                    self.analyse(aid, source, link, page)
            except Exception as error:  # one unreadable offer must not stop this agent
                self.reject("math")
                self.set_agent(aid, "IDLE", "czeka")
                self.event("price", aid, "orchestrator", "REJECTED",
                           f"{link['shop']}: nie udało się policzyć oferty ({str(error)[:80]}), pomijam.")
            finally:
                self.did(aid)
                self.finished(link)
        self.set_agent(aid, "DONE" if not self.cancelled.is_set() else "IDLE", "wszystko policzone")

    def reader_loop(self, jobs: queue.Queue, out: queue.Queue) -> None:
        """Zofia reads pages a few per model call: the pages the extractors could not price from structured data and,
        with a brief, every priced page. She waits a moment for more pages, so one call covers several shops, and runs
        up to READ_WORKERS calls at once."""
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=READ_WORKERS) as pool:
            while True:
                item = jobs.get()
                if item is None:
                    break
                batch, last = [item], False
                while len(batch) < READ_BATCH:
                    try:
                        more = jobs.get(timeout=READ_WAIT)
                    except queue.Empty:
                        break
                    if more is None:
                        last = True
                        break
                    batch.append(more)
                pool.submit(self.read_safely, batch, out)
                if last:
                    break
        used = self.agents["reader"]["given"]
        self.set_agent("reader", "DONE" if used else "IDLE", f"przeczytała {used} stron" if used else "nie było czego czytać")

    def read_safely(self, batch: list[tuple[str, dict, dict]], out: queue.Queue) -> None:
        if self.cancelled.is_set():
            for _, link, _ in batch:
                self.finished(link)
            return
        try:
            self.read_batch(batch, out)
        except Exception as error:  # a broken reading must not leave shops open
            for _, link, _ in batch:
                self.reject("reader")
                self.event("read", "reader", "orchestrator", "REJECTED",
                           f"{link['shop']}: nie udało się odczytać tekstu ({str(error)[:80]}), pomijam.")
                self.finished(link)

    def reading_of(self, link: dict, page: dict) -> dict:
        """What the reader gets for one page: the facts it lacks and, with a brief, an excerpt around the brief's words."""
        import reader
        reading = dict(page.get("reading") or {"need": [], "card_title": link.get("title", ""), "price": None,
                                               "size": None})
        reading.setdefault("card_price", None)
        if self.brief and page.get("page_text"):
            words = [w for w in re.findall(r"[\wąćęłńóśźż]{4,}", reading.get("card_title") or "")][:6]
            keys = list(self.brief.get("keywords") or [])
            for item in (self.brief.get("checks") or []) + ([self.measure] if self.measure else []):
                keys += [w for w in re.findall(r"[\wąćęłńóśźż]{5,}", item["name"])]
            reading["excerpt"] = reader.excerpt(page["page_text"], words, reader.VERIFY_LIMIT, keys)
            reading["verify"] = True
        return reading

    def read_batch(self, batch: list[tuple[str, dict, dict]], out: queue.Queue) -> None:
        import llm
        import reader
        from live import size_of
        zofia = self.name("reader")
        batch = [(src, link, dict(page, reading=self.reading_of(link, page))) for src, link, page in batch]
        need = [n for n in ("price", "size") if any(n in p["reading"]["need"] for _, _, p in batch)]
        verify = any(p["reading"].get("verify") for _, _, p in batch)
        task = reader.order(self.phrase, need, self.brief if verify else None)
        names = {"price": "ceny", "size": "ilości"}
        pages = [{"sklep": link["shop"], "adres": link["norm"], "karta Google": page["reading"].get("card_title", ""),
                  "cena na karcie": page["reading"].get("card_price"),
                  "szukam": ", ".join([names[n] for n in page["reading"]["need"]] +
                                      (["wymagań"] if page["reading"].get("verify") else []))}
                 for _, link, page in batch]
        shops = ", ".join(link["shop"] for _, link, _ in batch)
        self.give("reader", f"{'Sprawdź wymagania' if verify else 'Znajdź w tekście'}: {shops}.",
                  spec={**task, "strony": pages}, tasks=len(batch))
        self.set_agent("reader", "ACTIVE", f"czyta {len(batch)} stron")
        what = []
        if need:
            what.append("znajdź " + " i ".join(names[n] for n in need) + " tam, gdzie sklep ich nie podaje")
        if verify:
            what.append("sprawdź wymagania klienta")
        self.event("dispatch", "orchestrator", "reader", "ACTIVE",
                   f"{zofia}, {' oraz '.join(what)}; każdą odpowiedź zacytuj ze strony ({shops}).", pause=0.3)
        began = time.monotonic()
        answers, note, tokens = {}, "", 0
        try:
            answers, tokens, cost = llm.read_pages(task, [{"card_title": p["reading"].get("card_title", ""),
                                                           "card_price": p["reading"].get("card_price"),
                                                           "excerpt": p["reading"].get("excerpt", "")}
                                                          for _, _, p in batch])
            self.spend("reader", tokens, cost)
        except llm.ModelUnavailable as error:
            note = str(error)[:80]
        self.phase("Czytelnik (łącznie)", time.monotonic() - began, add=True)
        for index, (_, link, page) in enumerate(batch, 1):
            shop, answer, reading = link["shop"], answers.get(index), page["reading"]
            self.bump("reader_tasks")
            self.did("reader")
            said = []
            if reading["need"]:
                variants, evidence, why = reader.resolve(page, answer, size_of) if not note else ([], {}, note)
                if not variants:
                    self.bump("reader_failed")
                    self.reject("reader" if not note else page.get("problem_code") or "other")
                    kept = {k: v for k, v in page.items() if k != "reading"}
                    self.store.remember(link["hash"], link["norm"], page.get("page_kb", 0), kept)
                    self.event("read", "reader", "orchestrator", "REJECTED",
                               f"{zofia}: {shop}: {page['problem']}, a w tekście też tego nie potwierdzę ({why}). "
                               "Pomijam.", tokens=tokens, pause=0.4)
                    tokens = 0
                    self.finished(link)
                    continue
                page = {k: v for k, v in page.items() if k not in ("problem", "problem_code")}
                page.update(variants=variants, from_text=evidence)
                self.store.remember(link["hash"], link["norm"], page.get("page_kb", 0),
                                    {k: v for k, v in page.items() if k != "reading"})
                self.bump("reader_ok")
                v = variants[0]
                said.append(f"znalazłam w tekście {pln(v['price'])} za "
                            f"{me.pack_text(v['quantity'], v['unit'], v.get('pack_count', 1))} ("
                            + "; ".join(f"{k}: „{q[:60]}”" for k, q in evidence.items()) + ")")
            if reading.get("verify"):
                verdict = reader.verdict(page, answer, self.brief) if not note else \
                    {"checks": {c["name"]: "?" for c in self.brief.get("checks") or []}, "failed": [],
                     "unknown": [c["name"] for c in self.brief.get("checks") or []], "measure": None,
                     "evidence": {}, "why": note}
                self.bump("brief_checked")
                if verdict["failed"]:
                    self.bump("brief_failed")
                    self.reject("brief")
                    name = verdict["failed"][0]
                    self.event("read", "reader", "orchestrator", "REJECTED",
                               f"{zofia}: {shop}: nie spełnia warunku „{name}” („{verdict['evidence'][name][:90]}”). "
                               "Odrzucam.", tokens=tokens, pause=0.4)
                    tokens = 0
                    self.finished(link)
                    continue
                self.bump("brief_unknown" if verdict["unknown"] else "brief_passed")
                if verdict["measure"] is not None:
                    self.bump("measure_found")
                page["brief"] = verdict
                if verdict["unknown"]:
                    said.append("nie potwierdzę: " + ", ".join(f"„{n}”" for n in verdict["unknown"]) +
                                " (strona o tym nie mówi), więc ta oferta nie może wygrać")
                else:
                    said.append("spełnia " + ", ".join(f"„{n}”" for n in verdict["checks"]) if verdict["checks"]
                                else "")
                if self.measure:
                    said.append(f"{self.measure['name']}: {str(verdict['measure']).replace('.', ',')} g"
                                if verdict["measure"] is not None else f"strona nie podaje: {self.measure['name']}")
            self.event("read", "reader", "orchestrator", "ACTIVE",
                       f"{zofia}: {shop}: " + "; ".join(x for x in said if x) + ".", tokens=tokens, pause=0.4)
            tokens = 0
            out.put(("reader", link, {k: v for k, v in page.items() if k not in ("reading", "page_text")}))
        self.set_agent("reader", "IDLE", "czeka na strony")

    def polite_fetch(self, link: dict) -> dict:
        """Fetch one page with at most one page of its shop open at a time, `domain_gap` seconds after the last one.
        Shops behind bot walls (DataDome on Allegro and others) ban an IP that opens many pages at once."""
        if link["domain"] in self.blocked:
            raise SiteBlocked(link["url"])  # banned while this extractor waited for the shop's turn
        with self.lock:
            gate = self._domain_gates.setdefault(link["domain"], threading.Lock())
        with gate:
            if link["domain"] in self.blocked:
                raise SiteBlocked(link["url"])
            wait = self._domain_last.get(link["domain"], 0.0) + self.domain_gap - time.monotonic()
            if wait > 0:
                self.cancelled.wait(wait)
            try:
                return self.source.fetch(link["url"])
            finally:
                self._domain_last[link["domain"]] = time.monotonic()

    def open_page(self, aid: str, link: dict) -> dict | None:
        shop, who = link["shop"], self.name(aid)
        self.give(aid, f"Sprawdź {shop}: cena, nazwa i rozmiar ze strony sklepu.",
                  spec={"sklep": shop, "adres": link["norm"], "karta Google": link.get("title", ""),
                        "cena na karcie": link.get("card_price", "")})
        if link["domain"] in self.blocked:
            self.reject("blocked")
            self.event("fetch", aid, "orchestrator", "REJECTED", f"{shop} jest zablokowany, pomijam bez pytania.",
                       pause=0.2)
            return None
        self.set_agent(aid, "ACTIVE", f"otwiera {shop}")
        self.event("dispatch", "orchestrator", aid, "ACTIVE", f"{who}, sprawdź {shop}.", pause=0.5)
        cached = self.store.cached(link["hash"])
        if cached is not None and cached.get("problem") and not cached.get("reading"):
            self.bump("cache_hits")
            self.reject(cached.get("problem_code") or "other")
            self.set_agent(aid, "IDLE", "czeka na następny sklep")
            self.event("cache", aid, "orchestrator", "REJECTED",
                       f"{shop}: znam tę stronę z ostatnich godzin: {cached['problem']}, pomijam.",
                       detail={"url": link["norm"]})
            return None
        if cached is not None and self.brief and not cached.get("page_text") and cached.get("live"):
            cached = None   # cached before pages kept their text: read it again, so the brief can be checked
        if cached is not None:
            self.bump("cache_hits")
            self.set_agent(aid, "CACHED", f"{shop} z pamięci")
            self.event("cache", aid, aid, "CACHED",
                       f"{shop}: znam tę stronę z ostatnich godzin, biorę dane z pamięci bez internetu.",
                       detail={"url": link["norm"]})
            return cached
        try:
            try:
                page = self.polite_fetch(link)
            except CaptchaRequired:
                if link["domain"] in self.blocked or not self.wait_captcha(aid, link["norm"], shop):
                    with self.lock:
                        self.blocked.add(link["domain"])
                    self.set_agent(aid, "IDLE", "czeka na następny sklep")
                    return None
                page = self.polite_fetch(link)
        except SiteBlocked:
            with self.lock:
                first = link["domain"] not in self.blocked
                self.blocked.add(link["domain"])
            self.reject("banned" if first else "blocked")
            self.set_agent(aid, "IDLE", "czeka na następny sklep")
            self.event("fetch", aid, "orchestrator", "REJECTED",
                       f"{shop} zablokował farmę („Zostałeś zablokowany”): tu nie ma testu do rozwiązania, "
                       "pomijam ten sklep do końca wyszukiwania." if first else f"{shop} jest zablokowany, pomijam.",
                       detail={"url": link["norm"]})
            return None
        self.bump("pages_opened")
        if page.get("via") in ("http", "browser"):
            self.bump("pages_http" if page["via"] == "http" else "pages_browser")
        kb = page.get("page_kb", 0)
        if page.get("problem") and page.get("reading"):
            self.set_agent(aid, "IDLE", "czeka na następny sklep")
            self.event("fetch", aid, "reader", "ACTIVE",
                       f"{shop}: {page['problem']}; przekazuję stronę Czytelnikowi, niech poszuka w tekście.",
                       kb=kb, detail={"url": link["norm"]})
            return page
        if page.get("problem"):
            self.reject(page.get("problem_code") or "other")
            self.set_agent(aid, "IDLE", "czeka na następny sklep")
            self.event("fetch", aid, "orchestrator", "REJECTED", f"{shop}: {page['problem']}, pomijam.", kb=kb,
                       detail={"url": link["norm"]})
            self.store.remember(link["hash"], link["norm"], kb, page)
            return None
        how = ("czytam sam kod strony, bez przeglądarki" if page.get("via") == "http"
               else "otwieram w przeglądarce bez obrazków i reklam")
        self.event("fetch", aid, aid, "ACTIVE", f"{shop}: {how}.", kb=kb, detail={"url": link["norm"]})
        total_kb = kb
        for index, variant in enumerate(page.get("variants", [])):
            if self.cancelled.is_set():
                return None
            extra = page.get("variant_kb", 0) if index else 0
            total_kb += extra
            self.set_agent(aid, "ACTIVE", f"{shop}: {variant['name']}")
            hint = f" (Google pokazywał {link['card_price']})" if link.get("card_price") else ""
            what = "czytam cenę" if page.get("live") else "przełączam wariant"
            self.event("variant", aid, aid, "ACTIVE",
                       f"{shop}: {what} „{variant['name']}”: {pln(variant['price'])}{hint}.", kb=extra,
                       pause=0.6)
        self.store.remember(link["hash"], link["norm"], total_kb, page)
        self.set_agent(aid, "IDLE", "czeka na następny sklep")
        return page

    def analyse(self, aid: str, source: str, link: dict, page: dict) -> None:
        shop, title = link["shop"], page.get("title", link["title"])
        variants = page.get("variants", [])
        self.set_agent(aid, "ACTIVE", f"liczy {shop}")
        self.give(aid, f"Policz {shop}: cena za jednostkę z promocjami i dostawą.", by=source,
                  spec={"sklep": shop, "produkt": title,
                        "warianty": [f"{v['name'][:50]}: {v['price']} zł, {v['quantity']} {v['unit']}"
                                     + (f" x{v.get('pack_count')}" if int(me.dec(v.get('pack_count', 1))) > 1 else "")
                                     for v in variants[:6]],
                        **({"z tekstu strony": page["from_text"]} if page.get("from_text") else {}),
                        **({"wymagania": page["brief"]["checks"]} if page.get("brief") else {})})
        self.event("handoff", source, aid, "ACTIVE",
                   f"{shop}: {self.name(source)} przekazuje {self.name(aid)} warianty ({len(variants)}) "
                   "i opis promocji.", pause=0.5)
        if self.is_trap(title, link):
            self.reject("trap")
            for variant in variants:
                self.store.add_variant(self.run_id, link["hash"], shop, title, variant["name"], variant["price"],
                                       None, "rejected", "trap")
            self.set_agent(aid, "IDLE", "czeka")
            self.event("trap", aid, "orchestrator", "REJECTED",
                       f"{shop}: „{title}” to próbka albo akcesorium, nie pełny produkt. Odrzucam.")
            return
        banner = page.get("promo_text", "")
        promo, coupon, understood = extract_promo(banner)
        if page.get("mechanic"):   # a flyer states its mechanic outright, read by the model from the picture
            try:
                promo, coupon, understood = me.parse_mechanic(page["mechanic"]), None, ""
                understood = promo.text()
            except me.MathError:
                pass
        if banner:
            self.event("promo", aid, aid, "ACTIVE",
                       f"{shop}: czytam baner „{banner}” → " + (f"rozumiem: {understood}." if understood
                                                                 else "nie ma tu promocji, która obniża cenę."),
                       tokens=estimate_tokens(banner + title))
        delivery = me.Delivery.from_dict(page.get("delivery"))
        scope = page.get("promo_scope", "")
        priced = False
        for variant in variants:
            if self.cancelled.is_set():
                return
            applies = promo if (not scope or scope in variant["name"]) else me.Promo()
            self.bump("variants_checked")
            try:
                # a flyer price that holds only with the promotion ("przy zakupie 2 szt.") has no single price
                pricing = me.quote if page.get("promo_only") and applies.kind != "none" else me.best_quote
                q = pricing(self.category, variant["price"], variant["quantity"], variant["unit"],
                            pack_count=variant.get("pack_count", 1), promo=applies, coupon_pct=coupon,
                            delivery=delivery, memberships=self.memberships,
                            unknown_delivery_ok=bool(page.get("live")), metrics=self.profile or None)
            except me.MathError as error:
                self.reject("math")
                self.store.add_variant(self.run_id, link["hash"], shop, title, variant["name"], variant["price"],
                                       None, "rejected", str(error))
                self.event("price", aid, "orchestrator", "REJECTED",
                           f"{shop} {variant['name']}: nie da się policzyć ceny ({error}).", pause=0.5)
                continue
            quote = q.as_dict()
            self.store.add_variant(self.run_id, link["hash"], shop, title, variant["name"], variant["price"],
                                   quote, "priced")
            if not priced:
                priced = True
                self.bump("offers_priced")
                self.count_source(link, "priced")
            self.judge(aid, link, page, variant, q, quote)
        self.set_agent(aid, "IDLE", "czeka")

    def judge(self, aid: str, link: dict, page: dict, variant: dict, q: me.Quote, quote: dict) -> None:
        shop = link["shop"]
        how = []
        if q.packs > 1:
            how.append(f"kupując {q.packs} szt. ({q.promo_text})")
        if q.coupon:
            how.append(f"kupon -{pln(q.coupon)}")
        how.append(q.delivery_note)
        per = q.unit_label[2:]
        self.set_agent(aid, "ACTIVE", f"{shop}: {variant['name']}")
        self.event("price", aid, "judge", "ACTIVE",
                   f"{shop} {variant['name']}: razem {pln(q.total)} ({', '.join(how)}) = {pln(q.unit_price)}{per}.",
                   pause=0.6)
        pack = me.pack_text(variant["quantity"], variant["unit"], variant.get("pack_count", 1))
        amount = pack if q.packs == 1 else f"{q.packs} × {pack}"
        if q.packs > 1 or int(me.dec(variant.get("pack_count", 1))) > 1:
            amount += " = " + me.amount_text(me.METRICS[q.metric][0], q.quantity)
        row = {"shop": shop, "title": page.get("title", link["title"]), "variant": variant["name"],
               **{k: v for k, v in self.rating_for(page.get("title", link["title"]), page, link).items()},
               "want_qty": self.want_qty,
               "total_for_qty": self.price_for_quantity(q),
               "amount": amount, "url": link["norm"], "base_price": str(me.money(me.dec(variant["price"]))),
               "image": page.get("image", ""), **quote}
        row["source"] = link.get("source") or "shopping"
        self.count_source(link, "ranked")
        if page.get("from_text"):
            row["from_text"] = page["from_text"]   # read from the page's text by the reader, with its quotes
        if page.get("price_note"):
            row["price_note"] = page["price_note"]  # the page and Google's card disagreed; the card's price is used
        if page.get("flyer"):
            row["flyer"] = page["flyer"]           # chain, dates, condition: an offer in a shop, not online
        if self.brief:
            self.apply_brief(row, page.get("brief"), q)
        price, per = me.dec(row["unit_price"]), row["unit_label"][2:]
        self.give("judge", "", tasks=1, record=False)
        with self.judge_lock:
            with self.lock:
                self.ranking.append(row)
                self.metrics["ranked"] = len(self.ranking)
                self.ranking.sort(key=self.rank_key)
                # a set bigger than what the user buys cannot lead; neither can a poorly rated one when asked,
                # nor one that cannot be measured in the ranking's metric
                eligible = self.can_lead(row)
                leader = me.dec(self.best["unit_price"]) if self.best else None
                if eligible and (leader is None or price < leader):
                    self.best = row
            self.set_agent("judge", "ACTIVE", f"porównuje {shop}")
            if self.measure and not self.in_metric(row):
                self.event("compare", "judge", "orchestrator", "REJECTED",
                           f"{shop} {variant['name'][:50]}: strona nie podaje „{self.measure['name']}”, więc liczę tylko "
                           f"{pln(price)}{per} i stawiam na końcu rankingu.", pause=0.4)
            elif not self.in_metric(row):
                self.event("compare", "judge", "orchestrator", "ACTIVE",
                           f"{shop} {variant['name'][:50]}: ma tylko {q.unit_label}, nie {self.unit_label}: liczę "
                           f"{pln(q.unit_price)}{per}, ale porównam z innymi dopiero, gdy ustalę metrykę.", pause=0.4)
            elif not self.brief_ok(row):
                self.event("compare", "judge", "orchestrator", "REJECTED",
                           f"{shop} {variant['name'][:50]}: {pln(price)}{per}, ale Czytelnik nie potwierdził wymagań, "
                           "więc nie może być liderem.", pause=0.4)
            elif not eligible and self.want_qty > 1 and not row.get("total_for_qty"):
                self.event("compare", "judge", "orchestrator", "REJECTED",
                           f"{shop} {variant['name'][:50]}: to zestaw większy niż {self.want_qty} szt., więc nie może być "
                           "liderem.", pause=0.4)
            elif not eligible:
                stars = f"{row.get('rating')}★ / {row.get('reviews') or 0} opinii" if row.get("rating") else "brak opinii"
                self.event("compare", "judge", "orchestrator", "REJECTED",
                           f"{shop} {variant['name'][:50]}: {pln(price)}{per}, ale {stars}, więc nie może być "
                           "liderem.", pause=0.4)
            elif leader is None or price < leader:
                was = f" (poprzednio {pln(leader)}{per})" if leader is not None else ""
                self.event("leader", "judge", "orchestrator", "DONE",
                           f"Nowy lider: {shop}, {variant['name']}, {pln(price)}{per}{was}.")
            else:
                self.event("compare", "judge", "orchestrator", "ACTIVE",
                           f"{shop} {variant['name']} jest droższe od lidera o {pln(price - leader)}{per}.",
                           pause=0.4)
            self.did("judge")
            self.set_agent("judge", "IDLE", "czeka")

    def is_trap(self, title: str, link: dict) -> bool:
        """A sample or an accessory, unless the analyst judged the card to be the product, or the trap word is what the
        user asked for ('saszetki' is a sample for protein powder but the product itself for cat food)."""
        import difflib
        found = TRAP.search(title)
        if not found:
            return False
        if ((getattr(self.source, "card_info", None) or {}).get(link.get("url", "")) or {}).get("ok"):
            return False
        stem = found[0].lower()
        words = re.findall(r"[\wąćęłńóśźż]{4,}", self.phrase.lower())
        return not any(difflib.SequenceMatcher(None, stem, w[:len(stem)]).ratio() >= 0.8 for w in words)

    def primary(self) -> str:
        return (self.profile or [me.CATEGORY_METRIC.get(self.category or "item", "szt")])[0]

    def in_metric(self, row: dict) -> bool:
        """The offer is priced in the ranking's metric: per kg of the brief's measure when there is one."""
        if self.measure:
            return row.get("unit_label") == self.unit_label
        return row.get("metric", self.primary()) == self.primary()

    def brief_ok(self, row: dict) -> bool:
        """Without a brief every offer qualifies; with one, only offers whose every check the reader confirmed."""
        return not self.brief or bool((row.get("brief") or {}).get("verified"))

    def rank_key(self, row: dict) -> tuple:
        """Offers in the ranking's metric first, cheapest first; the others after them, in their own metric."""
        return (not self.in_metric(row), me.dec(row["unit_price"]))

    def can_lead(self, row: dict) -> bool:
        return self.in_metric(row) and self.brief_ok(row) and \
            (not self.want_good or self.well_rated(row)) and (self.want_qty == 1 or bool(row.get("total_for_qty")))

    def apply_brief(self, row: dict, verdict: dict | None, q: me.Quote) -> None:
        """The reader's verdict on the ranking row; with a measure, the price per kg (or litre) of what it measures:
        a 2 kg tub at 129 zł with 78 g of protein per 100 g costs 129 / (2 x 0.78) = 82.69 zł per kg of protein."""
        verdict = verdict or {"checks": {c["name"]: "?" for c in self.brief.get("checks") or []}, "measure": None,
                              "evidence": {}, "unknown": ["strona bez tekstu"]}
        row["brief"] = {"checks": verdict["checks"], "measure": verdict["measure"], "evidence": verdict["evidence"],
                        "verified": not verdict.get("unknown")}
        amount = verdict.get("measure")
        base = {"100g": "kg", "100ml": "l"}[self.measure["per"]] if self.measure else ""
        if not self.measure or amount is None or me.METRICS.get(q.metric, ("",))[0] != base:
            return
        per_base = me.dec(q.unit_price) / me.METRICS[q.metric][1]     # zł per kg (or litre) of the product
        active = me.money(per_base / (me.dec(amount) / 100))
        row.update(plain_unit_price=row["unit_price"], plain_unit_label=row["unit_label"], unit_price=str(active),
                   unit_label=self.measure_label, measure=amount)

    def settle_metric(self) -> None:
        """At the end, keep the analyst's metric unless fewer than half as many offers can be measured in it as in
        another one of the profile; then rank in that one. Every offer is restated in the ranking's metric when it can be."""
        if len(self.profile) < 2 or not self.ranking or self.measure:
            return
        reach = {m: sum(m in (r.get("unit_prices") or {}) for r in self.ranking) for m in self.profile}
        widest = max(self.profile, key=lambda m: (reach[m], -self.profile.index(m)))
        best = widest if reach[self.primary()] * 2 < reach[widest] else self.primary()
        if best != self.primary():
            self.event("plan", "judge", "orchestrator", "ACTIVE",
                       f"Tylko {reach[self.primary()]} z {len(self.ranking)} ofert podaje "
                       f"{me.METRICS[self.primary()][2]}, a {reach[best]} podaje {me.METRICS[best][2]}: "
                       f"ostateczny ranking liczę w {me.METRICS[best][2]}.", pause=0)
            self.profile = [best] + [m for m in self.profile if m != best]
            self.unit_label = me.METRICS[best][2]
        for row in self.ranking:
            other = (row.get("unit_prices") or {}).get(best)
            if other:
                row.update(metric=best, unit_price=other["price"], unit_label=other["label"])
        self.ranking.sort(key=self.rank_key)
        self.best = next((r for r in self.ranking if self.can_lead(r)), None)

    def price_for_quantity(self, q: me.Quote) -> str:
        """What the user pays for the number of pieces they buy; '' when the offer is a bigger set than that."""
        pieces = int(q.amounts.get("szt", 1)) if q.amounts.get("szt", 0) >= 1 else 1
        if pieces > self.want_qty or self.want_qty % pieces:
            return ""
        return str(me.money(q.total * (self.want_qty // pieces)))

    def summary(self) -> str:
        if not self.best:
            return "Skończyłem, ale nie znalazłem żadnej oferty, którą da się kupić."
        b = self.best
        return (f"Gotowe. Najtaniej: {b['shop']}, {b['title']}, {b['variant']}: {pln(b['unit_price'])}"
                f"{b['unit_label'][2:]} (razem {pln(b['total'])}"
                f"{', dostawa jeszcze niewliczona' if 'nie wliczona' in b.get('delivery_note', '') else ' z dostawą'}).")

    def finish(self, status: str, message: str) -> None:
        with self.lock:
            self.state = {"DONE": "done", "NOT_SUPPORTED_YET": "unsupported"}.get(
                status, "cancelled" if self.cancelled.is_set() else "failed")
            self.metrics["active_shops"] = []
        if status == "DONE":
            with self.lock:
                self.settle_metric()
            message = self.summary()
        if status == "DONE" and self.review_depth != "none":
            self.pick_value()
            if self.value:
                v = self.value
                self.event("value", "judge", "orchestrator", "DONE",
                           f"Cena/jakość: {v['shop']}, {v['variant'][:60]}, {pln(v['unit_price'])}{v['unit_label'][2:]}"
                           f" ({v['why']}).", pause=0)
        if status == "DONE":
            self.add_thumbnails()
        for aid in self.agents:
            if aid not in MOCK_AGENTS:
                self.set_agent(aid, "DONE" if status == "DONE" else "IDLE", "zakończył" if status == "DONE" else "")
        self.phase("Razem", time.monotonic() - self.started)
        with self.lock:
            self.metrics["shops_blocked"] = len(self.blocked)
        self.store.finish_session(self.run_id, self.metrics["tokens_total"], self.metrics["kb_total"],
                                  len(self.domains_done), len(self.ranking), self.best)
        self.event("run_done", "orchestrator", "user", status, message, pause=0)
