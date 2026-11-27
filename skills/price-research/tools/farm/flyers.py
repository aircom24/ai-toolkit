"""Promotional flyers (gazetki) of Polish chains, for the flyer scout: Biedronka, Lidl, Kaufland, Aldi, Netto and more.

blix.pl collects the current flyers of most chains and finds a word on their pages (it reads the pages' text), so one
plain download of its search lists the flyer pages that mention the product, with the chain and the dates. The page
itself is a picture: the price, the pack size and the promotion's conditions ("przy zakupie 2 szt.", "z kartą Moja
Biedronka") are only printed on it, so the model reads them from the image (`llm.read_flyers`). Many flyer
promotions print no price at all ("drugi 50% taniej" on a whole brand): such an offer is a lead for the user, never a
guessed price.

Usage:
  flyers.py "ananas w puszce"       prints the flyer pages blix finds (no model call)
"""

from __future__ import annotations

import gzip
import html
import re
import sys
import tempfile
import urllib.parse
import urllib.request
import zlib
from datetime import date
from pathlib import Path

SEARCH_URL = "https://blix.pl/szukaj/?szukaj={query}"
USER_AGENT = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/131.0.0.0 Safari/537.36")
TIMEOUT = 20
MAX_PAGES = 10        # flyer pages read per search: each costs one picture for the model
PER_CHAIN = 3         # pages per chain, so one chain's many pages do not crowd the others out
ENOUGH = 6            # fewer pages for the whole phrase than this: search its first word too
IMAGE_BUCKET = 1200   # blix serves 800, 1200 and 2000 px; 1200 keeps prices and small print readable
EXPIRED = re.compile(r"nieaktualn|zakończon|archiw", re.IGNORECASE)
DATES = re.compile(r"od\s+\w+\s+(\d{1,2})\.(\d{1,2})(?:\.(\d{4}))?\s+do\s+\w+\s+(\d{1,2})\.(\d{1,2})(?:\.(\d{4}))?",
                   re.IGNORECASE)
SLIDE = re.compile(r'<div class="swiper-slide" data-url="([^"]+)".*?<div class="page-wrapper"([^>]*)>.*?'
                   r'<img src="([^"]+)" alt="([^"]*)"', re.S)


class FlyersUnavailable(RuntimeError):
    pass


def fetch_html(url: str) -> tuple[str, float]:
    """(page HTML, size in KB) of one plain download."""
    request = urllib.request.Request(url, headers={
        "User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml",
        "Accept-Language": "pl-PL,pl;q=0.9", "Accept-Encoding": "gzip, deflate"})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            raw = response.read(8 * 1024 * 1024)
            encoding = (response.headers.get("Content-Encoding") or "").lower()
            charset = response.headers.get_content_charset() or "utf-8"
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise FlyersUnavailable(str(error)[:120]) from error
    kb = len(raw) / 1024
    if encoding == "gzip":
        raw = gzip.decompress(raw)
    elif encoding == "deflate":
        raw = zlib.decompress(raw)
    return raw.decode(charset, errors="replace"), kb


def validity(alt: str, today: date) -> tuple[str, str]:
    """('2026-11-19', '2026-11-25') from 'gazetka ... od czwartku 19.11 do środy 25.11 - strona 8'; a flyer that spans
    New Year ends in the next year. Empty strings when the text names no dates."""
    match = DATES.search(alt)
    if not match:
        return "", ""
    d1, m1, y1, d2, m2, y2 = match.groups()
    start_year = int(y1) if y1 else today.year
    if not y1 and int(m1) == 12 and today.month == 1:
        start_year -= 1   # a December flyer still running in January
    try:
        start = date(start_year, int(m1), int(d1))
        end_year = int(y2) if y2 else start_year + (1 if (int(m2), int(d2)) < (int(m1), int(d1)) else 0)
        end = date(end_year, int(m2), int(d2))
    except ValueError:
        return "", ""
    return start.isoformat(), end.isoformat()


def parse_search(page: str, today: date) -> list[dict]:
    """Flyer pages from a blix search result, in blix's order, each once:
    {chain, leaflet, page, url, image, title, valid_from, valid_to, availability}. Expired flyers are left out."""
    pages, seen = [], set()
    for url, attrs, image, alt in SLIDE.findall(page):
        url = html.unescape(url)
        if url in seen:
            continue
        seen.add(url)
        data = {k: html.unescape(v) for k, v in re.findall(r'data-([a-z-]+)="([^"]*)"', attrs)}
        availability = data.get("availability-message", "")
        alt = html.unescape(alt)
        valid_from, valid_to = validity(alt, today)
        if EXPIRED.search(availability) or (valid_to and valid_to < today.isoformat()):
            continue
        image = re.sub(r"bucket=\d+", f"bucket={IMAGE_BUCKET}", html.unescape(image))
        pages.append({"chain": data.get("brand-name", ""), "leaflet": data.get("leaflet-name", ""),
                      "page": int(data.get("page-number") or 0), "url": url, "image": image,
                      "title": alt, "valid_from": valid_from, "valid_to": valid_to,
                      "availability": availability})
    return pages


def queries(phrase: str) -> list[str]:
    """The whole phrase, then its first word of four letters or more ('ananas w puszce' -> 'ananas'): blix finds a
    page by the words printed on it, and a flyer prints 'Ananas kawałki' rather than 'ananas w puszce'."""
    words = re.findall(r"[\wąćęłńóśźż]{4,}", phrase.lower())
    head = words[0] if words else ""
    return [phrase] + ([head] if head and head != phrase.lower().strip() else [])


def pick(groups: list[list[dict]], limit: int = MAX_PAGES, per_chain: int = PER_CHAIN) -> list[dict]:
    """Pages for the model: those found for the whole phrase first, at most `per_chain` per chain, `limit` in all."""
    kept, seen, chains = [], set(), {}
    for group in groups:
        for page in group:
            if len(kept) >= limit:
                return kept
            if page["url"] in seen or chains.get(page["chain"], 0) >= per_chain:
                continue
            seen.add(page["url"])
            chains[page["chain"]] = chains.get(page["chain"], 0) + 1
            kept.append(page)
    return kept


def find_pages(phrase: str, today: date | None = None, fetch=fetch_html) -> tuple[list[dict], float]:
    """(flyer pages to read, KB downloaded) for a phrase; the head word is searched only when the phrase finds few."""
    today = today or date.today()
    groups, kb = [], 0.0
    for index, query in enumerate(queries(phrase)):
        if index and sum(len(g) for g in groups) >= ENOUGH:
            break
        page, size = fetch(SEARCH_URL.format(query=urllib.parse.quote_plus(query)))
        kb += size
        groups.append(parse_search(page, today))
    return pick(groups), kb


def download(url: str, folder: Path, name: str) -> tuple[Path, float]:
    """One flyer page image into `folder`; (path, KB)."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "image/*"})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            raw = response.read(6 * 1024 * 1024)
            kind = response.headers.get_content_type()
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise FlyersUnavailable(str(error)[:120]) from error
    if not kind.startswith("image/"):
        raise FlyersUnavailable(f"not an image ({kind})")
    path = folder / f"{name}.jpg"
    path.write_bytes(raw)
    return path, len(raw) / 1024


def number(value) -> float | None:
    try:
        result = float(str(value).replace(",", ".").replace("zł", "").strip())
    except (TypeError, ValueError):
        return None
    return result if result > 0 else None


def offers(phrase: str, brief: dict | None = None, today: date | None = None, read=None, fetch=fetch_html,
           get_image=download) -> dict:
    """Everything the flyer scout reports for a phrase:
    {"pages": [...], "offers": [...], "kb", "tokens", "cost", "note"}. Each offer carries its page's chain, dates and
    link, the model's reading (name, price, regular price, size, unit, packs, mechanic, condition, card) and `priced`:
    whether a gross price and a size are printed, so the offer can be counted per kg; the others are leads."""
    if read is None:
        import llm
        read = llm.read_flyers
    pages, kb = find_pages(phrase, today, fetch)
    result = {"pages": pages, "offers": [], "kb": kb, "tokens": 0, "cost": 0.0, "note": ""}
    if not pages:
        return result
    with tempfile.TemporaryDirectory(prefix="flyers-") as folder:
        shown = []
        for index, page in enumerate(pages, 1):
            try:
                page["path"], size = get_image(page["image"], Path(folder), f"page-{index}")
            except FlyersUnavailable:
                continue
            result["kb"] += size
            page["i"] = index
            shown.append(page)
        if not shown:
            result["note"] = "nie udało się pobrać obrazów gazetek"
            return result
        readings, result["tokens"], result["cost"] = read(phrase, shown, brief)
    for page in shown:
        for found in readings.get(page["i"], []):
            if not found.get("ok"):
                continue
            price, regular = number(found.get("price")), number(found.get("regular_price"))
            size = number(found.get("size"))
            unit = str(found.get("unit") or "").lower().strip(". ") or None
            mechanic = str(found.get("mechanic") or "none").strip().lower()
            offer = {"chain": page["chain"], "name": str(found.get("name") or "").strip(),
                     "price": price, "regular_price": regular, "size": size, "unit": unit,
                     "packs": int(number(found.get("packs")) or 1), "mechanic": mechanic,
                     "condition": str(found.get("condition") or "").strip(),
                     "card": bool(found.get("card")), "net": bool(found.get("net")),
                     "quote": str(found.get("quote") or "").strip(),
                     "valid_from": page["valid_from"], "valid_to": page["valid_to"],
                     "url": page["url"], "image": page["image"], "flyer": page["title"]}
            # a net price (cash and carry) lacks VAT at a rate the flyer does not say: a lead, not a price
            offer["priced"] = bool(size and unit and (price or regular) and not offer["net"])
            result["offers"].append(offer)
    return result


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    pages, kb = find_pages(sys.argv[1])
    print(f"{len(pages)} stron gazetek · {kb:.0f} KB")
    for page in pages:
        print(f"  {page['chain']:<14} {page['valid_from']}…{page['valid_to']}  s. {page['page']:<3} {page['url']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
