#!/usr/bin/env python3
"""The user's requirements beyond the product name, as one order the farm can carry out: a brief.

Usage:
  brief.py <brief.json>     checks the brief, prints how the farm understands it and what it can and cannot verify;
                            exit 1 with the problems when the brief cannot be used

Claude Code writes the brief from the user's message (for example "odżywka białkowa, licz białko na 100 g, bez
roślinnych"), shows this summary to the user for confirmation, and starts the farm with `--brief-file`. The farm then
carries out exactly the confirmed brief: the analyst drops cards whose titles clearly contradict it, and the reader
checks every priced offer's page text against each check and reads the measure, proving each answer with a quote.

{
  "text": "the user's own words",
  "understood": "one sentence: how the farm understands them",
  "checks": [{"name": "tylko serwatka", "what": "what must be true, as the reader will check it on the page"}],
  "measure": {"name": "białko w 100 g", "what": "what to read and where", "per": "100g", "label": "białka"},
  "keywords": ["skład", "wartość odżywcza", "białko"]
}

`checks` and `measure` are each optional, but a brief needs at least one of them. A measure is an amount of something
in 100 g (or 100 ml) of the product; the ranking then compares the price per kg (or litre) of that something.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

PER = {"100g": ("kg", "g na 100 g"), "100ml": ("l", "g na 100 ml")}
MAX_CHECKS = 5


def load(path: Path | str) -> dict:
    return normalize(json.loads(Path(path).read_text(encoding="utf-8")))


def normalize(data: dict) -> dict:
    """The brief with defaults filled in; raises ValueError listing every problem."""
    problems = []
    if not isinstance(data, dict):
        raise ValueError("brief musi być obiektem JSON")
    checks = []
    for item in data.get("checks") or []:
        if not isinstance(item, dict) or not str(item.get("name") or "").strip() or not str(item.get("what") or "").strip():
            problems.append("każdy warunek (checks) potrzebuje pól name i what")
            continue
        checks.append({"name": str(item["name"]).strip()[:40], "what": str(item["what"]).strip()[:300]})
    if len(checks) > MAX_CHECKS:
        problems.append(f"najwyżej {MAX_CHECKS} warunków naraz")
    measure = data.get("measure")
    if measure:
        if not isinstance(measure, dict) or not str(measure.get("name") or "").strip() or \
                not str(measure.get("what") or "").strip():
            problems.append("miara (measure) potrzebuje pól name i what")
            measure = None
        elif measure.get("per", "100g") not in PER:
            problems.append("miara: per musi być 100g albo 100ml (zawartość czegoś w 100 g lub 100 ml produktu)")
            measure = None
        else:
            measure = {"name": str(measure["name"]).strip()[:40], "what": str(measure["what"]).strip()[:300],
                       "per": measure.get("per", "100g"),
                       "label": str(measure.get("label") or measure["name"]).strip()[:20]}
    if not checks and not measure:
        problems.append("brief potrzebuje co najmniej jednego warunku (checks) albo miary (measure)")
    if problems:
        raise ValueError("; ".join(dict.fromkeys(problems)))
    keywords = [str(k).strip() for k in data.get("keywords") or [] if str(k).strip()][:12]
    return {"text": str(data.get("text") or "").strip()[:300],
            "understood": str(data.get("understood") or "").strip()[:300],
            "checks": checks, "measure": measure, "keywords": keywords}


def unit_label(brief: dict) -> str:
    """The ranking's label when the brief has a measure: 'zł/kg białka'."""
    measure = brief.get("measure")
    if not measure:
        return ""
    return f"zł/{PER[measure['per']][0]} {measure['label']}"


def summary(brief: dict) -> str:
    """What the user confirms: how the farm understands the brief, and what it can and cannot verify."""
    lines = []
    if brief["understood"]:
        lines.append(f"Rozumiem: {brief['understood']}")
    for check in brief["checks"]:
        lines.append(f"Warunek „{check['name']}”: {check['what']}")
    measure = brief.get("measure")
    if measure:
        lines.append(f"Miara „{measure['name']}”: {measure['what']}. Ranking w {unit_label(brief)}.")
    lines.append("Jak sprawdzę: Analityk odrzuci karty, których tytuł wyraźnie przeczy wymaganiom; Czytelnik przeczyta "
                 "stronę każdej wycenionej oferty i każdą odpowiedź poprze cytatem ze strony.")
    lines.append("Czego nie sprawdzę: składu i tabel pokazanych tylko jako obrazek ani informacji, których sklep nie "
                 "podaje. Takie oferty zostaną w rankingu jako „niepotwierdzone” i nie mogą wygrać.")
    if brief["checks"]:
        lines.append("Oferta, której strona przeczy warunkowi (z cytatem), odpada.")
    if measure:
        lines.append(f"Oferty bez podanej miary trafią na koniec rankingu, w zwykłej cenie za "
                     f"{PER[measure['per']][0]}.")
    lines.append("Koszt i czas: około jednego wywołania Haiku na 4 sklepy, zwykle do minuty dłużej.")
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__.strip().splitlines()[2])
        return 2
    try:
        brief = load(argv[1])
    except (OSError, json.JSONDecodeError, ValueError) as error:
        print(f"BRIEF=invalid\n{error}")
        return 1
    print("BRIEF=ok")
    print(summary(brief))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
