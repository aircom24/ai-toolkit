#!/usr/bin/env python3
"""Render an audited price-research ledger as one self-contained HTML report page.

Usage:
  render_report.py <ledger.json> <out.html> [--metric M ...] [--lang en|pl] [--title T] [--note TEXT ...]

Product photos: a confirmed row's `image_file` (a local JPEG, PNG, WebP or GIF of at most 400 KB, path
absolute or relative to the ledger file) is embedded in the page as a data URI, so the photo shows even
where the page may not load remote images. Without it, `image_url` is linked as a remote image that
hides itself when it fails to load. A file that is not one of these image types is ignored.

The page follows the claude.ai Artifact page contract (own <title>, colour tokens for light and
dark themes, phone-width layout, no external scripts), so it can be published as is. It also
opens as a plain local file in any browser.

The same gate as `price_ledger.py rank` applies: the ledger must pass `audit` and hold at least
one confirmed offer. Metrics:
  - given with --metric (repeatable): each must be available for every confirmed row;
    the first one is the headline metric;
  - omitted: scope.metric (or "item") leads; every other metric that all confirmed rows support
    is added; partly supported metrics are listed as not ranked, with the missing rows.

Exit codes: 0 success, 2 invalid input or blocked report. No network access.
"""

from __future__ import annotations

import argparse
import base64
import html
import json
import re
import sys
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))

import price_ledger as ledger  # noqa: E402

CURRENCY_SYMBOLS = {"PLN": "zł", "EUR": "€", "USD": "$", "GBP": "£", "CZK": "Kč", "CHF": "CHF"}
METRIC_ORDER = ("item", "unit", "active", "delivered", "effective", "piece")

LABELS = {
    "en": {
        "lang": "en",
        "eyebrow": "Price research",
        "best": "Best verified offer",
        "by": {"item": "by item price", "unit": "by price per unit", "active": "by price per active unit",
               "delivered": "by price with delivery", "effective": "by total you pay",
               "piece": "by price per item, delivered"},
        "metric": {"item": "Per pack", "unit": "Per unit", "active": "Per active unit",
                   "delivered": "With delivery", "effective": "You pay", "piece": "Per item"},
        "per_item": "{price} per item",
        "unit_group": "Not in the “{metric}” ranking (sold in {unit}, not comparable)",
        "go": "Open offer",
        "runner": "Next best",
        "ranking": "Ranking of verified offers",
        "ranking_hint": "Only offers whose price, stock and seller were confirmed on the shop page.",
        "filter": "Filter offers",
        "filter_ph": "Shop, product, variant…",
        "col": {"rank": "#", "offer": "Offer", "seller": "Seller", "qty": "Quantity", "value": "Value",
                "gap": "Gap to best", "item": "Item price", "unit": "Per unit", "delivery": "Delivery",
                "coupon": "Coupon", "low30": "30-day low", "stock": "Stock", "link": "Link",
                "shown": "Shown price", "status": "Status", "why": "Why not confirmed",
                "reason": "Reason", "pay": "You pay"},
        "best_chip": "best",
        "free": "free",
        "free_from": "free from",
        "no_free": "no free delivery",
        "delivery_unknown": "delivery cost not shown",
        "codes": "Discount codes",
        "no_code": "none found",
        "at_low": "at 30-day low",
        "above_low": "above 30-day low",
        "unconfirmed": "Unconfirmed candidates",
        "unconfirmed_hint": "Prices seen but not verified as purchasable. Check them yourself before buying.",
        "rejected": "Rejected after checking",
        "method": "How this was checked",
        "checked": "Checked",
        "market": "Market",
        "counts": {"discovered": "URLs found", "confirmed": "confirmed", "sources_done": "shops searched",
                   "blocked": "shops blocked", "families": "product families", "rounds": "saturation rounds",
                   "promos": "promotions priced"},
        "not_ranked": "Not ranked",
        "missing_for": "data missing for",
        "blocked_sources": "Blocked sources",
        "variants_unchecked": "other variants not priced",
        "none": "None.",
        "notes": "Notes",
        "open": "open",
        "details": "Details",
        "details_long": "Delivery, stock and codes",
        "pay_line": "You pay {total} · {qty} · {seller}",
        "packs": "{n} packs",
        "regular": "without promo",
        "regular_short": "regular {price}/pack",
        "not_counted": "not counted",
        "match": "Match",
        "variant": "Offer",
        "conditions": "Conditions counted",
        "source": "Source",
        "zoom": "Product photo",
        "close": "Close",
        "none_cond": "none",
        "conditions_note": "Promotions are priced from their mechanic (2+1, second pack −50%, price when buying N) for the packs you must buy. Conditions counted in the ranking: {kinds}; other conditions are shown but not counted.",
    },
    "pl": {
        "lang": "pl",
        "eyebrow": "Porównanie cen",
        "best": "Najlepsza sprawdzona oferta",
        "by": {"item": "wg ceny produktu", "unit": "wg ceny za jednostkę",
               "active": "wg ceny za jednostkę składnika", "delivered": "wg ceny z dostawą",
               "effective": "wg kwoty do zapłaty", "piece": "wg ceny za sztukę z dostawą"},
        "metric": {"item": "Za opakowanie", "unit": "Za jednostkę", "active": "Za składnik",
                   "delivered": "Z dostawą", "effective": "Do zapłaty", "piece": "Za sztukę"},
        "per_item": "{price}/szt.",
        "unit_group": "Poza rankingiem „{metric}” (sprzedawane w {unit}, nieporównywalne)",
        "go": "Przejdź do oferty",
        "runner": "Kolejne najlepsze",
        "ranking": "Ranking sprawdzonych ofert",
        "ranking_hint": "Tylko oferty z ceną, dostępnością i sprzedawcą potwierdzonymi na stronie sklepu.",
        "filter": "Filtruj oferty",
        "filter_ph": "Sklep, produkt, wariant…",
        "col": {"rank": "#", "offer": "Oferta", "seller": "Sprzedawca", "qty": "Ilość", "value": "Wartość",
                "gap": "Różnica", "item": "Cena", "unit": "Za jedn.", "delivery": "Dostawa",
                "coupon": "Kupon", "low30": "Najniższa z 30 dni", "stock": "Dostępność", "link": "Link",
                "shown": "Cena widoczna", "status": "Status", "why": "Dlaczego niepotwierdzona",
                "reason": "Powód", "pay": "Płacisz"},
        "best_chip": "najtaniej",
        "free": "gratis",
        "free_from": "gratis od",
        "no_free": "brak darmowej dostawy",
        "delivery_unknown": "koszt dostawy niepodany",
        "codes": "Kody rabatowe",
        "no_code": "nie znaleziono",
        "at_low": "najniższa z 30 dni",
        "above_low": "powyżej najniższej z 30 dni",
        "unconfirmed": "Niepotwierdzone oferty",
        "unconfirmed_hint": "Ceny widziane, ale niezweryfikowane jako możliwe do kupienia. Sprawdź przed zakupem.",
        "rejected": "Odrzucone po sprawdzeniu",
        "method": "Jak to sprawdzono",
        "checked": "Sprawdzono",
        "market": "Rynek",
        "counts": {"discovered": "znalezionych URL", "confirmed": "potwierdzonych",
                   "sources_done": "przeszukanych sklepów", "blocked": "zablokowanych sklepów",
                   "families": "rodzin produktów", "rounds": "rund nasycenia",
                   "promos": "przeliczonych promocji"},
        "not_ranked": "Bez rankingu",
        "missing_for": "brak danych dla",
        "blocked_sources": "Zablokowane źródła",
        "variants_unchecked": "inne warianty niewycenione",
        "none": "Brak.",
        "notes": "Uwagi",
        "open": "otwórz",
        "details": "Szczegóły",
        "details_long": "Dostawa, dostępność, kody",
        "pay_line": "Płacisz {total} · {qty} · {seller}",
        "packs": "{n} opak.",
        "regular": "bez promocji",
        "regular_short": "zwykle {price}/opak.",
        "not_counted": "nie wliczone",
        "match": "Dopasowanie",
        "variant": "Oferta",
        "conditions": "Wliczone warunki",
        "source": "Źródło",
        "zoom": "Zdjęcie produktu",
        "close": "Zamknij",
        "none_cond": "brak",
        "conditions_note": "Promocje przeliczone z mechaniki (2+1, drugie −50%, cena przy zakupie N) dla liczby opakowań, które trzeba kupić. W rankingu wliczone warunki: {kinds}; pozostałe warunki są pokazane, ale niewliczone.",
    },
}

UNIT_LABELS = {"kg": "kg", "l": "l", "pcs": {"en": "pc", "pl": "szt."}, "m": "m", "m2": "m²"}


def esc(value) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def safe_url(value) -> str | None:
    text = str(value or "").strip()
    try:
        parts = urlsplit(text)
    except ValueError:
        return None
    return text if parts.scheme in {"http", "https"} and parts.netloc else None


class Formatter:
    def __init__(self, lang: str, currency: str):
        self.lang = lang
        self.symbol = CURRENCY_SYMBOLS.get(currency.upper(), currency) if currency else ""

    def number(self, value) -> str:
        try:
            amount = Decimal(str(value).replace(",", "."))
        except Exception:  # noqa: BLE001 - free-text price stays as written
            return str(value)
        text = f"{amount.quantize(Decimal('0.01')):,.2f}"
        if self.lang == "pl":
            text = text.replace(",", " ").replace(".", ",")
        return text

    def money(self, value, unit: str = "") -> str:
        if value in (None, ""):
            return ""
        text = self.number(value)
        if self.symbol:
            text = f"{text} {self.symbol}"
        if unit:
            label = UNIT_LABELS.get(unit, unit)
            if isinstance(label, dict):
                label = label.get(self.lang, label["en"])
            text += f"/{label}"
        return text


def pick_metrics(data: dict, requested: list[str]) -> tuple[list[tuple[str, list, str]], list[tuple[str, list]]]:
    if requested:
        ranked = []
        for metric in dict.fromkeys(requested):
            rows, missing, unit = ledger.ranking(data, metric)
            if missing:
                ledger.die(f"report blocked; metric {metric} missing for: {', '.join(missing)}")
            ranked.append((metric, rows, unit))
        return ranked, []
    lead = data.get("scope", {}).get("metric", "item")
    if lead not in ledger.METRICS:
        lead = "item"
    order = [lead] + [m for m in METRIC_ORDER if m != lead]
    ranked, partial = [], []
    for metric in order:
        rows, missing, unit = ledger.ranking(data, metric)
        if not rows:
            continue
        if missing:
            partial.append((metric, missing))
        else:
            ranked.append((metric, rows, unit))
    if not ranked:
        rows, missing, unit = ledger.ranking(data, "item")
        ledger.die(f"report blocked; item_price missing for: {', '.join(missing)}")
    return ranked, partial


def quantity_text(entry: dict) -> str:
    if entry.get("quantity_text"):
        return str(entry["quantity_text"])
    value, unit = entry.get("quantity_value"), entry.get("quantity_unit")
    if value in (None, ""):
        return ""
    text = f"{value} {unit}".strip() if unit else str(value)
    count = ledger.pack_count(entry)
    return f"{count.normalize()} × {text}" if count > 1 else text


def delivery_text(entry: dict, fmt: Formatter, t: dict) -> str:
    cost = ledger.delivery_cost(entry)
    parts = []
    if cost is not None:
        parts.append(t["free"] if cost == 0 else fmt.money(cost))
    elif entry.get("delivery_unknown"):
        parts.append(t["delivery_unknown"])
    threshold = str(entry.get("free_delivery_threshold") or "").strip()
    if threshold.lower() == "none":
        parts.append(t["no_free"])
    elif threshold and threshold.lower() != "unknown":
        parts.append(f"{t['free_from']} {fmt.money(threshold)}")
    if entry.get("delivery_note"):
        parts.append(str(entry["delivery_note"]))
    return " · ".join(parts)


IMAGE_TYPES = ((b"\xff\xd8\xff", "image/jpeg"), (b"\x89PNG\r\n\x1a\n", "image/png"),
               (b"GIF87a", "image/gif"), (b"GIF89a", "image/gif"))
IMAGE_MAX_BYTES = 400_000


def image_type(data: bytes) -> str | None:
    for magic, mime in IMAGE_TYPES:
        if data.startswith(magic):
            return mime
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def image_src(entry: dict, base: Path) -> str | None:
    """Embedded photo from image_file when it is a small real image, else the remote image_url."""
    name = entry.get("image_file")
    if name:
        path = Path(str(name))
        path = path if path.is_absolute() else base / path
        try:
            data = path.read_bytes() if path.stat().st_size <= IMAGE_MAX_BYTES else b""
        except OSError:
            data = b""
        mime = image_type(data)
        if mime:
            return f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"
    return safe_url(entry.get("image_url"))


def image_html(entry: dict, base: Path, cls: str) -> str:
    src = image_src(entry, base)
    if not src:
        return ""
    return (f'<img class="{cls}" src="{esc(src)}" alt="{esc(entry.get("title"))}" loading="lazy" '
            f'referrerpolicy="no-referrer" data-photo>')


def coupon_html(entry: dict, fmt: Formatter, t: dict | None = None) -> str:
    code = entry.get("coupon_code")
    if not code:
        if t and entry.get("coupon_checked"):
            return (f'<span class="muted">{esc(t["no_code"])}</span>'
                    f'<div class="sub">{esc(entry["coupon_checked"])}</div>')
        return ""
    out = f'<code class="code">{esc(code)}</code>'
    if entry.get("coupon_price") not in (None, ""):
        out += f' → <span class="num">{esc(fmt.money(entry["coupon_price"]))}</span>'
    if entry.get("coupon_note"):
        out += f'<div class="sub">{esc(entry["coupon_note"])}</div>'
    return out


def low30_html(entry: dict, fmt: Formatter, t: dict) -> str:
    low = entry.get("lowest_30d")
    if low in (None, ""):
        return ""
    item = ledger.decimal(entry, "item_price")
    low_value = ledger.decimal(entry, "lowest_30d")
    chip = ""
    if item is not None and low_value is not None:
        if item <= low_value:
            chip = f'<span class="chip ok">{esc(t["at_low"])}</span>'
        else:
            chip = f'<span class="chip warn">{esc(t["above_low"])}</span>'
    return f'<span class="num">{esc(fmt.money(low))}</span> {chip}'


def link_html(url, label: str) -> str:
    target = safe_url(url)
    if not target:
        return ""
    return f'<a href="{esc(target)}" target="_blank" rel="noopener noreferrer">{esc(label)}</a>'


PROMO_TEXT = {
    "en": {"plus": "{paid}+{free} · buy {packs}", "second_pct": "2nd −{pct}% · buy 2",
           "second_fix": "2nd for {price} · buy 2", "each": "{price} each when buying {packs}",
           "price": "promo price {price}"},
    "pl": {"plus": "{paid}+{free} · kup {packs} opak.", "second_pct": "drugie −{pct}% · kup 2",
           "second_fix": "drugie za {price} · kup 2", "each": "{price}/opak. przy {packs}",
           "price": "cena promocyjna {price}"},
}
CONDITION_TEXT = {
    "en": {"app": "app", "card": "card", "coupon": "coupon", "membership": "membership card"},
    "pl": {"app": "aplikacja", "card": "karta", "coupon": "kupon", "membership": "karta hurtowni"},
}


def promo_label(entry: dict, fmt: Formatter) -> str:
    raw = str(entry.get("promo") or "").strip().lower().replace(" ", "").replace(",", ".")
    words = PROMO_TEXT[fmt.lang]
    if match := re.fullmatch(r"(\d+)\+(\d+)", raw):
        return words["plus"].format(paid=match[1], free=match[2], packs=int(match[1]) + int(match[2]))
    if match := re.fullmatch(r"second:-(\d+(?:\.\d+)?)%", raw):
        return words["second_pct"].format(pct=match[1])
    if match := re.fullmatch(r"second:(\d+(?:\.\d+)?)", raw):
        return words["second_fix"].format(price=fmt.money(match[1]))
    if match := re.fullmatch(r"each:(\d+)@(\d+(?:\.\d+)?)", raw):
        return words["each"].format(price=fmt.money(match[2]), packs=match[1])
    if match := re.fullmatch(r"price:(\d+(?:\.\d+)?)", raw):
        return words["price"].format(price=fmt.money(match[1]))
    return str(entry.get("promo") or "")


def condition_label(entry: dict, lang: str) -> str:
    kind, name = ledger.promo_requires(entry)
    if not kind:
        return ""
    return f"{CONDITION_TEXT[lang].get(kind, kind)} {name}".strip()


def soft_decimal(value) -> Decimal | None:
    """A number from free text such as '21,99 zł'; None when there is none."""
    match = re.search(r"\d+(?:[.,]\d+)?", str(value or ""))
    return Decimal(match[0].replace(",", ".")) if match else None


def chips_html(entry: dict, data: dict, fmt: Formatter, t: dict) -> str:
    """One line of state chips: promotion mechanic, its condition, validity, 30-day low."""
    chips = []
    if entry.get("promo") not in (None, ""):
        counted = ledger.promo_counted(entry, data)
        chips.append(f'<span class="chip promo">{esc(promo_label(entry, fmt))}</span>')
        cond = condition_label(entry, fmt.lang)
        if cond:
            cls = "cond" if counted else "warn"
            label = cond if counted else f'{t["not_counted"]}: {cond}'
            chips.append(f'<span class="chip {cls}">{esc(label)}</span>')
    if entry.get("promo_valid"):
        chips.append(f'<span class="chip">{esc(entry["promo_valid"])}</span>')
    low = soft_decimal(entry.get("lowest_30d"))
    try:
        bought = ledger.purchase(entry, data)
    except SystemExit:
        bought = None
    if low is not None and bought:
        per_pack = bought[1] / bought[0]
        cls, label = ("ok", t["at_low"]) if per_pack <= low else ("warn", t["above_low"])
        chips.append(f'<span class="chip {cls}">{esc(label)} · {esc(fmt.money(low))}</span>')
    if entry.get("variants_unchecked"):
        chips.append(f'<span class="chip warn">{esc(t["variants_unchecked"])}</span>')
    return f'<div class="chips">{"".join(chips)}</div>' if chips else ""


def pay_html(entry: dict, data: dict, fmt: Formatter, t: dict) -> str:
    """What the buyer pays at the till for the ranked purchase, plus the packs it takes."""
    bought = ledger.purchase(entry, data)
    if not bought:
        return ""
    packs, total = bought
    out = f'<span class="num">{esc(fmt.money(total))}</span>'
    notes = []
    if packs > 1:
        notes.append(t["packs"].format(n=packs))
    items = packs * ledger.pack_count(entry)
    if items > 1:
        notes.append(t["per_item"].format(price=fmt.money(ledger.money(total / items))))
    if ledger.promo_counted(entry, data):
        notes.append(t["regular_short"].format(price=fmt.money(entry.get("item_price"))))
    if notes:
        out += f'<div class="sub">{esc(" · ".join(notes))}</div>'
    return out


PHOTOS: dict[str, str] = {}


def thumb_html(entry: dict, base: Path, cls: str = "thumb") -> str:
    """A photo slot that points at the page's single photo store, so each image is embedded once."""
    src = image_src(entry, base)
    if not src:
        return f'<span class="{cls} empty" aria-hidden="true"></span>'
    PHOTOS[entry["id"]] = src
    return (f'<button type="button" class="{cls}" data-zoom="{esc(entry["id"])}" aria-label="{esc(entry.get("title"))}">'
            f'<img data-ref="{esc(entry["id"])}" alt="" loading="lazy" referrerpolicy="no-referrer"></button>')


def photo_store() -> str:
    if not PHOTOS:
        return ""
    images = "".join(f'<img id="photo-{esc(key)}" src="{esc(src)}" alt="" referrerpolicy="no-referrer" data-photo>'
                     for key, src in PHOTOS.items())
    return f'<div id="photo-store" hidden>{images}</div>'


def facts_html(entry: dict, fmt: Formatter, t: dict) -> str:
    """Long evidence (delivery, stock, coupon sweep, match) that lives behind a disclosure."""
    rows = []
    for label, value in (
        (t["col"]["delivery"], delivery_text(entry, fmt, t)),
        (t["col"]["stock"], entry.get("stock_status")),
        (t["col"]["qty"], quantity_text(entry)),
        (t["match"], entry.get("match")),
        (t["variant"], entry.get("variant")),
        (t["conditions"], entry.get("coupon_note")),
        (t["checked"], entry.get("checked_at")),
    ):
        if value:
            rows.append(f"<div><dt>{esc(label)}</dt><dd>{esc(value)}</dd></div>")
    if entry.get("coupon_code") or entry.get("coupon_checked"):
        rows.append(f'<div><dt>{esc(t["codes"])}</dt><dd>{coupon_html(entry, fmt, t)}</dd></div>')
    link = link_html(entry.get("evidence_url") or entry.get("raw_url"), t["source"] + " ↗")
    if link:
        rows.append(f'<div><dt>{esc(t["col"]["link"])}</dt><dd>{link}</dd></div>')
    return f'<dl class="facts">{"".join(rows)}</dl>'


def ranking_table(metric: str, rows: list, unit: str, entries: dict, data: dict, fmt: Formatter,
                  t: dict, base: Path) -> str:
    c = t["col"]
    worst = max(Decimal(row["value"]) for row in rows) or Decimal(1)
    body = []
    for row in rows:
        entry = entries[row["id"]]
        value = Decimal(row["value"])
        share = max(4, int(value / worst * 100)) if worst else 100
        best = row["rank"] == 1
        gap = (f'<span class="num">+{esc(fmt.money(row["delta"]))}</span>'
               f'<div class="sub">+{esc(row["delta_pct"])}%</div>') if not best else \
            f'<span class="chip ok">{esc(t["best_chip"])}</span>'
        search = " ".join(str(entry.get(k, "")) for k in ("title", "seller", "variant", "promo_requires")).lower()
        detail_id = f"d-{metric}-{row['id']}"
        body.append(
            f'<tr class="row{" top" if best else ""}" data-search="{esc(search)}">'
            f'<td class="num rank" data-v="{row["rank"]}">{row["rank"]}</td>'
            f'<td class="offer" data-v="{esc(row["title"])}"><div class="offer-in">{thumb_html(entry, base)}'
            f'<div class="offer-text"><div class="title clamp2" title="{esc(row["title"])}">{esc(row["title"])}</div>'
            f'{chips_html(entry, data, fmt, t)}</div></div></td>'
            f'<td class="seller" data-v="{esc(row["seller"])}">{esc(row["seller"])}</td>'
            f'<td class="num value" data-v="{row["value"]}"><span class="tag{" best" if best else ""}">'
            f'{esc(fmt.money(row["value"], unit))}</span><span class="bar" style="--w:{share}%"></span></td>'
            f'<td class="num pay" data-v="{esc(row["total"])}">{pay_html(entry, data, fmt, t)}</td>'
            f'<td class="num gap" data-v="{row["delta"]}">{gap}</td>'
            f'<td class="more"><button type="button" class="toggle" aria-expanded="false" '
            f'aria-controls="{detail_id}">{esc(t["details"])}</button></td></tr>'
            f'<tr class="detail" id="{detail_id}" hidden><td colspan="7">{facts_html(entry, fmt, t)}</td></tr>')
    head = [(c["rank"], "num", True), (c["offer"], "", True), (c["seller"], "", True),
            (t["metric"][metric], "num", True), (c["pay"], "num", True), (c["gap"], "num", True),
            ("", "", False)]
    thead = "".join(
        f'<th scope="col" class="{cls}"><button type="button" class="sort" data-col="{i}">{esc(label)}</button></th>'
        if sortable else f'<th scope="col" class="{cls}"><span class="sr">{esc(t["details"])}</span></th>'
        for i, (label, cls, sortable) in enumerate(head))
    return (f'<div class="scroll"><table class="rank-table"><thead><tr>{thead}</tr></thead>'
            f'<tbody>{"".join(body)}</tbody></table></div>')


def hero(metric: str, rows: list, unit: str, entries: dict, data: dict, fmt: Formatter, t: dict,
         base: Path) -> str:
    top = rows[0]
    entry = entries[top["id"]]
    packs, total = ledger.purchase(entry, data)
    pay_line = t["pay_line"].format(total=fmt.money(total), qty=quantity_text(entry) or "",
                                    seller=entry.get("seller", ""))
    if packs > 1:
        pay_line += " · " + t["packs"].format(n=packs)
    go = safe_url(entry.get("evidence_url")) or safe_url(top["raw_url"])
    button = (f'<a class="go" href="{esc(go)}" target="_blank" rel="noopener noreferrer">{esc(t["go"])} ↗</a>'
              if go else "")
    runners = "".join(
        f'<li class="runner">{thumb_html(entries[row["id"]], base, "thumb sm")}'
        f'<div class="runner-text"><span class="num runner-price">{esc(fmt.money(row["value"], unit))}</span>'
        f'<span class="clamp2 runner-title" title="{esc(row["title"])}">{esc(row["title"])}</span>'
        f'<span class="sub">{esc(row["seller"])} · +{esc(fmt.money(row["delta"]))} (+{esc(row["delta_pct"])}%)</span>'
        f'{chips_html(entries[row["id"]], data, fmt, t)}</div></li>'
        for row in rows[1:3])
    runner_block = (f'<aside class="runners" aria-labelledby="run-h"><h3 id="run-h">{esc(t["runner"])}</h3>'
                    f'<ol start="2">{runners}</ol></aside>' if runners else "")
    return f'''
<section class="hero" aria-labelledby="best-h">
  <article class="shelf-tag">
    {thumb_html(entry, base, "hero-img")}
    <div class="hero-main">
      <p class="eyebrow" id="best-h">{esc(t["best"])} · {esc(t["by"][metric])}</p>
      <h2 class="hero-title clamp2" title="{esc(entry.get("title"))}">{esc(entry.get("title"))}</h2>
      <p class="price">{esc(fmt.money(top["value"], unit))}</p>
      <p class="pay-line">{esc(pay_line)}</p>
      {chips_html(entry, data, fmt, t)}
      <div class="hero-actions">{button}
        <details class="hero-more"><summary>{esc(t["details_long"])}</summary>{facts_html(entry, fmt, t)}</details>
      </div>
    </div>
  </article>
  {runner_block}
</section>'''


def other_table(rows: list[dict], data: dict, fmt: Formatter, t: dict, rejected: bool, base: Path) -> str:
    c = t["col"]
    if not rows:
        return f'<p class="muted">{esc(t["none"])}</p>'
    body = []
    for entry in rows:
        shown = entry.get("item_price") or entry.get("listing_price") or entry.get("displayed_price") or ""
        unit_value = ""
        if not rejected and shown and entry.get("quantity_value") not in (None, ""):
            try:
                value = ledger.rank_value({**entry, "item_price": shown}, "unit", data)
                unit_name = ledger.base_unit(entry)[0]
                unit_value = fmt.money(value, unit_name) if value is not None else ""
            except SystemExit:
                unit_value = ""
        search = " ".join(str(entry.get(k, "")) for k in ("title", "seller", "source", "reason")).lower()
        reason = str(entry.get("reason") or "")
        why = (f'<details class="why"><summary><span class="clamp2">{esc(reason)}</span></summary>'
               f'<p>{esc(reason)}</p></details>') if len(reason) > 90 else esc(reason)
        cells = [f'<div class="title clamp2" title="{esc(entry.get("title"))}">{esc(entry.get("title"))}</div>'
                 f'{chips_html(entry, data, fmt, t)}',
                 f'<span class="num">{esc(fmt.money(shown) if shown else "")}</span>']
        if not rejected:
            cells.append(f'<span class="num">{esc(unit_value)}</span>')
        cells += [why, link_html(entry.get("evidence_url") or entry.get("raw_url"), t["open"] + " ↗")]
        classes = ["offer", "num", "num", "why-cell", "link"] if not rejected else ["offer", "num", "why-cell", "link"]
        body.append(f'<tr data-search="{esc(search)}">'
                    + "".join(f'<td class="{cls}">{cell}</td>' for cls, cell in zip(classes, cells)) + "</tr>")
    heads = [c["offer"], c["shown"]] + ([] if rejected else [c["unit"]]) + \
            [c["reason"] if rejected else c["why"], c["link"]]
    thead = "".join(f'<th scope="col">{esc(h)}</th>' for h in heads)
    return (f'<div class="scroll"><table class="plain"><thead><tr>{thead}</tr></thead>'
            f'<tbody>{"".join(body)}</tbody></table></div>')


STYLE = """
/* Layout: a compact shelf-tag card for the winner beside the runners-up, then one ranking table
   whose long evidence folds into a detail row, then the evidence trail. Rows stay one or two lines. */
:root {
  --paper: #f5f6f2; --surface: #ffffff; --ink: #1b2330; --muted: #5b6573; --line: #dde1d8;
  --accent: #1f5f8b; --tag: #ffd84d; --tag-ink: #1b1a12; --ok: #2f7d4f; --warn: #a3561a;
  --promo: #b4232f; --cond: #5b3fa3; --bar: #c9d7e2; --photo: #ffffff;
  --display: "Archivo", "Arial Narrow", system-ui, sans-serif;
  --body: "IBM Plex Sans", system-ui, -apple-system, "Segoe UI", sans-serif;
  --mono: "IBM Plex Mono", ui-monospace, "SFMono-Regular", Menlo, monospace;
}
@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) {
  --paper: #12161c; --surface: #1a2029; --ink: #e7eaee; --muted: #9aa3b0; --line: #2c3440;
  --accent: #7fb6dd; --tag: #f2c94c; --tag-ink: #17150c; --ok: #6cc28f; --warn: #e3a066;
  --promo: #ff8a8f; --cond: #b9a4f2; --bar: #2e4558; --photo: #f4f4f2; color-scheme: dark; } }
:root[data-theme="dark"] {
  --paper: #12161c; --surface: #1a2029; --ink: #e7eaee; --muted: #9aa3b0; --line: #2c3440;
  --accent: #7fb6dd; --tag: #f2c94c; --tag-ink: #17150c; --ok: #6cc28f; --warn: #e3a066;
  --promo: #ff8a8f; --cond: #b9a4f2; --bar: #2e4558; --photo: #f4f4f2; color-scheme: dark; }
* { box-sizing: border-box; }
body { background: var(--paper); color: var(--ink); font: 15px/1.5 var(--body); }
.page { max-width: 1180px; margin: 0 auto; padding-block: 24px 56px;
  padding-left: max(16px, env(safe-area-inset-left, 0px)); padding-right: max(16px, env(safe-area-inset-right, 0px));
  display: grid; gap: 32px; }
h1, h2, h3 { font-family: var(--display); text-wrap: balance; margin: 0; line-height: 1.15; }
h1 { font-size: clamp(1.6rem, 3.6vw, 2.3rem); font-weight: 800; font-stretch: 85%; }
h2 { font-size: 1.3rem; font-weight: 700; }
h3 { font-size: .75rem; text-transform: uppercase; letter-spacing: .08em; color: var(--muted); font-weight: 600; }
p { margin: 0; }
a { color: var(--accent); }
a:focus-visible, button:focus-visible, input:focus-visible, summary:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
button { font: inherit; color: inherit; }
.sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; }
.eyebrow { font: 600 .72rem/1.3 var(--body); text-transform: uppercase; letter-spacing: .1em; color: var(--muted); }
header { display: grid; gap: 6px; }
.meta { color: var(--muted); display: flex; flex-wrap: wrap; gap: 2px 16px; font-size: .9rem; }
.num, .price { font-family: var(--mono); font-variant-numeric: tabular-nums; }
.sub { color: var(--muted); font-size: .8rem; line-height: 1.35; }
.muted { color: var(--muted); }
.clamp2 { display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.banner { border: 1px solid var(--warn); color: var(--warn); padding: 10px 14px; border-radius: 6px; }

/* chips encode state: promotion, its condition, price level */
.chips { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 4px; }
.chip { display: inline-block; font-size: .72rem; line-height: 1.5; padding: 0 7px; border-radius: 999px;
  border: 1px solid var(--line); color: var(--muted); white-space: nowrap; }
.chip.ok { color: var(--ok); border-color: currentColor; }
.chip.warn { color: var(--warn); border-color: currentColor; }
.chip.promo { color: var(--promo); border-color: currentColor; font-weight: 600; }
.chip.cond { color: var(--cond); border-color: currentColor; font-weight: 600; }

/* hero */
.hero { display: grid; grid-template-columns: minmax(0, 1.7fr) minmax(0, 1fr); gap: 20px; align-items: start; }
.shelf-tag { background: var(--tag); color: var(--tag-ink); padding: 20px; border-radius: 4px 4px 4px 22px;
  display: grid; grid-template-columns: 168px minmax(0, 1fr); gap: 20px; align-items: start; }
.shelf-tag .eyebrow, .shelf-tag .sub { color: var(--tag-ink); opacity: .75; }
.shelf-tag .chip { color: var(--tag-ink); border-color: color-mix(in srgb, var(--tag-ink) 35%, transparent);
  background: color-mix(in srgb, var(--surface) 55%, transparent); }
.hero-main { display: grid; gap: 6px; min-width: 0; }
.hero-title { font-size: clamp(1.15rem, 2.4vw, 1.45rem); font-weight: 700; }
.price { font-size: clamp(2rem, 5vw, 2.8rem); font-weight: 600; line-height: 1.05; letter-spacing: -.02em; }
.pay-line { font-weight: 500; }
.hero-actions { display: flex; flex-wrap: wrap; gap: 8px 16px; align-items: center; margin-top: 6px; }
.go { background: var(--tag-ink); color: var(--tag); text-decoration: none; font-weight: 600;
  padding: 8px 16px; border-radius: 999px; }
.go:focus-visible { outline-color: var(--tag-ink); }
.hero-more summary { cursor: pointer; font-weight: 500; text-decoration: underline; text-underline-offset: 3px; }
.hero-more[open] { flex-basis: 100%; }
.hero-more .facts { margin-top: 10px; }
.runners { display: grid; gap: 10px; min-width: 0; }
.runners ol { list-style: none; margin: 0; padding: 0; display: grid; gap: 10px; }
.runner { display: grid; grid-template-columns: 64px minmax(0, 1fr); gap: 12px; padding: 12px;
  background: var(--surface); border: 1px solid var(--line); border-radius: 8px; }
.runner-text { display: grid; gap: 2px; min-width: 0; }
.runner-price { font-weight: 600; font-size: 1.05rem; }
.runner-title { font-weight: 500; }

/* photos: square, product centred, click to enlarge */
.thumb, .hero-img { display: block; padding: 0; border: 1px solid var(--line); background: var(--photo);
  border-radius: 6px; overflow: hidden; cursor: zoom-in; flex: none; }
.thumb { width: 72px; height: 72px; }
.thumb.sm { width: 64px; height: 64px; }
.hero-img { width: 168px; height: 168px; border-color: transparent; }
.thumb img, .hero-img img { width: 100%; height: 100%; object-fit: contain; display: block; }
.thumb.empty, .hero-img.empty { cursor: default; background: color-mix(in srgb, var(--line) 50%, var(--surface)); }
dialog.zoom { border: 0; padding: 0; background: transparent; max-width: min(92vw, 900px); }
dialog.zoom::backdrop { background: rgb(0 0 0 / .72); }
dialog.zoom img { display: block; max-width: 100%; max-height: 86vh; border-radius: 6px; background: #fff; }
dialog.zoom button { position: absolute; top: 8px; right: 8px; background: var(--surface); color: var(--ink);
  border: 1px solid var(--line); border-radius: 999px; padding: 4px 12px; cursor: pointer; }

/* sections and controls */
section.block { display: grid; gap: 12px; min-width: 0; }
.block-head { display: flex; flex-wrap: wrap; gap: 12px 24px; align-items: end; justify-content: space-between; }
.tabs { display: flex; flex-wrap: wrap; gap: 6px; }
.tabs button { font: 500 .9rem var(--body); color: var(--ink); background: var(--surface); border: 1px solid var(--line);
  border-radius: 999px; padding: 5px 14px; cursor: pointer; }
.tabs button[aria-selected="true"] { background: var(--ink); color: var(--paper); border-color: var(--ink); }
.filter { display: grid; gap: 4px; font-size: .8rem; color: var(--muted); }
.filter input { font: inherit; font-size: .95rem; color: var(--ink); background: var(--surface); border: 1px solid var(--line);
  border-radius: 6px; padding: 7px 10px; width: min(280px, 100%); }

/* tables: fixed column widths so long evidence never stretches a row */
.scroll { overflow-x: auto; border: 1px solid var(--line); border-radius: 8px; background: var(--surface); }
table { border-collapse: collapse; width: 100%; font-size: .9rem; }
th, td { text-align: left; padding: 10px 12px; border-bottom: 1px solid var(--line); vertical-align: middle; }
tbody tr:last-child td { border-bottom: 0; }
th { font-size: .7rem; text-transform: uppercase; letter-spacing: .07em; color: var(--muted); font-weight: 600;
  white-space: nowrap; background: color-mix(in srgb, var(--paper) 60%, var(--surface)); }
th.num, td.num { text-align: right; }
.sort { all: unset; cursor: pointer; }
.sort::after { content: " ↕"; opacity: .4; }
.sort[data-dir="asc"]::after { content: " ↑"; opacity: 1; }
.sort[data-dir="desc"]::after { content: " ↓"; opacity: 1; }
.rank-table { min-width: 860px; table-layout: fixed; }
.rank-table col.c-rank { width: 44px; } .rank-table col.c-seller { width: 140px; }
.rank-table col.c-value { width: 130px; } .rank-table col.c-pay { width: 130px; }
.rank-table col.c-gap { width: 96px; } .rank-table col.c-more { width: 104px; }
.rank-table tr.row.top { background: color-mix(in srgb, var(--tag) 14%, var(--surface)); }
.rank-table tr.row:has(+ tr.detail:not([hidden])) td { border-bottom-color: transparent; }
.rank { color: var(--muted); }
.offer-in { display: flex; gap: 12px; align-items: center; min-width: 0; }
.offer-text { min-width: 0; }
.title { font-weight: 500; line-height: 1.35; }
.seller { font-weight: 500; }
td.value { white-space: nowrap; }
td.pay .sub { font-family: var(--body); }
.tag { display: inline-block; padding: 1px 6px; border-radius: 3px; font-weight: 600; }
.tag.best { background: var(--tag); color: var(--tag-ink); }
.bar { display: block; height: 3px; margin-top: 6px; margin-left: auto; width: var(--w); background: var(--bar); border-radius: 2px; }
tr.top .bar { background: var(--tag); }
.toggle { background: none; border: 1px solid var(--line); border-radius: 999px; padding: 3px 10px; cursor: pointer;
  font-size: .8rem; color: var(--accent); white-space: nowrap; }
.toggle::after { content: " ▾"; }
.toggle[aria-expanded="true"]::after { content: " ▴"; }
tr.detail td { background: color-mix(in srgb, var(--paper) 70%, var(--surface)); padding: 12px 16px 16px 56px; }
.facts { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(240px, 100%), 1fr)); gap: 10px 24px; margin: 0; }
.facts dt { font-size: .68rem; text-transform: uppercase; letter-spacing: .08em; color: var(--muted); }
.shelf-tag .facts dt { color: var(--tag-ink); opacity: .7; }
.facts dd { margin: 0; overflow-wrap: anywhere; font-size: .88rem; }
.code { font-family: var(--mono); background: var(--paper); border: 1px dashed var(--line); padding: 0 5px; border-radius: 3px; }
table.plain { table-layout: fixed; min-width: 760px; }
table.plain th:nth-child(1) { width: 34%; }
table.plain td.why-cell { color: var(--muted); font-size: .85rem; }
table.plain td.link { white-space: nowrap; }
.why summary { cursor: pointer; list-style: none; }
.why summary::-webkit-details-marker { display: none; }
.why[open] summary { display: none; }
.why p { color: var(--muted); }
details.fold { border-top: 1px solid var(--line); padding-top: 12px; }
details.fold > summary { cursor: pointer; font-family: var(--display); font-weight: 700; font-size: 1.1rem; }
details.fold[open] > summary { margin-bottom: 12px; }
.stats { display: flex; flex-wrap: wrap; gap: 8px 28px; margin: 0; }
.stats div { display: grid; }
.stats dt { order: 2; color: var(--muted); font-size: .8rem; }
.stats dd { order: 1; margin: 0; font: 600 1.25rem var(--mono); font-variant-numeric: tabular-nums; }
.method ul { margin: 0; padding-left: 1.2em; display: grid; gap: 4px; max-width: 75ch; }

@media (max-width: 860px) {
  .hero { grid-template-columns: minmax(0, 1fr); }
  .runners ol { grid-template-columns: repeat(auto-fit, minmax(min(260px, 100%), 1fr)); }
}
/* phones: ranking rows become cards, no sideways scrolling for the main list */
@media (max-width: 640px) {
  .shelf-tag { grid-template-columns: 96px minmax(0, 1fr); gap: 14px; padding: 16px; }
  .hero-img { width: 96px; height: 96px; }
  .rank-table { min-width: 0; table-layout: auto; }
  .rank-table colgroup, .rank-table thead { display: none; }
  .rank-table, .rank-table tbody { display: block; }
  .rank-table tr.row { display: grid; grid-template-columns: 28px minmax(0, 1fr) auto; gap: 4px 10px;
    padding: 12px; border-bottom: 1px solid var(--line); }
  .rank-table tr.row td { display: block; padding: 0; border: 0; text-align: left; }
  .rank-table td.rank { grid-row: 1 / span 3; }
  .rank-table td.offer { grid-column: 2 / 4; }
  .rank-table td.seller { grid-column: 2; font-size: .85rem; }
  .rank-table td.value { grid-column: 3; grid-row: 2; text-align: right; }
  .rank-table td.pay { grid-column: 2; }
  .rank-table td.gap { grid-column: 3; grid-row: 3; text-align: right; }
  .rank-table td.more { grid-column: 2 / 4; }
  .rank-table .bar { display: none; }
  .rank-table tr.detail { display: block; }
  .rank-table tr.detail td { display: block; padding: 12px; }
  .thumb { width: 56px; height: 56px; }
}
@media (prefers-reduced-motion: no-preference) { .tabs button, .go, .toggle { transition: background-color .15s, color .15s; } }
"""

SCRIPT = """
(() => {
  const tabs = document.querySelectorAll('.tabs [role="tab"]');
  tabs.forEach(tab => tab.addEventListener('click', () => {
    tabs.forEach(t => { const on = t === tab; t.setAttribute('aria-selected', on); t.tabIndex = on ? 0 : -1;
      document.getElementById(t.getAttribute('aria-controls')).hidden = !on; });
  }));
  document.querySelectorAll('.toggle').forEach(btn => btn.addEventListener('click', () => {
    const row = document.getElementById(btn.getAttribute('aria-controls'));
    const open = btn.getAttribute('aria-expanded') !== 'true';
    btn.setAttribute('aria-expanded', open); row.hidden = !open;
  }));
  document.querySelectorAll('table').forEach(table => {
    table.querySelectorAll('.sort').forEach(btn => btn.addEventListener('click', () => {
      const col = +btn.dataset.col, dir = btn.dataset.dir === 'asc' ? 'desc' : 'asc';
      table.querySelectorAll('.sort').forEach(b => delete b.dataset.dir); btn.dataset.dir = dir;
      const body = table.tBodies[0];
      const pairs = [...body.querySelectorAll('tr.row')].map(r => [r, r.nextElementSibling]);
      const key = r => r.cells[col].dataset.v ?? r.cells[col].textContent;
      pairs.sort(([a], [b]) => { const x = key(a), y = key(b), nx = parseFloat(x), ny = parseFloat(y);
        const c = !isNaN(nx) && !isNaN(ny) ? nx - ny : x.localeCompare(y); return dir === 'asc' ? c : -c; });
      pairs.forEach(([r, d]) => { body.appendChild(r); if (d && d.classList.contains('detail')) body.appendChild(d); });
    }));
  });
  const photo = id => document.getElementById('photo-' + id);
  const empty = img => { const box = img.parentElement; img.remove(); box.classList.add('empty'); box.removeAttribute('data-zoom'); };
  document.querySelectorAll('img[data-ref]').forEach(img => {
    const source = photo(img.dataset.ref);
    if (!source) return empty(img);
    img.src = source.src; img.addEventListener('error', () => empty(img));
  });
  const dialog = document.getElementById('zoom');
  document.addEventListener('click', e => {
    const box = e.target.closest('[data-zoom]');
    const source = box && photo(box.dataset.zoom);
    if (source && dialog && dialog.showModal) {
      const img = dialog.querySelector('img') || dialog.appendChild(Object.assign(document.createElement('img'), {alt: ''}));
      img.src = source.src; dialog.showModal(); }
  });
  if (dialog) dialog.addEventListener('click', e => { if (e.target === dialog || e.target.closest('button')) dialog.close(); });
  const input = document.getElementById('offer-filter');
  if (input) input.addEventListener('input', () => {
    const q = input.value.trim().toLowerCase();
    document.querySelectorAll('tbody tr[data-search]').forEach(r => {
      const hide = q && !r.dataset.search.includes(q); r.hidden = hide;
      const d = r.nextElementSibling;
      if (hide && d && d.classList.contains('detail')) { d.hidden = true;
        const b = r.querySelector('.toggle'); if (b) b.setAttribute('aria-expanded', 'false'); }
    });
  });
})();
"""


def render(data: dict, metrics: list[str], lang: str, title: str | None, notes: list[str],
           base: Path | None = None) -> str:
    base = base or Path.cwd()
    PHOTOS.clear()
    ledger.require_rankable(data)
    t = LABELS[lang]
    scope = data.get("scope", {})
    fmt = Formatter(lang, str(scope.get("currency", "")))
    ranked, partial = pick_metrics(data, metrics)
    entries = {entry["id"]: entry for entry in data["entries"]}
    confirmed = [entry for entry in data["entries"] if entry["status"] == "confirmed"]
    product = title or scope.get("product") or (confirmed[0].get("title") if confirmed else "")
    page_title = str(product)[:60]
    checked = sorted({str(e.get("checked_at")) for e in confirmed if e.get("checked_at")})
    checked_text = checked[-1] if len(checked) == 1 else (f"{checked[0]} – {checked[-1]}" if checked else "")
    market = " · ".join(str(scope[k]) for k in ("country", "currency", "destination") if scope.get(k))
    conditions = sorted(ledger.allowed_conditions(data))
    cond_text = ", ".join(CONDITION_TEXT[lang].get(c, c) for c in conditions) or t["none_cond"]

    lead_metric, lead_rows, lead_unit = ranked[0]
    tab_buttons, panels = [], []
    for index, (metric, rows, unit) in enumerate(ranked):
        on = index == 0
        tab_buttons.append(
            f'<button type="button" role="tab" id="tab-{metric}" aria-controls="panel-{metric}" '
            f'aria-selected="{"true" if on else "false"}" tabindex="{0 if on else -1}">{esc(t["metric"][metric])}</button>')
        table = ranking_table(metric, rows, unit, entries, data, fmt, t, base)
        table = table.replace('<table class="rank-table">', '<table class="rank-table"><colgroup>'
                              '<col class="c-rank"><col class="c-offer"><col class="c-seller"><col class="c-value">'
                              '<col class="c-pay"><col class="c-gap"><col class="c-more"></colgroup>', 1)
        panels.append(
            f'<div role="tabpanel" id="panel-{metric}" aria-labelledby="tab-{metric}"{"" if on else " hidden"}>'
            f'{table}</div>')

    unconfirmed = [e for e in data["entries"] if e["status"] in {"unconfirmed", "inaccessible"}]
    rejected = [e for e in data["entries"] if e["status"] == "rejected — evidence"]
    count = ledger.counts(data)
    blocked = [s for s in data["sources"] if s["status"] == "blocked"]
    promos = sum(1 for e in confirmed if ledger.promo_counted(e, data))
    stats = {
        "discovered": count["discovered"], "confirmed": count["confirmed"], "promos": promos,
        "sources_done": count["sources_done"], "blocked": len(blocked),
        "families": count["families"], "rounds": len(data["saturation"]),
    }
    stat_html = "".join(f"<div><dt>{esc(t['counts'][k])}</dt><dd>{v}</dd></div>" for k, v in stats.items())
    method_items = [t["conditions_note"].format(kinds=cond_text)]
    for metric, missing in partial:
        method_items.append(f"{t['not_ranked']}: {t['metric'][metric]}, {t['missing_for']} {', '.join(missing)}")
    for metric, groups in sorted(data.get("_unit_excluded", {}).items()):
        if metric not in {m for m, _, _ in ranked}:
            continue
        for unit, ids in sorted(groups.items()):
            method_items.append(t["unit_group"].format(metric=t["metric"][metric], unit=unit) + ": " + ", ".join(ids))
    if blocked:
        method_items.append(t["blocked_sources"] + ": " + "; ".join(
            f"{s['name']} ({s.get('reason', '')})" for s in blocked))
    method_items += notes
    method_list = "".join(f"<li>{esc(item)}</li>" for item in method_items)
    quick = ""

    filter_box = (f'<label class="filter" for="offer-filter">{esc(t["filter"])}'
                  f'<input id="offer-filter" type="search" placeholder="{esc(t["filter_ph"])}"></label>')

    return f'''<title>{esc(page_title)}</title>
<meta name="claude:viewport-fit-sides" content="cover">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Archivo:wdth,wght@62..125,500..800&family=IBM+Plex+Mono:wght@400;600&family=IBM+Plex+Sans:wght@400;500;600&display=swap">
<style>{STYLE}</style>
<main class="page" lang="{t["lang"]}">
  <header>
    <p class="eyebrow">{esc(t["eyebrow"])}</p>
    <h1>{esc(product)}</h1>
    <p class="meta"><span>{esc(t["checked"])}: {esc(checked_text)}</span><span>{esc(t["market"])}: {esc(market)}</span><span>{esc(t["conditions"])}: {esc(cond_text)}</span></p>
    {quick}
  </header>
  {hero(lead_metric, lead_rows, lead_unit, entries, data, fmt, t, base)}
  <section class="block" aria-labelledby="rank-h">
    <div class="block-head">
      <div><h2 id="rank-h">{esc(t["ranking"])}</h2><p class="muted">{esc(t["ranking_hint"])}</p></div>
      {filter_box}
    </div>
    <div class="tabs" role="tablist">{"".join(tab_buttons)}</div>
    {"".join(panels)}
  </section>
  <section class="block" aria-labelledby="unc-h">
    <div><h2 id="unc-h">{esc(t["unconfirmed"])} <span class="muted num">({len(unconfirmed)})</span></h2>
    <p class="muted">{esc(t["unconfirmed_hint"])}</p></div>
    {other_table(unconfirmed, data, fmt, t, rejected=False, base=base)}
  </section>
  <details class="fold">
    <summary>{esc(t["rejected"])} <span class="muted num">({len(rejected)})</span></summary>
    {other_table(rejected, data, fmt, t, rejected=True, base=base)}
  </details>
  <section class="block method" aria-labelledby="method-h">
    <h2 id="method-h">{esc(t["method"])}</h2>
    <dl class="stats">{stat_html}</dl>
    {f"<ul>{method_list}</ul>" if method_list else ""}
  </section>
</main>
{photo_store()}
<dialog class="zoom" id="zoom" aria-label="{esc(t["zoom"])}"><button type="button">{esc(t["close"])}</button></dialog>
<script>{SCRIPT}</script>
'''


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("path", type=Path, help="audited ledger JSON")
    parser.add_argument("out", type=Path, help="HTML file to write")
    parser.add_argument("--metric", action="append", choices=ledger.METRICS, default=[],
                        help="metric to rank; repeatable; the first one is the headline")
    parser.add_argument("--lang", choices=sorted(LABELS), default="en", help="page language")
    parser.add_argument("--title", help="product name for the page; default scope.product")
    parser.add_argument("--note", action="append", default=[], help="line for the method section; repeatable")
    args = parser.parse_args()
    data = ledger.load_resolved(args.path)
    page = render(data, args.metric, args.lang, args.title, args.note, args.path.resolve().parent)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(page, encoding="utf-8")
    print(args.out)


if __name__ == "__main__":
    main()
