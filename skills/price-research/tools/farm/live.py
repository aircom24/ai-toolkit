"""Live source: Google Shopping and real shop pages, read by the farm's own Chrome (browser.py).

Stage 2, step 1: the scout gets real shop links; the extractor reads one price per product page from its
structured data (JSON-LD `Product`/`Offer`, then `product:price` meta tags) and the pack size from the product
name. Variants and shop delivery terms come in step 2; until then delivery is reported as not included.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import threading
import time

import http_page
import llm
from browser import Browser
from sources import SAMPLE_FILE, CaptchaRequired, SiteBlocked

AGGREGATORS = re.compile(r"(^|\.)(ceneo\.pl|skapiec\.pl|nokaut\.pl|idealo\.\w+|pricespy\.\w+|google\.\w+)$")
# Cards that match the category's words but are another product; keyed by category.
NOT_THIS = {
    "protein": re.compile(r"gainer|mass\s*gain|\bmass\b|true gain|egg|z jaj|vegan|wega[nń]|ro[sś]linn|beef|wołow|"
                          r"bia[łl]ko z grochu|pea protein|baton|bar\b|shaker|kreatyn", re.IGNORECASE),
    "deodorant": re.compile(r"żel pod prysznic|szampon|zestaw prezentowy|woda toaletowa|after ?shave", re.IGNORECASE),
    "detergent": re.compile(r"płyn do płukania|odplamiacz|zmiękczacz|tabletki do zmywarki|miarka", re.IGNORECASE),
}
# Web results that are not shops: encyclopedias, video, social media, forums, classifieds, offices.
NOT_SHOPS = re.compile(r"(^|\.)(wikipedia\.org|youtube\.com|facebook\.com|instagram\.com|tiktok\.com|reddit\.com|"
                       r"wykop\.pl|pinterest\.\w+|x\.com|twitter\.com|olx\.pl|gov\.pl|quora\.com)$")
ARTICLE_URL = re.compile(r"/(blog|forum|artykul\w*|poradnik\w*|porady|news|aktualnosci|wiki|ranking\w*|"
                         r"testy)(/|$|-)", re.IGNORECASE)
SNIPPET_PRICE = re.compile(r"(\d{1,3}(?:[ \u00a0]\d{3})*[.,]\d{2})\s*zł", re.IGNORECASE)
WEB_QUERIES = ("{phrase} sklep", "{phrase} cena")
LISTING_URL = re.compile(r"/(c|k|kategori[ae]|category|categories|marka:|brand|search|szukaj|promocj\w*|akcja:)[/:]",
                         re.IGNORECASE)
LISTING_TYPES = {"ItemList", "CollectionPage", "OfferCatalog", "SearchResultsPage"}
STOP_WORDS = {"dla", "the", "and", "oraz", "bez", "set", "zestaw"}
# What the shop itself states on the product page: Polish shops must show the unit price next to the price.
UNIT_PRICE = re.compile(r"(\d+(?:[.,]\d{1,2})?)\s*zł\s*/\s*(?:1\s*)?(100\s*ml|100\s*g|kg|l\b|litr)", re.IGNORECASE)
SIZE_LABEL = re.compile(r"(?:pojemno[sś][cć]|waga|gramatura|masa netto|zawarto[sś][cć]|obj[eę]to[sś][cć]|"
                        r"wielko[sś][cć] opakowania)\s*(?:netto)?\s*:?\s*(\d+(?:[.,]\d+)?)\s*(kg|g|ml|l)\b", re.IGNORECASE)
UNIT_BASE = {"100ml": ("ml", 100), "100g": ("g", 100), "kg": ("g", 1000), "l": ("ml", 1000), "litr": ("ml", 1000)}
SIZE = re.compile(r"(\d+(?:[.,]\d+)?)\s*(kg|g|gr|ml|l|szt|kaps|tabl|pra[nń]|rolk[aiy]|rolek)\b", re.IGNORECASE)
MULTI = re.compile(r"(\d+)\s*[x×]\s*(\d+(?:[.,]\d+)?)\s*(kg|g|ml|l)\b", re.IGNORECASE)
UNIT_ALIASES = {"gr": "g", "tabl": "tab", "prań": "pran", "pran": "pran", "rolka": "szt", "rolki": "szt",
                "rolky": "szt", "rolek": "szt"}


def size_of(text: str) -> tuple[str, str, int] | None:
    """(quantity, unit, pack_count) read from a product name: '2,25kg' -> ('2.25', 'kg', 1), '6x150ml' -> 6 packs."""
    if m := MULTI.search(text):
        return m[2].replace(",", "."), m[3].lower(), int(m[1])
    sizes = [(m[1].replace(",", "."), UNIT_ALIASES.get(m[2].lower(), m[2].lower())) for m in SIZE.finditer(text)]
    weights = [s for s in sizes if s[1] in ("kg", "g", "ml", "l", "pran", "szt", "kaps", "tab")]
    if not weights:
        return None
    # the largest stated amount is the pack ("32 g białka w porcji, 2000 g" -> 2000 g)
    factor = {"kg": 1000, "l": 1000}
    quantity, unit = max(weights, key=lambda s: float(s[0]) * factor.get(s[1], 1))
    return quantity, unit, 1


def _products(node) -> list[dict]:
    found = []
    if isinstance(node, list):
        for item in node:
            found += _products(item)
    elif isinstance(node, dict):
        kind = node.get("@type")
        kinds = kind if isinstance(kind, list) else [kind]
        if "Product" in kinds or "ProductGroup" in kinds:
            found.append(node)
        for key in ("@graph", "hasVariant", "mainEntity", "itemListElement"):
            if key in node:
                found += _products(node[key])
    return found


# Price specifications that are not what the buyer pays: a suggested retail price (zooart states 2,04 zł for a
# 108,99 zł pack), a struck-through or list price.
NOT_PAID = re.compile(r"MSRP|ListPrice|StrikethroughPrice|InvoicePrice|MinimumAdvertisedPrice|SRP", re.IGNORECASE)


def paid_spec(specs) -> dict:
    """The price specification the buyer pays: a sale price first, then one without a type; never MSRP or list."""
    items = [s for s in (specs if isinstance(specs, list) else [specs])
             if isinstance(s, dict) and s.get("price") not in (None, "")]
    for wanted in (lambda t: "SalePrice" in t, lambda t: not t):
        for spec in items:
            if wanted(str(spec.get("priceType") or "")):
                return spec
    return next((s for s in items if not NOT_PAID.search(str(s.get("priceType") or ""))), {})


def _amount(node, keys=("value", "price")) -> float | None:
    if not isinstance(node, dict):
        return None
    value = next((node[k] for k in keys if node.get(k) not in (None, "")), None)
    if value is None or str(node.get("currency") or node.get("priceCurrency") or "PLN").upper() != "PLN":
        return None
    try:
        return float(str(value).replace(",", ".").replace(" ", ""))
    except ValueError:
        return None


def shipping_of(offer: dict) -> dict | None:
    """The delivery the shop states in an offer's structured data (`shippingDetails`): {price, free_from}, or None.
    A 0,00 zł rate with a free-shipping threshold is free only from that threshold, so its price stays unknown."""
    details = offer.get("shippingDetails") or []
    rates, thresholds = [], []
    for detail in details if isinstance(details, list) else [details]:
        if not isinstance(detail, dict):
            continue
        threshold = _amount(detail.get("freeShippingThreshold"))
        if threshold is not None:
            thresholds.append(threshold)
        rate = detail.get("shippingRate")
        for one in rate if isinstance(rate, list) else [rate]:
            value = _amount(one)
            if value is not None and not (value == 0 and threshold is not None):
                rates.append(value)
    if not rates and not thresholds:
        return None
    found = {}
    if rates:
        found["price"] = f"{min(rates):.2f}"
    if thresholds:
        found["free_from"] = f"{min(thresholds):.2f}"
    return found


def _offer_price(offers) -> tuple[str, str, dict | None] | None:
    """(price, availability, cheapest stated delivery) of the cheapest PLN offer."""
    items = offers if isinstance(offers, list) else [offers]
    best = None
    for offer in items:
        if not isinstance(offer, dict):
            continue
        spec = paid_spec(offer.get("priceSpecification"))
        if offer.get("@type") == "AggregateOffer":
            price = offer.get("lowPrice") or offer.get("price")
        else:
            price = offer.get("price") or spec.get("price")
        currency = offer.get("priceCurrency") or spec.get("priceCurrency") or "PLN"
        if price in (None, "") or str(currency).upper() != "PLN":
            continue
        try:
            value = float(str(price).replace(",", ".").replace(" ", ""))
        except ValueError:
            continue
        if value > 0 and (best is None or value < best[0]):
            best = (value, str(offer.get("availability", "")).rsplit("/", 1)[-1], shipping_of(offer))
    return (f"{best[0]:.2f}", best[1], best[2]) if best else None


def offer_sizes(offers, text: str) -> tuple[int, list[tuple[str, tuple[str, str, int]]]]:
    """(number of distinct PLN prices, [(price, size)]) of a product's offers. A page with several sizes in several
    prices reports the cheapest one first, so a size is only tied to a price by the offer itself: its name or
    address states it, or its SKU carries a number that is one of the sizes the page lists ('...-0450' and a
    '450g' button). Out-of-stock offers are left out."""
    items = [o for o in (offers if isinstance(offers, list) else [offers]) if isinstance(o, dict)]
    on_page = {}
    for m in SIZE.finditer(text[:15000]):
        unit = UNIT_ALIASES.get(m[2].lower(), m[2].lower())
        if unit in MASS_UNITS:
            amount = float(m[1].replace(",", ".")) * MASS_UNITS[unit]
            on_page.setdefault(round(amount), (m[1].replace(",", "."), unit, 1))
    prices, sized = set(), {}
    for offer in items:
        if offer.get("@type") == "AggregateOffer":
            continue
        spec = paid_spec(offer.get("priceSpecification"))
        price = offer.get("price") or spec.get("price")
        currency = offer.get("priceCurrency") or spec.get("priceCurrency") or "PLN"
        try:
            value = float(str(price).replace(",", ".").replace(" ", ""))
        except ValueError:
            continue
        if value <= 0 or str(currency).upper() != "PLN":
            continue
        prices.add(value)
        if re.search(r"OutOfStock|SoldOut|Discontinued", str(offer.get("availability", ""))):
            continue
        size = size_of(" ".join(str(offer.get(k) or "") for k in ("name", "url")))
        if not size:
            numbers = {int(n) for n in re.findall(r"\d+", str(offer.get("sku") or ""))}
            hits = [on_page[n] for n in numbers if n in on_page]
            size = hits[0] if len(hits) == 1 else None
        if size:
            key = (size[0], size[1], size[2])
            if key not in sized or value < sized[key]:
                sized[key] = value
    return len(prices), [(f"{price:.2f}", size) for size, price in sized.items()]


def page_size(text: str, price: float) -> tuple[tuple[str, str, int] | None, str]:
    """(size, how it was found) from the shop's own page text: its stated unit price wins, then a size label."""
    head = text[:15000]
    if m := UNIT_PRICE.search(head):
        unit_price = float(m[1].replace(",", "."))
        unit, amount = UNIT_BASE[re.sub(r"\s+", "", m[2].lower())]
        if unit_price > 0:
            quantity = round(price / unit_price * amount)
            if quantity > 0:
                return (str(quantity), unit, 1), f"cena jednostkowa sklepu {m[1]} zł/{m[2]}"
    if m := SIZE_LABEL.search(head):
        return (m[1].replace(",", "."), m[2].lower(), 1), f"opis na stronie: {m[0].strip()}"
    return None, ""


CORRECTED = re.compile(r"(?:Wyświetlane są wyniki dla|Pokazuję wyniki dla|Showing results for|"
                       r"Czy chodziło Ci o:?|Did you mean:?)\s*\n?\s*([^\n]{3,80})", re.IGNORECASE)


def corrected_phrase(top_text: str) -> str:
    """The phrase Google searched instead of the one typed, when it corrected a typo."""
    m = CORRECTED.search(top_text or "")
    return m[1].strip() if m else ""


def card_number(text: str) -> float | None:
    """The amount of a Google card price: '155,60 zł' and '1 299,00 zł' (thousands split by a space) alike."""
    m = re.match(r"\s*(\d{1,3}(?:[   ]\d{3})+|\d+)(?:[,.](\d{1,2}))?(?!\d)", text or "")
    if not m:
        return None
    return float(re.sub(r"\D", "", m[1]) + "." + (m[2] or "0"))


def is_listing(page: dict) -> bool:
    """A category, brand, search or promotion page lists many products; it is not an offer."""
    def types(node):
        if isinstance(node, list):
            return set().union(*(types(n) for n in node)) if node else set()
        if isinstance(node, dict):
            kind = node.get("@type")
            found = set(kind if isinstance(kind, list) else [kind]) if kind else set()
            for value in node.values():
                if isinstance(value, (list, dict)):
                    found |= types(value)
            return found
        return set()
    if LISTING_URL.search(page.get("url", "")):
        return True
    # a product page may carry a list too (Allegro lists other sellers' offers): a priced Product wins
    return bool(types(page.get("ld") or []) & LISTING_TYPES) and product_of(page) is None


# Product forms: when the phrase names one, offers in another form are a different product.
FORMS = {
    "sztyft": re.compile(r"szty[fwt]|sztif|stick|stift", re.IGNORECASE),
    "spray": re.compile(r"spray|sprayu|aerozol|atomizer", re.IGNORECASE),
    "roll-on": re.compile(r"roll[- ]?on|kulk", re.IGNORECASE),
    "kapsułki": re.compile(r"kapsuł|kaps\b|caps|pods|discs", re.IGNORECASE),
    "proszek": re.compile(r"proszek|proszku|powder", re.IGNORECASE),
    "płyn": re.compile(r"\bpłyn|żel do prania|liquid", re.IGNORECASE),
    "tabletki": re.compile(r"tablet", re.IGNORECASE),
}


FORM_WORDS = {"sztyft": ["sztyft", "sztyfcie", "sztyftu"], "spray": ["spray", "sprayu", "aerozol"],
              "roll-on": ["roll-on", "kulka", "kulce"], "kapsułki": ["kapsułki", "kapsułkach", "kapsułek"],
              "proszek": ["proszek", "proszku"], "płyn": ["płyn", "płynie"], "tabletki": ["tabletki", "tabletkach"]}


def wanted_forms(phrase: str) -> list[str]:
    """Forms the phrase asks for, tolerating typos ("sztywcie", "sztuwcie" -> sztyft)."""
    import difflib
    found = {form for form, pattern in FORMS.items() if pattern.search(phrase)}
    for word in re.findall(r"[\wąćęłńóśźż-]{4,}", phrase.lower()):
        for form, words in FORM_WORDS.items():
            if difflib.get_close_matches(word, words, n=1, cutoff=0.7):
                found.add(form)
    return sorted(found)


def other_form(phrase: str, name: str) -> str:
    """The form the product is in when the phrase asks for another one; '' when it fits or no form is named."""
    wanted = wanted_forms(phrase)
    if not wanted:
        return ""
    found = [form for form, pattern in FORMS.items() if pattern.search(name)]
    if found and not set(found) & set(wanted):
        return found[0]
    return ""


def matches(phrase: str, name: str) -> bool:
    """The product name shares a distinctive word of the search phrase (a brand, a model, a product type)."""
    words = [w for w in re.findall(r"[\wąćęłńóśźż]{3,}", phrase.lower()) if w not in STOP_WORDS]
    text = name.lower()
    # Polish inflects (białkowa / białko / białka): compare word stems of up to five letters
    return not words or any(w[:5] in text for w in words)


CARD_RATING = re.compile(r"Ocena:\s*(\d(?:[,.]\d)?)\s*na\s*5,?\s*\((\d+(?:[,.]\d+)?)\s*(k\+?|tys\.?)?\)",
                         re.IGNORECASE)


def card_rating(labels: str) -> dict:
    """Google's rating of the product on a Shopping card, gathered from reviews on many sites:
    'Ocena: 4,5 na 5, (1k+) opinie' -> {rating: 4.5, reviews: 1000}."""
    m = CARD_RATING.search(labels or "")
    if not m:
        return {}
    count = float(m[2].replace(",", "."))
    if m[3]:
        count *= 1000
    return {"rating": float(m[1].replace(",", ".")), "reviews": int(count)}


def rating_of(product: dict) -> dict:
    """The shop's own customer rating of the product: {rating: 4.7, reviews: 123} or {}."""
    rating = product.get("aggregateRating")
    if isinstance(rating, list):
        rating = rating[0] if rating else None
    if not isinstance(rating, dict):
        return {}
    try:
        value = float(str(rating.get("ratingValue")).replace(",", "."))
        best = float(str(rating.get("bestRating") or 5).replace(",", "."))
        count = int(float(str(rating.get("reviewCount") or rating.get("ratingCount") or 0)))
    except (TypeError, ValueError):
        return {}
    if value <= 0 or best <= 0:
        return {}
    return {"rating": round(value / best * 5, 1), "reviews": count}


def image_of(page: dict) -> str:
    """The product photo's address: the Product's own image in its structured data (relative paths resolved against
    the page), else og:image unless it is the shop's logo."""
    from urllib.parse import urljoin
    base = page.get("url") or ""
    for product in _products(page.get("ld") or []):
        image = product.get("image")
        if isinstance(image, list):
            image = image[0] if image else None
        if isinstance(image, dict):
            image = image.get("url") or image.get("contentUrl")
        if isinstance(image, str) and image.strip():
            full = urljoin(base, image.strip())
            if full.startswith(("http://", "https://")):
                return full
    image = (page.get("meta") or {}).get("og:image") or ""
    if image and not re.search(r"logo|open_graph|placeholder|default[-_]?og", image, re.IGNORECASE):
        full = urljoin(base, image)
        return full if full.startswith(("http://", "https://")) else ""
    return ""


def thumbnail(url: str, size: int = 160) -> str:
    """A small JPEG of the photo as a data: URI, so a page that may not load other sites' images (claude.ai) can
    show it. Uses macOS `sips` to shrink it; returns '' when the photo or the tool is unavailable."""
    import base64
    import shutil
    import subprocess
    import tempfile
    import urllib.request
    if not url or not shutil.which("sips"):
        return ""
    try:
        request = urllib.request.Request(url, headers={"User-Agent": http_page.USER_AGENT, "Accept": "image/*"})
        with urllib.request.urlopen(request, timeout=10) as response:
            data = response.read(3 * 1024 * 1024)
        with tempfile.TemporaryDirectory() as tmp:
            source, target = Path(tmp) / "in", Path(tmp) / "out.jpg"
            source.write_bytes(data)
            subprocess.run(["sips", "-s", "format", "jpeg", "-s", "formatOptions", "70", "-Z", str(size),
                            str(source), "--out", str(target)], capture_output=True, timeout=20, check=True)
            return "data:image/jpeg;base64," + base64.b64encode(target.read_bytes()).decode("ascii")
    except Exception:
        return ""


def product_of(page: dict) -> dict | None:
    """Name, price and availability of the product on a page, from structured data only (no text guessing)."""
    for product in _products(page.get("ld") or []):
        offer = _offer_price(product.get("offers")) if product.get("offers") else None
        if offer:
            found = {"name": str(product.get("name") or page.get("title") or "").strip(), "price": offer[0],
                     "availability": offer[1]}
            if offer[2]:
                found["shipping"] = offer[2]
            found["price_count"], found["sized_offers"] = offer_sizes(product.get("offers"), page.get("text", ""))
            found.update(rating_of(product))
            return found
    meta = page.get("meta") or {}
    price = meta.get("product:price:amount") or meta.get("price")
    if price and (meta.get("product:price:currency") or "PLN").upper() == "PLN":
        name = (page.get("h1") or [page.get("title", "")])[0]
        try:
            return {"name": name.strip(), "price": f"{float(str(price).replace(',', '.')):.2f}",
                    "availability": meta.get("product:availability", "")}
        except ValueError:
            return None
    return None


MASS_UNITS = {"g": 1, "kg": 1000, "ml": 1, "l": 1000}


def complete_size(size: tuple[str, str, int], named, card: dict, on_page) -> tuple[str, str, int]:
    """Fill in the metric a size lacks from the other sources, so one offer can be compared both per piece and per
    kilogram: '52 szt.' and a page that states 4,42 kg -> 52 x 85 g; '6800 g' and a card saying 80 x 85 g -> 80 x 85 g.
    Every source must agree with the others; a guess is never made."""
    quantity, unit, packs = size
    try:
        quantity_f = float(quantity)
    except ValueError:
        return size
    sources = [s for s in (named, on_page) if s]
    if card.get("size") and card.get("unit") in MASS_UNITS:
        sources.append((str(card["size"]), card["unit"], int(card.get("packs") or 1)))
    if unit in ("szt", "kaps", "tab"):
        pieces = round(quantity_f * packs)
        for q, u, n in sources:
            if u not in MASS_UNITS:
                continue
            if n > 1 and n == pieces:              # the same pieces, now with their size
                return q, u, pieces
            if n == 1 and pieces > 1:              # a total amount: split it over the pieces
                return f"{float(q) / pieces:.6g}", u, pieces
        return size
    if unit in MASS_UNITS and packs == 1:
        total = quantity_f * MASS_UNITS[unit]
        for q, u, n in sources:
            if u in MASS_UNITS and n > 1 and abs(float(q) * MASS_UNITS[u] * n - total) <= 0.03 * total:
                return q, u, n                     # the same amount, now with the pieces it comes in
    return size


def metrics_from_titles(titles: list[str]) -> list[str]:
    """The product profile without the model: the metrics most card titles state, weight or volume before pieces
    when the pieces differ in size. ['item'] when too few titles state any amount."""
    sizes = [size_of(t) for t in titles]
    sizes = [s for s in sizes if s]
    need = max(3, len(titles) // 2)
    metric = {"kg": "kg", "g": "kg", "l": "l", "ml": "l", "pran": "pran", "szt": "szt", "kaps": "szt", "tab": "szt"}
    counts: dict[str, int] = {}
    for _, unit, packs in sizes:
        m = metric.get(unit)
        if m:
            counts[m] = counts.get(m, 0) + 1
        if m != "szt" and packs > 1:
            counts["szt"] = counts.get("szt", 0) + 1
    found = sorted((m for m, n in counts.items() if n >= need or (m == "szt" and n >= 3)),
                   key=lambda m: (m == "szt", -counts[m]))
    return found or ["item"]


class GoogleShoppingSource:
    name = "google-shopping"
    label = "Google Shopping i prawdziwe strony sklepów"

    GOOGLE_WAIT = 300      # seconds Chrome's window waits for the user to solve Google's CAPTCHA
    DOMAIN_GAP = 2.5       # seconds between two pages of one shop: bursts on one shop get the farm's IP banned
    GOOGLE_POLL = 3        # seconds between looks at the shown tab (no reload)

    def __init__(self, browser: Browser | None = None, headless: bool = False, use_model: bool = True,
                 minimized: bool = True):
        # Chrome starts once, at the Google search, and stays open (minimized) until the run ends: every restart
        # would flash its window on the screen. It is the user's ordinary Chrome; its window comes up only to show a
        # CAPTCHA. (Headless
        # Chrome is not used: Google answers it with a few cards only and shops show it CAPTCHAs.)
        self.headless = headless
        self.minimized = minimized
        self.browser = browser
        self.chrome_lock = threading.Lock()
        self.notify = None     # set by the run: tells the dashboard what the farm waits for
        self.pages_http = 0
        self.pages_browser = 0
        self.use_model = use_model and llm.available()
        self.card_info: dict[str, dict] = {}
        self.llm_tokens = 0
        self.llm_cost = 0.0
        self.llm_note = ""
        self.categories = json.loads(Path(SAMPLE_FILE).read_text(encoding="utf-8"))["categories"]
        self.search_kb = 0.0
        self.card_titles: dict[str, str] = {}
        self.card_prices: dict[str, str] = {}
        self.metrics: list[str] = []
        self.metrics_why = ""

    def chrome(self) -> Browser:
        with self.chrome_lock:  # extractors run in parallel; one Chrome per profile
            if self.browser is None:
                self.browser = Browser(headless=self.headless, minimized=self.minimized)
            return self.browser

    def close(self) -> None:
        if self.browser is not None:
            self.browser.close()
            self.browser = None

    def category_of(self, phrase: str) -> str | None:
        text = f" {phrase.lower()} "
        scores = {name: sum(word in text for word in words) for name, words in self.categories.items()}
        best = max(scores, key=scores.get)
        # anything not sold by weight, volume or washes is compared per piece, with delivery
        return best if scores[best] else "item"

    def search(self, phrase: str, category: str) -> list[dict]:
        self.category = category
        self.phrase = phrase
        reply = self.chrome().search(phrase)
        if reply.get("captcha"):
            reply = self.wait_for_google(phrase, reply.get("url", "https://www.google.pl/"))
        self.search_kb = reply.get("kb", 0)
        self.corrected = corrected_phrase(reply.get("top", ""))
        if self.corrected and self.corrected.lower() != phrase.lower():
            phrase = self.phrase = self.corrected
        verdicts = None
        if self.use_model:
            try:
                verdicts, self.llm_tokens, self.llm_cost = llm.judge_cards(phrase, reply["cards"],
                                                                           getattr(self, "brief", None))
            except llm.ModelUnavailable as error:
                self.llm_note = f"model niedostępny ({error}), oceniam regułami"
        if category == "item":
            # a phrase outside the known categories: the analyst's product profile says which metrics the product
            # comes in, best first; without the model the card titles decide
            self.metrics = (verdicts or {}).get("metrics") or metrics_from_titles([c["title"] for c in reply["cards"]])
            self.metrics_why = (verdicts or {}).get("metrics_why", "") if verdicts else "według rozmiarów na kartach"
            self.category = category = {"kg": "weight", "l": "volume", "pran": "detergent", "szt": "count"}.get(
                self.metrics[0], "item")
        links = []
        accepted = 0
        for index, card in enumerate(reply["cards"], 1):
            reason = ""
            verdict = (verdicts or {}).get("offers", {}).get(index) if verdicts else None
            if verdict:
                self.card_info[card["url"]] = verdict
            if AGGREGATORS.search(card["shop"]):
                reason = "porównywarka, nie sklep"
            elif verdict and not verdict.get("ok"):
                reason = f"według Analityka {str(verdict.get('why') or 'to inny produkt').rstrip('.')}"
            elif not verdict and NOT_THIS.get(category) and NOT_THIS[category].search(card["title"]):
                reason = "inny produkt niż szukany"
            elif form := other_form(phrase, card["title"]):
                reason = f"inna forma produktu ({form})"
            self.card_titles[card["url"]] = card["title"]
            self.card_prices[card["url"]] = card["price"]
            accepted += (not reason) and index <= (verdicts or {}).get("judged", 0)
            links.append({"url": card["url"], "shop": card["shop"], "title": card["title"],
                          "card_price": card["price"], "skip": reason, **{f"card_{k}": v for k, v in
                                                                          card_rating(card.get("labels", "")).items()}})
        if verdicts:
            self.llm_note = (f"oceniłam {verdicts['judged']} kart modelem Haiku: pasuje {accepted}, "
                             f"odrzucam {len(links) - accepted}")
        return links

    def tell(self, status: str, message: str) -> None:
        if self.notify:
            self.notify(status, message)

    def wait_for_google(self, phrase: str, url: str) -> dict:
        """Google asks for a CAPTCHA: show it in Chrome's window and wait until the user has solved it."""
        if self.headless:
            raise CaptchaRequired(url)
        self.tell("CAPTCHA_WAIT", "Google prosi o potwierdzenie, że nie jesteś robotem. Otworzyłem okno Chrome: rozwiąż "
                                  f"test, a farma sama ruszy dalej (czekam do {self.GOOGLE_WAIT // 60} min).")
        if not self.watch_tab(self.browser, url):
            raise CaptchaRequired(url)
        reply = self.browser.search(phrase)
        if reply.get("captcha"):
            raise CaptchaRequired(url)
        self.tell("ACTIVE", "Dziękuję, Google odblokowany. Pracuję dalej.")
        return reply

    def watch_tab(self, chrome: Browser, url: str, timeout: float = GOOGLE_WAIT, poll: float = GOOGLE_POLL) -> bool:
        """Show the URL in one tab and watch that tab until no test is on screen, without reloading it: a reload
        would wipe out a test the user is solving. True when the test is gone (or there was none to see)."""
        try:
            shown = chrome.show(url)
        except Exception:
            return False
        tab = shown.get("tab")
        if tab is not None and shown.get("blocked"):
            chrome.release(tab)
            return False  # a ban page: nothing the user can solve
        if tab is None or not shown.get("captcha"):
            if tab is not None:
                chrome.release(tab)
            return True  # the page opens without a visible test: nothing for the user to do
        try:
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                time.sleep(poll)
                try:
                    state = chrome.check(tab)
                    if state.get("blocked"):
                        return False  # the test turned into a ban: stop waiting
                    if not state.get("captcha"):
                        time.sleep(1.5)  # let the page finish its redirect after the test
                        return True
                except Exception:
                    continue
            return False
        finally:
            chrome.release(tab)

    def wait_for_shop(self, url: str, timeout: float = GOOGLE_WAIT, poll: float = GOOGLE_POLL) -> bool:
        """A shop asks for a CAPTCHA: show it in Chrome's window and wait until the test is gone from that tab.
        Returns False when the user has not solved it in time."""
        try:
            chrome = self.chrome()
        except Exception:
            return False
        return self.watch_tab(chrome, url, timeout, poll)

    def thumbnail(self, image_url: str) -> str:
        return thumbnail(image_url)

    def web(self, query: str) -> list[dict]:
        """Google web results (tests, forums, reviews) for the reviewer."""
        reply = self.chrome().web(query)
        return [] if reply.get("captcha") else reply.get("results", [])

    def web_candidates(self, phrase: str) -> list[dict]:
        """Shop product pages from Google's ordinary web results, which list shops that Google Shopping does not
        (no Merchant Center feed). Links have the shape of search(): non-shops, articles, listings and comparison
        sites carry a `skip` reason; the analyst's model judges the rest by title and snippet like Shopping cards.
        A price in the snippet stands in for the card price the extractor and the reader check against."""
        self.web_kb, self.web_note, self.web_tokens, self.web_cost = 0.0, "", 0, 0.0
        results, seen = [], set()
        for template in WEB_QUERIES:
            reply = self.chrome().web(template.format(phrase=phrase), limit=10)
            self.web_kb += reply.get("kb", 0)
            if reply.get("captcha"):
                self.web_note = "Google poprosił o CAPTCHA przy zwykłym wyszukiwaniu, kończę na tym, co mam"
                break
            for item in reply.get("results", []):
                if item["url"] not in seen:
                    seen.add(item["url"])
                    results.append(item)
        links, cards = [], []
        for item in results:
            url, title, snippet = item["url"], item.get("title", ""), item.get("snippet", "")
            host = re.sub(r"^www\.", "", re.sub(r"^https?://", "", url).split("/")[0].lower())
            reason = ""
            if AGGREGATORS.search(host):
                reason = "porównywarka, nie sklep"
            elif NOT_SHOPS.search(host):
                reason = "to nie sklep"
            elif ARTICLE_URL.search(url):
                reason = "artykuł albo forum, nie sklep"
            elif LISTING_URL.search(url):
                reason = "strona z listą produktów, nie karta produktu"
            elif form := other_form(phrase, title):
                reason = f"inna forma produktu ({form})"
            price = SNIPPET_PRICE.search(snippet)
            link = {"url": url, "shop": host, "title": title, "card_price": f"{price[1]} zł" if price else "",
                    "skip": reason, "source": "web"}
            links.append(link)
            if not reason:
                cards.append((link, {"title": f"{title} — {snippet[:140]}", "price": link["card_price"]}))
        verdicts = None
        if cards and self.use_model:
            try:
                verdicts, self.web_tokens, self.web_cost = llm.judge_cards(phrase, [c for _, c in cards],
                                                                           getattr(self, "brief", None))
            except llm.ModelUnavailable as error:
                self.web_note = f"model niedostępny ({error}), oceniam wyniki regułami"
        for index, (link, card) in enumerate(cards, 1):
            verdict = (verdicts or {}).get("offers", {}).get(index) if verdicts else None
            if verdict:
                self.card_info[link["url"]] = verdict
                if not verdict.get("ok"):
                    link["skip"] = f"według Analityka {str(verdict.get('why') or 'to inny produkt').rstrip('.')}"
            elif not matches(phrase, link["title"]):
                link["skip"] = "inny produkt niż szukany"
            self.card_titles[link["url"]] = link["title"]
            self.card_prices[link["url"]] = link["card_price"]
        return links

    def flyer_offers(self, phrase: str, brief: dict | None = None) -> dict:
        """Offers from the chains' promotional flyers (blix.pl), read from the pages' pictures by the model."""
        if not self.use_model:
            raise RuntimeError("gazetki czyta model, a jest wyłączony")
        import flyers
        return flyers.offers(phrase, brief)

    def mark_solved(self, url: str) -> None:
        pass  # the user solved it in the visible Chrome; the next fetch simply tries again

    def show(self, url: str) -> None:
        """Show a shop's CAPTCHA to the user: a hidden Chrome is reopened in a window first (same profile)."""
        try:
            self.chrome().show(url)
        except Exception:
            pass

    def read(self, url: str) -> dict:
        """The page from a plain download when it carries a priced product; otherwise from Chrome.

        Some shops (erli.pl) serve a plain download a stale price that only the page's scripts correct, so a
        download whose price is more than 2% off the Google card is read again in Chrome, and Chrome's page wins
        when it carries a priced product (or a CAPTCHA, which the usual CAPTCHA flow then handles). Some shops
        (erli.pl again) show different visitors different prices; when Chrome's price is still off the card, the
        page is marked `price_conflict` and `fetch` takes the card's price for a single item, with a note."""
        try:
            page = http_page.fetch(url)
            if not page["captcha"] and is_listing(page):
                self.pages_http += 1
                page["via"] = "http"
                return page
            product = None if page["captcha"] else product_of(page)
            if product:
                card_price = card_number(self.card_prices.get(url, ""))
                if card_price is None or abs(card_price - float(product["price"])) <= 0.02 * card_price:
                    self.pages_http += 1
                    page["via"] = "http"
                    return page
                fresh = self.chrome().page(url)
                self.pages_browser += 1
                self.pages_repriced = getattr(self, "pages_repriced", 0) + 1
                if fresh.get("captcha") or fresh.get("blocked"):
                    fresh["via"] = "browser"
                    return fresh
                if again := product_of(fresh):
                    fresh["via"] = "browser"
                    if abs(card_price - float(again["price"])) > 0.02 * card_price:
                        fresh["price_conflict"] = {"page": again["price"], "card": f"{card_price:.2f}"}
                    return fresh
                self.pages_http += 1
                page["via"] = "http"
                return page
        except http_page.PageUnavailable:
            pass
        page = self.chrome().page(url)
        self.pages_browser += 1
        page["via"] = "browser"
        return page

    def hand_to_reader(self, result: dict, page: dict, url: str, need: list[str], price: float | None = None,
                       size: tuple | None = None) -> None:
        """Mark a page whose structured data lacks the price or size for the reader: short excerpts of its text, the
        Google card to check against, and what is known already. Without a card price there is nothing to check a
        price against, so such a page stays rejected."""
        card_price = card_number(self.card_prices.get(url, ""))
        text = page.get("text", "")
        if len(text) < 200 or ("price" in need and card_price is None):
            return
        import reader
        card = self.card_titles.get(url, "")
        words = [w for w in re.findall(r"[\wąćęłńóśźż]{4,}", card)][:6]
        result["reading"] = {"need": need, "excerpt": reader.excerpt(text, words), "card_title": card,
                             "card_price": card_price, "price": price, "size": list(size) if size else None}

    def fetch(self, url: str) -> dict:
        page = self.read(url)
        if page.get("blocked"):
            raise SiteBlocked(url)
        if page.get("captcha"):
            raise CaptchaRequired(url)
        if is_listing(page):
            return {"title": page.get("title", ""), "page_kb": round(page.get("kb", 0), 1), "variants": [],
                    "live": True, "problem": "to strona z listą produktów, a nie karta jednego produktu",
                    "problem_code": "listing"}
        product = product_of(page)
        title = (product or {}).get("name") or (page.get("h1") or [page.get("title", "")])[0]
        result = {"title": title, "page_kb": round(page.get("kb", 0), 1), "variant_kb": 0, "promo_text": "",
                  "delivery": None, "variants": [], "live": True, "via": page.get("via", ""), "image": image_of(page),
                  # the page's text stays with the cached result, so the reader can check a brief later
                  "page_text": page.get("text", "")}
        card = self.card_titles.get(url, "")
        if not product:
            result.update(problem="na stronie nie ma danych produktu z ceną", problem_code="no_price")
            if matches(getattr(self, "phrase", ""), title + " " + card) and \
                    not other_form(getattr(self, "phrase", ""), title + " " + card):
                # the reader may still find the price (and size) in the page's text, checked against the card
                self.hand_to_reader(result, page, url, ["price"] if getattr(self, "category", "") == "item"
                                    else ["price", "size"], size=("1", "szt", 1)
                                    if getattr(self, "category", "") == "item" else None)
            return result
        if not matches(getattr(self, "phrase", ""), product["name"] + " " + card):
            result.update(problem=f"„{product['name'][:50]}” to nie to, czego szukasz", problem_code="mismatch")
            return result
        if form := other_form(getattr(self, "phrase", ""), product["name"] + " " + card):
            result.update(problem=f"to inna forma produktu ({form})", problem_code="form")
            return result
        if product.get("availability") and re.search(r"OutOfStock|SoldOut|Discontinued", product["availability"]):
            result.update(problem="produkt niedostępny", problem_code="unavailable")
            return result
        result["rating"] = product.get("rating")
        result["reviews"] = product.get("reviews")
        if product.get("shipping"):
            result["delivery"] = product["shipping"]
        if (conflict := page.get("price_conflict")) and getattr(self, "category", "") == "item":
            # the shop showed Chrome another price than Google's card (prices that differ by visitor): the card is
            # the shop's own price feed; for an item there is no other size the card's price could belong to
            product["price"] = conflict["card"]
            result["price_note"] = (f"cena zmienna u sklepu: strona pokazała {conflict['page']} zł, "
                                    f"karta Google {conflict['card']} zł")
        several = product.get("price_count", 1) > 1 and getattr(self, "category", "") != "item"
        if several and len(product.get("sized_offers") or []) > 1:
            # several sizes in several prices, each offer saying its size: every size is a variant of its own
            result["variants"] = [{"name": f"{title[:55]} {q} {u}".strip(), "price": price, "quantity": q,
                                   "unit": u, "pack_count": n} for price, (q, u, n) in product["sized_offers"]]
            return result
        # the shop's own name first; many shops leave the size out of it, the Google card usually has it
        size, how =(("1", "szt", 1), "") if getattr(self, "category", "") == "item" else \
            page_size(page.get("text", ""), float(product["price"]))
        named = size_of(title)
        if size and named and how.startswith("cena jednostkowa"):
            # the shop's own product name states the size: a unit price that disagrees belongs to another variant,
            # one that agrees within rounding only changes 9998 g into the stated 10 kg
            size = named
        if not size:
            size = named
        info = self.card_info.get(url) or {}
        if not size and several:
            # the page's price is its cheapest size; a card that shows the same price may still name another size
            result.update(problem="strona ma kilka rozmiarów w różnych cenach i nie podaje, który ile kosztuje",
                          problem_code="sizes")
            return result
        if not size and info.get("size") and info.get("unit") in ("g", "kg", "ml", "l", "szt"):
            card_price = card_number(self.card_prices.get(url, ""))
            if card_price is not None and abs(card_price - float(product["price"])) <= 0.02 * card_price:
                size = (str(info["size"]), info["unit"], int(info.get("packs") or 1))
                if size[1] == "szt" and float(size[0]) == 1 and size[2] > 1:
                    size = (str(size[2]), "szt", 1)
        if not size and size_of(card):
            # the size comes from the Google card, so it is only trusted when the card shows the same price:
            # pages with several sizes report their cheapest one, which may not be the card's size
            card_price = card_number(self.card_prices.get(url, ""))
            if card_price is None or abs(card_price - float(product["price"])) > 0.02 * card_price:
                result.update(problem="strona ma kilka wariantów, a cena nie pasuje do karty Google (krok 2)",
                              problem_code="sizes")
                return result
            size = size_of(card)
        if size and getattr(self, "category", "") != "item":
            size = complete_size(size, named, info, page_size(page.get("text", ""), float(product["price"]))[0])
        if not size:
            result.update(problem="ani nazwa, ani strona nie podają ilości w opakowaniu", problem_code="no_size")
            self.hand_to_reader(result, page, url, ["size"], price=float(product["price"]))
            return result
        quantity, unit, packs = size
        if product.get("shipping"):
            result["delivery"] = product["shipping"]  # the shop's own stated delivery: price and free-from threshold
        result["rating"] = product.get("rating")
        result["reviews"] = product.get("reviews")
        result["variants"] = [{"name": title[:70],
                               "price": product["price"], "quantity": quantity, "unit": unit, "pack_count": packs}]
        return result
