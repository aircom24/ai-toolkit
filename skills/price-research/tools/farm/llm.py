"""The analyst's small model: judges Google cards in one call, for any product.

Runs Claude Code headless (`claude -p --model haiku`) on the user's own account, so no API key is needed.
One call per search: for every card it answers whether the offer is the product searched for, and reads the
pack count and size from the card title; it also names the unit to compare in (kg, l, pieces or whole item).
Figures stated on the shop's page still win over the model's reading of a card title.

When the CLI is missing or the answer cannot be read, callers fall back to the rule-based filters.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

MODEL = "haiku"
MAX_CARDS = 80
SYSTEM = ("Jesteś analitykiem cen w polskich sklepach internetowych. Odpowiadasz wyłącznie poprawnym JSON-em, "
          "bez komentarzy i bez bloków kodu.")
PROMPT = """Klient szuka: "{phrase}".
Poniżej karty ofert z Google Shopping (numer, tytuł, cena). Dla każdej oceń, czy to produkt, którego szuka klient.

Najpierw wypisz cechy, które klient podał we frazie (rodzaj lub odmiana, np. WPI czyli izolat albo WPC czyli
koncentrat; marka; model; kolor; smak lub zapach; rozmiar lub pojemność; forma, np. sztyft albo spray; przeznaczenie,
np. dla kota). Każda podana cecha MUSI się zgadzać: "WPI" to tylko izolat, a nie koncentrat WPC ani mieszanka
koncentratu z izolatem; "biały" to tylko biały kolor; "225/45 R17" to tylko ten rozmiar. Gdy z tytułu nie widać,
czy podana cecha się zgadza, odrzuć ofertę i napisz to w why.

W cechach, których klient NIE podał, bądź wyrozumiały. Pasują: synonimy (dezodorant i antyperspirant, białko
i odżywka białkowa), inne zapachy, smaki, kolory i rozmiary tej samej rzeczy, wielopaki i zestawy kilku sztuk tego
samego produktu.
Odrzuć też: inny rodzaj produktu, akcesoria, części, próbki, zestawy z innymi produktami, usługi.

Ustal profil produktu: we wszystkich miarach, w jakich ten produkt jest podawany na kartach, bo jeden produkt ma
często kilka naraz (saszetki karmy: sztuki i gramy; kapsułki do prania: sztuki i prania; napoje: butelki i litry).
Miary: "kg" (waga), "l" (objętość), "pran" (liczba prań), "szt" (sztuki w opakowaniu), "item" (jedna rzecz bez
ilości: zegarek, telefon, buty). Ułóż je od najlepszej do porównania cen: pierwsza ma dawać uczciwą cenę za tę samą
ilość produktu. Gdy sztuki różnią się wielkością (saszetki 50 g i 85 g, butelki 0,5 l i 1,5 l), waga lub objętość
idzie przed sztukami. Sztuki idą pierwsze tylko wtedy, gdy liczy się liczba rzeczy, a nie ich wielkość (rolki,
tabletki, opony, baterie).

Dla każdej karty: packs = liczba identycznych sztuk w zestawie (6 x 50 ml -> 6, 80x85g -> 80, pojedynczy -> 1);
size = ilość w jednej sztuce; unit = g, kg, ml, l, pran albo szt ("52 szt." bez gramatury -> packs 52, size null,
unit null). Gdy z tytułu nie da się czegoś odczytać, wpisz null; nie zgaduj.
{extra}
Odpowiedz JSON-em:
{{"required": ["cechy podane przez klienta, np. WPI", "biały"], "metrics": ["kg", "szt"],
"why": "krótko po polsku, dlaczego ta kolejność",
"offers": [{{"i": 1, "ok": true, "why": "krótko po polsku", "packs": 1, "size": 50, "unit": "ml"}}]}}

Karty:
{cards}"""


class ModelUnavailable(RuntimeError):
    pass


def available() -> bool:
    return shutil.which("claude") is not None


def ask_json(prompt: str, timeout: float = 120, model: str = MODEL, read_dir: str | None = None,
             system: str = "") -> tuple[dict, int, float]:
    """(parsed JSON answer, tokens used, cost in USD) of one headless model call (Haiku unless told otherwise).
    With `read_dir` the model may use the Read tool on that one folder only (to look at pictures saved there)."""
    if not available():
        raise ModelUnavailable("Claude Code CLI not found")
    command = ["claude", "-p", "--model", model, "--output-format", "json", "--system-prompt", system or SYSTEM]
    if read_dir:
        command += ["--allowedTools", "Read", "--add-dir", read_dir]
    try:
        done = subprocess.run(command, input=prompt, capture_output=True, text=True, timeout=timeout,
                              cwd=read_dir or None)
    except subprocess.TimeoutExpired as error:
        raise ModelUnavailable("the model did not answer in time") from error
    try:
        envelope = json.loads(done.stdout)
    except json.JSONDecodeError as error:
        raise ModelUnavailable(f"unreadable CLI output: {done.stdout[:200]} {done.stderr[:200]}") from error
    if envelope.get("is_error"):
        raise ModelUnavailable(str(envelope.get("result", "model error"))[:200])
    text = str(envelope.get("result", "")).strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    start, end = text.find("{"), text.rfind("}")
    try:
        answer = json.loads(text[start:end + 1])
    except (json.JSONDecodeError, ValueError) as error:
        raise ModelUnavailable(f"the model did not answer in JSON: {text[:200]}") from error
    usage = envelope.get("usage") or {}
    tokens = sum(int(usage.get(k) or 0) for k in ("input_tokens", "cache_creation_input_tokens",
                                                   "cache_read_input_tokens", "output_tokens"))
    return answer, tokens, float(envelope.get("total_cost_usd") or 0)


BRIEF_NOTE = """
Klient ma też dodatkowe wymagania, które sprawdzi później Czytelnik na stronach sklepów:
{checks}
Na kartach odrzuć tylko oferty, których tytuł wyraźnie przeczy tym wymaganiom (np. „wegańskie”, gdy klient chce
wyłącznie białka serwatkowego); w why napisz, któremu. Gdy z tytułu nie widać, czy wymaganie jest spełnione,
przepuść ofertę (ok: true): nie odrzucaj z braku informacji.
"""


def brief_note(brief: dict | None) -> str:
    """The brief's checks for the card prompt; empty without a brief."""
    if not brief or not brief.get("checks"):
        return ""
    return BRIEF_NOTE.format(checks="\n".join(f"- {c['name']}: {c['what']}" for c in brief["checks"]))


def judge_cards(phrase: str, cards: list[dict], brief: dict | None = None) -> tuple[dict, int, float]:
    """Verdict per card index (1-based, in the order given) plus the product profile. Every card is judged: batches
    of MAX_CARDS go to the model in parallel, and the profile comes from the first batch (Google's best matches)."""
    from concurrent.futures import ThreadPoolExecutor
    batches = [cards[start:start + MAX_CARDS] for start in range(0, len(cards), MAX_CARDS)] or [[]]

    def ask(batch: list[dict]) -> tuple[dict, int, float]:
        lines = "\n".join(f"{i}. {c['title'][:150]} | {c.get('price') or 'brak ceny'}" for i, c in enumerate(batch, 1))
        return ask_json(PROMPT.format(phrase=phrase, cards=lines, extra=brief_note(brief)))

    with ThreadPoolExecutor(max_workers=len(batches)) as pool:
        answers = list(pool.map(ask, batches))
    offers, tokens, cost = {}, 0, 0.0
    for number, (reply, used, paid) in enumerate(answers):
        tokens, cost = tokens + used, cost + paid
        for item in reply.get("offers") or []:
            try:
                index = int(item["i"])
            except (KeyError, TypeError, ValueError):
                continue
            if 1 <= index <= len(batches[number]):
                offers[number * MAX_CARDS + index] = item
    answer, listed = answers[0][0], cards
    metrics = profile_metrics(answer)
    return {"unit": metrics[0] if metrics else "", "metrics": metrics, "metrics_why": str(answer.get("why") or ""),
            "offers": offers, "judged": len(listed)}, tokens, cost


METRIC_NAMES = ("kg", "l", "pran", "szt", "item")


def profile_metrics(answer: dict) -> list[str]:
    """The product profile's metrics, best first, from the model's answer; the older one-unit answer still works."""
    raw = answer.get("metrics")
    if not isinstance(raw, list):
        raw = [answer.get("unit")]
    metrics = []
    for item in raw:
        name = {"g": "kg", "ml": "l", "prania": "pran", "prań": "pran", "pcs": "szt"}.get(
            str(item or "").lower().strip(), str(item or "").lower().strip())
        if name in METRIC_NAMES and name not in metrics:
            metrics.append(name)
    return ["item"] if "item" in metrics[:1] else [m for m in metrics if m != "item"]


REVIEW_PROMPT = """Klient wybiera produkt: "{phrase}". Dla każdego modelu poniżej masz wyniki wyszukiwania (tytuł i fragment)
z testów, forów, recenzji i opinii. Oceń każdy model na podstawie tylko tych fragmentów.

Zasady: liczą się wyniki testów (np. ADAC, Auto Bild, testy redakcji), opinie użytkowników i wątki na forach. Strony
sklepu bez treści o jakości ("Brak opinii", sam opis producenta, reklama) nie są dowodem. Gdy fragmenty nie mówią nic
o jakości, wpisz score null. Nie zgaduj z marki.

Odpowiedz JSON-em:
{{"models": [{{"model": "nazwa jak niżej", "score": 1-5 albo null, "verdict": "jedno zdanie po polsku",
"evidence": "test" | "fora" | "opinie" | "brak", "sources": [numery wyników, które to potwierdzają]}}]}}

{models}"""


def judge_reviews(phrase: str, models: dict[str, list[dict]]) -> tuple[dict, int, float]:
    """Verdict per model from web results about tests, forums and reviews: {model: {score, verdict, evidence, sources}}."""
    blocks = []
    for model, results in models.items():
        lines = "\n".join(f"  {i}. {r['title'][:120]} | {r['snippet'][:260]}" for i, r in enumerate(results, 1))
        blocks.append(f"MODEL: {model}\n{lines or '  (brak wyników)'}")
    answer, tokens, cost = ask_json(REVIEW_PROMPT.format(phrase=phrase, models="\n\n".join(blocks)))
    verdicts = {}
    for item in answer.get("models") or []:
        name = str(item.get("model") or "").strip().lower()
        if name not in models:
            continue
        results = models[name]
        score = item.get("score")
        try:
            score = round(float(score), 1) if score is not None else None
        except (TypeError, ValueError):
            score = None
        urls = []
        for number in item.get("sources") or []:
            try:
                urls.append(results[int(number) - 1]["url"])
            except (ValueError, IndexError, TypeError):
                continue
        verdicts[name] = {"score": score, "verdict": str(item.get("verdict") or "")[:200],
                          "evidence": str(item.get("evidence") or "brak"), "sources": urls[:3]}
    return verdicts, tokens, cost


READ_PROMPT = """Zlecenie: {goal}

Pola do znalezienia:
{fields}

Zasady:
{rules}

Każda strona ma numer, tytuł i cenę z karty Google oraz wycinki tekstu strony (oddzielone „…”). Szukaj tylko
w tych wycinkach.

Odpowiedz JSON-em:
{{"pages": [{{"i": 1, "fields": {{"nazwa pola": {{"value": "wartość albo null", "quote": "dosłowny cytat"}}}},
"why": "krótko po polsku, co znalazłeś albo czego brakuje"}}]}}

Strony:
{pages}"""


def read_pages(task: dict, pages: list[dict]) -> tuple[dict[int, dict], int, float]:
    """The reader's answer per page index (1-based): {fields: {name: {value, quote}}, why}. One call for all pages.
    Each page is {card_title, card_price, excerpt}; the caller checks every quote against the excerpt."""
    fields = "\n".join(f"- {f['name']}: {f['what']}" for f in task.get("fields") or [])
    rules = "\n".join(f"- {r}" for r in task.get("rules") or [])
    blocks = []
    for i, p in enumerate(pages, 1):
        price = f"{p['card_price']:.2f} zł".replace(".", ",") if p.get("card_price") else "brak"
        blocks.append(f"STRONA {i}: {str(p.get('card_title') or '')[:150]} | cena na karcie Google: {price}\n"
                      f"{p.get('excerpt') or '(pusta strona)'}")
    answer, tokens, cost = ask_json(READ_PROMPT.format(goal=task.get("goal", ""), fields=fields, rules=rules,
                                                       pages="\n\n".join(blocks)))
    found: dict[int, dict] = {}
    for item in answer.get("pages") or []:
        try:
            index = int(item["i"])
        except (KeyError, TypeError, ValueError):
            continue
        if 1 <= index <= len(pages) and isinstance(item.get("fields"), dict):
            found[index] = {"fields": item["fields"], "why": str(item.get("why") or "")[:200]}
    return found, tokens, cost


FLYER_SYSTEM = ("Jesteś analitykiem cen w polskich sieciach sklepów. Czytasz gazetki promocyjne z obrazków. "
                "Odpowiadasz wyłącznie poprawnym JSON-em, bez komentarzy i bez bloków kodu.")
FLYER_BATCH = 4      # flyer pages per model call
FLYER_PROMPT = """Klient szuka: "{phrase}".
Obejrzyj narzędziem Read każdy obrazek poniżej: to strony gazetek promocyjnych sieci sklepów. Na każdej znajdź
oferty produktu, którego szuka klient, i przepisz tylko to, co jest na obrazku wydrukowane.

Cechy podane we frazie muszą się zgadzać ("ananas w puszce" to nie ananas świeży; "WPC" to nie WPI). W cechach
niepodanych bądź wyrozumiały (inna marka, inny smak, inna gramatura tej samej rzeczy pasują). Gdy produkt jest
częścią promocji na całą markę lub grupę ("wszystkie produkty Nasza Spiżarnia drugi 50% taniej") i na zdjęciu
widać szukany produkt, to też jest oferta.

Dla każdej oferty:
- name: nazwa z gazetki, z marką;
- price: cena za sztukę po promocji, wydrukowana przy produkcie (liczba), albo null, gdy jej nie ma;
- regular_price: cena regularna lub "cena za 1 szt. poza promocją", jeśli wydrukowana, inaczej null;
- size, unit: ilość w jednej sztuce i jednostka (g, kg, ml, l, szt), tylko gdy wydrukowane; inaczej null;
  przy owocach i warzywach "cena za kg" daje size 1 i unit "kg";
- packs: liczba sztuk w opakowaniu (zwykle 1);
- mechanic: "N+M" (np. 2+1 gratis), "second:-P%" (drugi P% taniej), "each:N@X" (przy zakupie N szt. cena X za
  sztukę), "price:X" (cena promocyjna X bez warunku) albo "none";
- condition: warunek promocji, krótko, dosłownie z gazetki ("przy zakupie 2 szt.", "z kartą Moja Biedronka",
  "mieszaj dowolnie"), albo "";
- card: true, gdy cena wymaga karty lub aplikacji sieci;
- net: true, gdy jedyna wydrukowana cena jest netto, bez VAT (hurtownie: Selgros, Makro); gdy obok jest cena
  z VAT (brutto), wpisz ją jako price i daj net false;
- quote: dosłowny napis z gazetki, z którego wzięta jest cena lub promocja;
- ok: true, gdy to szukany produkt; false z krótkim why, gdy nie.
Nie zgaduj cen ani gramatur, których nie widać: wpisz null. Strona bez szukanego produktu ma pustą listę.
{extra}
Odpowiedz JSON-em:
{{"pages": [{{"i": 1, "offers": [{{"name": "Ananas kawałki Nasza Spiżarnia", "price": null,
"regular_price": null, "size": null, "unit": null, "packs": 1, "mechanic": "second:-50%",
"condition": "drugi tańszy produkt 50% taniej, mieszaj dowolnie", "card": false, "net": false,
"quote": "DRUGI 50% TANIEJ", "ok": true, "why": ""}}]}}]}}

Strony:
{pages}"""


def read_flyers(phrase: str, pages: list[dict], brief: dict | None = None) -> tuple[dict[int, list[dict]], int, float]:
    """({page number i: offers read from its picture}, tokens, cost) for flyer pages that carry `i`, `path`, `chain`,
    `valid_from` and `valid_to`; a few pages per model call."""
    readings, tokens, cost = {}, 0, 0.0
    for start in range(0, len(pages), FLYER_BATCH):
        batch = pages[start:start + FLYER_BATCH]
        listing = "\n".join(f"{p['i']}. {p['path']} ({p['chain']}, ważna {p['valid_from']} – {p['valid_to']})"
                             for p in batch)
        prompt = FLYER_PROMPT.format(phrase=phrase, pages=listing, extra=brief_note(brief))
        try:
            answer, used, spent = ask_json(prompt, timeout=240, read_dir=str(Path(batch[0]["path"]).parent),
                                           system=FLYER_SYSTEM)
        except ModelUnavailable:
            continue  # one unreadable batch leaves the other pages
        tokens += used
        cost += spent
        wanted = {p["i"] for p in batch}
        for page in answer.get("pages") or []:
            try:
                index = int(page.get("i"))
            except (TypeError, ValueError):
                continue
            if index in wanted:
                readings[index] = [o for o in page.get("offers") or [] if isinstance(o, dict)]
    return readings, tokens, cost


ADVISOR_MODEL = "sonnet"   # the one call that needs judgement, not extraction
ADVICE_PROMPT = """Klient szuka: "{phrase}". Jesteś rzetelnym doradcą zakupowym. Poniżej oferty już sprawdzone przez farmę:
cena w sklepie, cena za jednostkę ({unit}), dostawa, ocena kupujących (gwiazdki i liczba opinii) oraz, jeśli są, wynik
z testów i forów.

Wskaż TRZY różne oferty, które poleciłbyś typowemu kupującemu, od najlepszej:
1. najlepszy stosunek ceny do jakości,
2. i 3. sensowne alternatywy, np. tańsza o podobnej jakości albo wyraźnie lepsza za rozsądną dopłatę.
Najlepiej trzy różne produkty; ten sam produkt w innym sklepie tylko wtedy, gdy nie ma lepszej alternatywy.

Zasady ważenia:
- Nie przepłacaj za markę, gdy różnica jakości jest mała: 4,5 przy 2000 opinii nie jest warte dwa razy wyższej ceny
  niż 4,4 przy 250 opiniach.
- Oceny przy kilku opiniach są niepewne; liczba opinii ma znaczenie. Ofert bez żadnej oceny nie polecaj, chyba że
  brakuje ocenionych.
- Testy redakcji i opinie z forów ważą więcej niż same gwiazdki.
- Gdy produkt wpływa na bezpieczeństwo (opony, foteliki, kaski), odrobinę bardziej licz się z jakością.
- Najtańsza oferta też może być najlepsza.

Odpowiedz JSON-em:
{{"picks": [{{"pick": numer oferty, "label": "2-4 słowa, np. Najlepszy wybór / Tańsza alternatywa / Wyższa półka",
"short": "jedno krótkie zdanie (do 120 znaków)", "why": "pełne uzasadnienie, 2-4 zdania po polsku: ceny, oceny, liczba
opinii, testy, dostawa i dlaczego ta zamiast pozostałych"}}]}}

Oferty:
{offers}"""


def recommend(phrase: str, unit: str, offers: list[dict]) -> tuple[dict, int, float]:
    """The advisor's three picks among priced offers, best first: {picks: [{index, label, short, why}]}."""
    lines = []
    for i, o in enumerate(offers, 1):
        stars = f"★ {o['rating']} ({o.get('reviews') or 0} opinii)" if o.get("rating") else "brak ocen"
        expert = f"; testy/fora {o['expert_score']}/5: {o.get('expert_note', '')[:120]}" if o.get("expert_score") else ""
        lines.append(f"{i}. {o['shop']} | {o['variant'][:80]} | {o['total']} zł | {o['unit_price']} {unit} | "
                     f"{o.get('delivery_note') or 'dostawa ?'} | {stars}{expert}")
    answer, tokens, cost = ask_json(ADVICE_PROMPT.format(phrase=phrase, unit=unit, offers="\n".join(lines)),
                                    model=ADVISOR_MODEL)
    picks, seen = [], set()
    for item in answer.get("picks") or []:
        try:
            index = int(item.get("pick")) - 1
        except (TypeError, ValueError, AttributeError):
            continue
        if 0 <= index < len(offers) and index not in seen:
            seen.add(index)
            picks.append({"index": index, "label": str(item.get("label") or "")[:40],
                          "short": str(item.get("short") or "")[:200], "why": str(item.get("why") or "")[:900]})
    if not picks:
        raise ModelUnavailable(f"no picks in the advisor's answer: {str(answer)[:200]}")
    return {"picks": picks[:3]}, tokens, cost
