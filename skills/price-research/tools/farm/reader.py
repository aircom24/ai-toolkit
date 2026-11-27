"""The reader ("Czytelnik"): finds facts in a shop page's text on the brain's order, and proves every one with a quote.

The brain writes an order (a task): a goal, the fields to find and the rules. The reader's model gets short excerpts
of each page's text, never the whole page, and answers with a value and a word-for-word quote per field. The code
then checks the model, not the other way round: a quote must really be in the excerpt the model saw, the value must
be in its quote, and a price must agree with the Google card. A field that fails a check stays empty.

The same order format serves the fallback reading (price and pack size when a page has no structured data) and,
later, verification orders such as "only whey protein, count protein per 100 g".
"""

from __future__ import annotations

import re

# What each field means, in the words the model reads; the brain picks the fields an order needs.
FIELDS = {
    "price": "cena, którą kupujący płaci teraz za ten jeden produkt w złotych (nie przekreślona stara cena, nie rata, "
             "nie cena dostawy, nie cena innego produktu z polecanych)",
    "size": "ilość w opakowaniu z jednostką, dokładnie jak na stronie, np. „2 kg”, „750 g”, „6 x 150 ml”, „52 szt.”",
}
RULES = [
    "Cytat (quote) przepisz ze strony słowo w słowo, krótki (do 120 znaków) i tak, by zawierał wartość.",
    "Gdy strona nie podaje czegoś jednoznacznie, wpisz null; nie zgaduj i nie licz sam.",
    "Gdy na stronie jest kilka wariantów (rozmiarów) w różnych cenach, wybierz ten, którego cena zgadza się z ceną "
    "z karty Google; gdy żaden się nie zgadza, wpisz null.",
]
EXCERPT_LIMIT = 4000
VERIFY_LIMIT = 6000       # a page checked against the brief: room for the ingredients and the nutrition table
WINDOW = 170
KEYWORD_WINDOW = 420
PRICE_HINT = re.compile(r"\d[\d\s]*[.,]\d{2}\s*zł|zł\s*\d", re.IGNORECASE)
SIZE_HINT = re.compile(r"\d+(?:[.,]\d+)?\s*(?:kg|g|gr|ml|l|szt|kaps|tabl)\b|\b(?:waga|gramatura|pojemno|masa netto|"
                       r"zawarto|opakowani)", re.IGNORECASE)
NUMBER = re.compile(r"\d+(?:[  ]\d{3})*(?:[.,]\d+)?")
PRICE_TOLERANCE = 0.02


YES, NO = "tak", "nie"


def order(phrase: str, need: list[str], brief: dict | None = None) -> dict:
    """The brain's order: the facts a page lacks (price, size) and, with a brief, its checks and its measure."""
    fields = [{"name": name, "kind": "fakt", "what": FIELDS[name]} for name in need if name in FIELDS]
    goals = []
    if fields:
        names = " i ".join({"price": "cenę", "size": "ilość w opakowaniu"}[f["name"]] for f in fields)
        goals.append(f"znajdź {names} (strona nie podaje ich w danych dla wyszukiwarek)")
    rules = list(RULES)
    if brief:
        for check in brief.get("checks") or []:
            fields.append({"name": check["name"], "kind": "warunek",
                           "what": f"{check['what']}. value: „{YES}”, gdy strona to potwierdza; „{NO}”, gdy strona "
                                   "temu przeczy; null, gdy strona o tym nie mówi"})
        measure = brief.get("measure")
        if measure:
            per = "100 ml" if measure["per"] == "100ml" else "100 g"
            fields.append({"name": measure["name"], "kind": "miara",
                           "what": f"{measure['what']}. value: sama liczba gramów na {per} produktu"})
        goals.append("sprawdź wymagania klienta: " + (brief.get("understood") or brief.get("text") or "")[:200])
        rules.append("Przy warunkach cytuj fragment, na którym się opierasz (zwykle skład albo opis); przy mierze "
                     "fragment tabeli wartości odżywczych z tą liczbą. Wartość na porcję to nie wartość na 100 g.")
    return {"goal": f"Dla produktu „{phrase}”: " + "; ".join(goals) + ".", "fields": fields, "rules": rules}


def excerpt(text: str, words: list[str] = (), limit: int = EXCERPT_LIMIT, keywords: list[str] = ()) -> str:
    """Windows of the page text around the brief's keywords, prices, sizes and the product's own words, merged, at most
    `limit` characters, in page order. When the limit cuts, windows around the brief's keywords are kept first. The
    model reads only this, and its quotes are checked against it."""
    text = re.sub(r"\s+", " ", text or "").strip()
    if len(text) <= limit:
        return text
    low = text.lower()
    spans: list[tuple[int, int, int]] = []          # (start, end, priority: 0 keyword, 1 price/size/name)
    for word in keywords:
        begin = 0
        for _ in range(3):
            at = low.find(word.lower(), begin)
            if len(word) < 3 or at < 0:
                break
            spans.append((max(0, at - 60), at + len(word) + KEYWORD_WINDOW, 0))
            begin = at + len(word)
    for pattern, most in ((PRICE_HINT, 8), (SIZE_HINT, 10)):
        for index, match in enumerate(pattern.finditer(text)):
            if index >= most:
                break
            spans.append((max(0, match.start() - WINDOW), match.end() + WINDOW, 1))
    for word in words:
        at = low.find(word.lower())
        if len(word) >= 4 and at >= 0:
            spans.append((max(0, at - WINDOW), at + len(word) + WINDOW, 1))
    if not spans:
        return text[:limit]
    spans.sort()
    merged = [list(spans[0])]
    for begin, end, rank in spans[1:]:
        if begin <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
            merged[-1][2] = min(merged[-1][2], rank)
        else:
            merged.append([begin, end, rank])
    chosen, used = [], 0
    for begin, end, rank in sorted(merged, key=lambda m: (m[2], m[0])):
        room = limit - used
        if room <= 40:
            break
        end = min(end, begin + room)
        chosen.append((begin, end))
        used += end - begin
    return " … ".join(text[b:e] for b, e in sorted(chosen))


def _plain(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip().lower()


def quoted(quote: str, source: str) -> bool:
    """The quote is really in the text the model saw (spaces and case do not count)."""
    q = _plain(quote).strip(" .,;:\"'„”")
    return len(q) >= 2 and q in _plain(source)


def numbers_in(text: str) -> list[float]:
    found = []
    for raw in NUMBER.findall(str(text or "")):
        try:
            found.append(float(raw.replace(" ", "").replace(" ", "").replace(",", ".")))
        except ValueError:
            continue
    return found


def as_number(value) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    found = numbers_in(value)
    return found[0] if found else None


def check_price(field: dict | None, source: str, card_price: float | None) -> tuple[float | None, str]:
    """(price, '') when the model's price is quoted from the page and agrees with the Google card; (None, why) otherwise."""
    if not isinstance(field, dict) or field.get("value") in (None, ""):
        return None, "nie znalazł ceny"
    price = as_number(field.get("value"))
    quote = str(field.get("quote") or "")
    if price is None or price <= 0:
        return None, "cena nie jest liczbą"
    if not quoted(quote, source):
        return None, "cytatu z ceną nie ma na stronie"
    if not any(abs(n - price) < 0.005 for n in numbers_in(quote)):
        return None, "ceny nie ma w cytacie"
    if card_price is None:
        return None, "nie ma ceny z karty Google do porównania"
    if abs(price - card_price) > PRICE_TOLERANCE * card_price:
        return None, f"cena {price:.2f} zł nie zgadza się z kartą Google ({card_price:.2f} zł)"
    return price, ""


def check_size(field: dict | None, source: str, size_of) -> tuple[tuple[str, str, int] | None, str]:
    """((quantity, unit, packs), '') when the size is quoted from the page and its number is in the quote."""
    if not isinstance(field, dict) or field.get("value") in (None, ""):
        return None, "nie znalazł ilości"
    quote = str(field.get("quote") or "")
    size = size_of(str(field.get("value")))
    if not size:
        return None, "ilość bez jednostki"
    if not quoted(quote, source):
        return None, "cytatu z ilością nie ma na stronie"
    if not any(abs(n - float(size[0])) < 0.0005 for n in numbers_in(quote)):
        return None, "ilości nie ma w cytacie"
    return size, ""


def resolve(page: dict, answer: dict | None, size_of) -> tuple[list[dict], dict, str]:
    """(variants, evidence, why not) for a page the extractor handed over: the reading checked field by field."""
    reading = page.get("reading") or {}
    source, need = reading.get("excerpt", ""), reading.get("need", [])
    fields = (answer or {}).get("fields") or {}
    evidence: dict[str, str] = {}
    price = reading.get("price")
    if "price" in need:
        price, why = check_price(fields.get("price"), source, reading.get("card_price"))
        if price is None:
            return [], evidence, why
        evidence["cena"] = str(fields["price"].get("quote"))
    size = tuple(reading["size"]) if reading.get("size") else None
    if "size" in need:
        size, why = check_size(fields.get("size"), source, size_of)
        if size is None:
            return [], evidence, why
        evidence["ilość"] = str(fields["size"].get("quote"))
    if price is None or size is None:
        return [], evidence, "brak ceny albo ilości"
    quantity, unit, packs = size
    title = str(page.get("title") or reading.get("card_title") or "")[:70]
    return [{"name": title, "price": f"{float(price):.2f}", "quantity": quantity, "unit": unit,
             "pack_count": packs}], evidence, ""


def verdict(page: dict, answer: dict | None, brief: dict) -> dict:
    """The brief checked on one page: {checks: {name: tak|nie|?}, failed, unknown, measure, evidence}. An answer counts
    only with its quote on the page; a measure must also be in its quote and between 0 and 100 g per 100 g."""
    source = (page.get("reading") or {}).get("excerpt", "")
    fields = (answer or {}).get("fields") or {}
    checks, evidence, failed, unknown = {}, {}, [], []
    for check in brief.get("checks") or []:
        field = fields.get(check["name"])
        value = str((field or {}).get("value") or "").strip().lower() if isinstance(field, dict) else ""
        quote = str((field or {}).get("quote") or "") if isinstance(field, dict) else ""
        if value in (YES, NO) and quoted(quote, source):
            checks[check["name"]] = value
            evidence[check["name"]] = quote[:160]
            if value == NO:
                failed.append(check["name"])
        else:
            checks[check["name"]] = "?"
            unknown.append(check["name"])
    amount = None
    measure = brief.get("measure")
    if measure:
        field = fields.get(measure["name"])
        if isinstance(field, dict):
            value, quote = as_number(field.get("value")), str(field.get("quote") or "")
            if value is not None and 0 < value <= 100 and quoted(quote, source) and \
                    any(abs(n - value) < 0.05 for n in numbers_in(quote)):
                amount = value
                evidence[measure["name"]] = quote[:160]
    return {"checks": checks, "failed": failed, "unknown": unknown, "measure": amount, "evidence": evidence,
            "why": str((answer or {}).get("why") or "")[:160]}
