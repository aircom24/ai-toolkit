#!/usr/bin/env python3
"""Turn measurement JSON from measure_page.py into one prioritized findings table.

Usage:
  check_metrics.py <metrics.json> [--judged judged.json] [--lang en|pl] [--json]

Reads the runs (one per width and colour scheme), applies the measured thresholds of the UI design principles
catalogue (knowledge/ui-design/ui-design-principles.md, "Measured thresholds") and merges the same problem across
widths and schemes into one finding. `--judged` adds the findings judged from screenshots and code (a JSON list of
objects with severity, principle, where, evidence, fix). The output is one Markdown table in severity order, then
the measurement table and the screenshot list. `--json` prints the merged findings instead.

The metrics file may hold the JSON object or the quoted JSON string exactly as the browser tool returned it.
Exit codes: 0 report written (with or without findings), 2 invalid input.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SEVERITIES = ("critical", "important", "minor")
# Thresholds from the catalogue's "Measured thresholds" table; the catalogue gives the reasoning.
OPENING_IMPORTANT = 0.4       # opening block above 40 % of the first screen pushes the answer down
OPENING_CRITICAL = 0.8        # above 80 % the first screen shows almost nothing else
ROW_SPREAD = 1.6              # tallest row more than 1.6 x the median: rows grow with content
ROW_MEDIAN_MAX = 120          # px; above this a row no longer reads as one line of a list
MAX_COLUMNS = 7               # columns a person can scan in one table
WEIGHT_IMPORTANT = 5_000_000  # bytes; slow on mobile connections
WEIGHT_CRITICAL = 15_000_000  # bytes; near the 16 MB artifact limit and very slow to open
PHONE_MAX_WIDTH = 480         # widths up to this are judged as phones
DUPLICATES_MATTER = 500_000   # bytes; below this, duplicated embedded assets cost little

TEXT = {
    "en": {
        "R1": ("page scrolls sideways by {px}", "0 px",
               "Find the element wider than the screen; give grid and flex children min-width: 0, put wide tables in "
               "their own overflow-x: auto container, restructure the layout below 640 px."),
        "H3": ("opening block {el} {height} px = {pct} % of the first screen", "≤ 40 %",
               "Size the opening block by content: the answer, one primary number and one action; move long facts "
               "behind a disclosure."),
        "D3": ("{el}: row height median {median} px, tallest {tallest} px", "median ≤ 120 px, tallest ≤ 1.6 × median",
               "Move long text out of cells into an expandable detail row; fixed column widths "
               "(table-layout: fixed); titles clamped to two lines."),
        "D4": ("{el}: {columns} columns", "≤ 7", "Keep five to seven columns; move secondary fields to the detail row."),
        "L1": ("{el}: {width} px wide outside a scroll container", "table in its own overflow-x container",
               "Give the table fixed column widths and its own scroll container so it cannot widen the page."),
        "R5": ("{count} targets under 32 px, e.g. {el} {w}×{h} px", "≥ 32 px",
               "Make tap targets at least 32 px (44 px for primary actions) with padding or min-height."),
        "T5": ("{count} text elements under 12 px, e.g. {el} at {size} px", "≥ 12 px",
               "Raise visible text to at least 12 px; use colour or weight, not size, for de-emphasis."),
        "C4": ("{count} text elements below the minimum, e.g. {el} {ratio}:1", "≥ 4.5:1 (3:1 large text)",
               "Darken the text or lighten the background to 4.5:1 (3:1 for large text), in both themes."),
        "C2": ("background {bg} in both schemes", "designed dark theme or a recorded single-theme decision",
               "Give every colour token a dark value under prefers-color-scheme: dark and [data-theme=dark], or "
               "record that the design is deliberately single-theme."),
        "M2": ("{count} content images under 48 px (smallest {min} px)", "≥ 48 px",
               "Show content thumbnails at 56-72 px and the lead image at 150-200 px; open full size on click."),
        "M1": ("{count} broken images", "0", "Fix the image sources or show a neutral placeholder box."),
        "M4": ("{size}, {dupes} duplicate embedded assets", "≤ 5 MB, no duplicates",
               "Resize images before embedding, embed each asset once and reference it, drop unused assets."),
        "I3": ("{alt} images without alt, {unnamed} unnamed controls, {inputs} unlabelled inputs", "0",
               "Give every image alt text, every button and link an accessible name, every input a label."),
        "W4": ("no <title>", "a short name", "Add a <title> that names the page in two to four words."),
        "page": "page", "both": "light and dark",
        "findings": "Findings", "none": "No finding.",
        "head": "| # | Severity | Principle | Where | Evidence | Threshold | Fix |",
        "source_m": "measured", "source_j": "judged",
        "runs": "Measurements", "shots": "Screenshots",
        "run_head": "| Width | Scheme | Sideways scroll | Opening block | Rows (median/max) | Columns | Small targets | "
                    "Small text | Low contrast | Images < 48 px |",
        "sev": {"critical": "critical", "important": "important", "minor": "minor"},
    },
    "pl": {
        "R1": ("strona przewija się w bok o {px}", "0 px",
               "Znajdź element szerszy niż ekran; dzieciom siatki i flexa daj min-width: 0, szerokie tabele umieść "
               "we własnym kontenerze z overflow-x: auto, poniżej 640 px przebuduj układ."),
        "H3": ("blok otwierający {el} ma {height} px = {pct} % pierwszego ekranu", "≤ 40 %",
               "Dopasuj blok otwierający do treści: odpowiedź, jedna główna liczba, jedno działanie; długie dane "
               "schowaj pod rozwinięciem."),
        "D3": ("{el}: mediana wysokości wiersza {median} px, najwyższy {tallest} px",
               "mediana ≤ 120 px, najwyższy ≤ 1,6 × mediana",
               "Przenieś długi tekst z komórek do rozwijanego wiersza szczegółów; stałe szerokości kolumn "
               "(table-layout: fixed); tytuły ucięte do 2 linii."),
        "D4": ("{el}: {columns} kolumn", "≤ 7", "Zostaw 5–7 kolumn; pola drugorzędne przenieś do wiersza szczegółów."),
        "L1": ("{el}: {width} px szerokości poza kontenerem przewijania", "tabela we własnym kontenerze overflow-x",
               "Daj tabeli stałe szerokości kolumn i własny kontener przewijania, żeby nie poszerzała strony."),
        "R5": ("elementy do kliknięcia poniżej 32 px: {count}, np. {el} {w}×{h} px", "≥ 32 px",
               "Powiększ cele dotykowe do co najmniej 32 px (44 px dla głównych działań) przez padding lub min-height."),
        "T5": ("elementy tekstu poniżej 12 px: {count}, np. {el} {size} px", "≥ 12 px",
               "Podnieś widoczny tekst do co najmniej 12 px; mniej ważne wyróżniaj kolorem lub grubością, nie rozmiarem."),
        "C4": ("elementy tekstu poniżej minimum kontrastu: {count}, np. {el} {ratio}:1", "≥ 4,5:1 (3:1 duży tekst)",
               "Przyciemnij tekst lub rozjaśnij tło do 4,5:1 (3:1 dla dużego tekstu), w obu motywach."),
        "C2": ("tło {bg} w obu motywach", "zaprojektowany ciemny motyw albo zapisana decyzja o jednym motywie",
               "Każdej zmiennej koloru daj wartość ciemną pod prefers-color-scheme: dark i [data-theme=dark] albo "
               "zapisz, że projekt ma świadomie jeden motyw."),
        "M2": ("obrazy treści poniżej 48 px: {count} (najmniejszy {min} px)", "≥ 48 px",
               "Miniatury treści 56–72 px, obraz główny 150–200 px, pełny rozmiar po kliknięciu."),
        "M1": ("niewczytane obrazy: {count}", "0", "Popraw źródła obrazów albo pokaż neutralne pole zastępcze."),
        "M4": ("{size}, zdublowane osadzone zasoby: {dupes}", "≤ 5 MB, bez duplikatów",
               "Zmniejsz obrazy przed osadzeniem, osadź każdy zasób raz i odwołuj się do niego, usuń nieużywane."),
        "I3": ("obrazy bez alt: {alt}, kontrolki bez nazwy: {unnamed}, pola bez etykiety: {inputs}", "0",
               "Każdy obraz z tekstem alternatywnym, każdy przycisk i link z dostępną nazwą, każde pole z etykietą."),
        "W4": ("brak <title>", "krótka nazwa", "Dodaj <title>, który nazywa stronę w 2–4 słowach."),
        "page": "strona", "both": "jasny i ciemny",
        "findings": "Problemy", "none": "Brak problemów.",
        "head": "| # | Priorytet | Zasada | Gdzie | Dowód | Próg | Poprawka |",
        "source_m": "pomiar", "source_j": "ocena",
        "runs": "Pomiary", "shots": "Zrzuty ekranu",
        "run_head": "| Szerokość | Motyw | Przewijanie w bok | Blok otwierający | Wiersze (mediana/maks.) | Kolumny | "
                    "Małe cele | Mały tekst | Słaby kontrast | Obrazy < 48 px |",
        "sev": {"critical": "krytyczny", "important": "ważny", "minor": "drobny"},
    },
}


def raw_findings(data: dict) -> list[dict]:
    """One raw finding per run and problem: rule, severity, element, width, scheme and the values to format."""
    runs = data.get("runs")
    if not isinstance(runs, list) or not runs:
        raise ValueError("metrics JSON has no runs")
    out = []

    def add(rule, severity, run, element="", **values):
        out.append({"rule": rule, "severity": severity, "element": element, "width": run.get("width"),
                    "scheme": run.get("scheme"), "values": values})

    for run in runs:
        phone = (run.get("width") or 0) <= PHONE_MAX_WIDTH
        overflow = run.get("overflowX") or 0
        if overflow > 0:
            add("R1", "critical" if phone else "important", run, px=f"{overflow} px")
        opening = run.get("opening") or {}
        if (opening.get("ratio") or 0) > OPENING_IMPORTANT:
            add("H3", "critical" if opening["ratio"] > OPENING_CRITICAL else "important", run, opening.get("el", ""),
                el=opening.get("el", ""), height=opening.get("height"), pct=round(opening["ratio"] * 100))
        for table in run.get("tables") or []:
            median, tallest, el = table.get("rowMedian") or 0, table.get("rowMax") or 0, table.get("el", "table")
            if median > ROW_MEDIAN_MAX or (median and tallest > ROW_SPREAD * median):
                add("D3", "important", run, el, el=el, median=median, tallest=tallest)
            if (table.get("columns") or 0) > MAX_COLUMNS:
                add("D4", "important", run, el, el=el, columns=table["columns"])
            if overflow > 0 and not table.get("inScroller"):
                add("L1", "important", run, el, el=el, width=table.get("width"))
        targets = run.get("smallTargets") or {}
        if phone and targets.get("count"):
            ex = (targets.get("examples") or [{}])[0]
            add("R5", "important", run, count=targets["count"], el=ex.get("el"), w=ex.get("w"), h=ex.get("h"))
        small = run.get("smallText") or {}
        if small.get("count"):
            ex = (small.get("examples") or [{}])[0]
            add("T5", "minor", run, count=small["count"], el=ex.get("el"), size=ex.get("size"))
        contrast = run.get("lowContrast") or {}
        if contrast.get("count"):
            ex = (contrast.get("examples") or [{}])[0]
            add("C4", "important", run, count=contrast["count"], el=ex.get("el"), ratio=ex.get("ratio"))
        images = run.get("images") or {}
        if images.get("under48"):
            add("M2", "minor", run, count=images["under48"], min=images.get("minSize"))
        if images.get("broken"):
            add("M1", "important", run, count=images["broken"])
        missing = (images.get("noAlt") or 0) + (run.get("unnamedCount") or 0) + (run.get("unlabelledCount") or 0)
        if missing:
            add("I3", "important", run, alt=images.get("noAlt") or 0, unnamed=run.get("unnamedCount") or 0,
                inputs=run.get("unlabelledCount") or 0)
        weight = run.get("weight") or {}
        total = (weight.get("html") or 0) + (weight.get("resources") or 0)
        # Duplicates matter only once they add real weight; on a small page they are noise.
        if total > WEIGHT_IMPORTANT or (weight.get("duplicateDataUris") and total > DUPLICATES_MATTER):
            severity = "critical" if total > WEIGHT_CRITICAL else ("important" if total > WEIGHT_IMPORTANT else "minor")
            size = f"{total / 1_000_000:.1f} MB" if total >= 1_000_000 else f"{max(1, round(total / 1000))} KB"
            add("M4", severity, run, "page", size=size, dupes=weight.get("duplicateDataUris") or 0)
        if not run.get("title"):
            add("W4", "critical", run, "page")
    by_width: dict = {}
    for run in runs:
        by_width.setdefault(run.get("width"), {})[run.get("scheme")] = run
    for width, schemes in by_width.items():
        if "light" in schemes and "dark" in schemes and schemes["light"].get("background") == schemes["dark"].get("background"):
            add("C2", "minor", {"width": width, "scheme": "light+dark"}, "page", bg=schemes["light"].get("background"))
    return out


def merge(raw: list[dict]) -> list[dict]:
    """One finding per rule and element: the most severe instance supplies the evidence; widths are listed."""
    groups: dict[tuple, list[dict]] = {}
    for item in raw:
        groups.setdefault((item["rule"], item["element"] if item["rule"] not in {"R5", "T5", "C4", "M2", "I3"} else ""),
                          []).append(item)
    merged = []
    for (rule, element), items in groups.items():
        # Most severe first; on a tie the narrowest width, where layout problems hurt most.
        worst = min(items, key=lambda i: (SEVERITIES.index(i["severity"]), i["width"] or 0))
        widths = sorted({i["width"] for i in items if isinstance(i["width"], int)})
        schemes = sorted({s for i in items for s in str(i["scheme"]).split("+")})
        values = dict(worst["values"])
        if rule == "R1":  # sideways scroll differs per width; show each
            per_width = {i["width"]: i["values"]["px"] for i in items}
            values["px"] = ", ".join(f"{px} ({w} px)" for w, px in sorted(per_width.items()))
        merged.append({"source": "measured", "severity": worst["severity"], "principle": rule, "element": element,
                       "widths": widths, "schemes": schemes, "values": values})
    return merged


def check(data: dict) -> list[dict]:
    return sort(merge(raw_findings(data)))


def sort(findings: list[dict]) -> list[dict]:
    return sorted(findings, key=lambda f: (SEVERITIES.index(f["severity"]), f.get("source") != "measured",
                                           f["principle"]))


def where_text(item: dict, t: dict) -> str:
    if item.get("where"):
        return str(item["where"])
    if item.get("element") == "page":
        return t["page"]
    widths = ", ".join(f"{w} px" for w in item.get("widths", []))
    schemes = item.get("schemes", [])
    scheme = t["both"] if set(schemes) >= {"light", "dark"} else ", ".join(schemes)
    return " · ".join(part for part in (widths, scheme) if part)


def load_judged(path: Path | None) -> list[dict]:
    if path is None:
        return []
    items = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(items, list):
        raise ValueError("judged findings must be a JSON list")
    for index, item in enumerate(items, start=1):
        missing = [k for k in ("severity", "principle", "where", "evidence", "fix") if not item.get(k)]
        if missing or item.get("severity") not in SEVERITIES:
            raise ValueError(f"judged finding {index}: needs severity ({'/'.join(SEVERITIES)}), principle, where, "
                             f"evidence and fix; missing or invalid: {', '.join(missing) or 'severity'}")
        item["source"] = "judged"
    return items


def rows(findings: list[dict], lang: str) -> list[dict]:
    """Findings with their text in the report language."""
    t = TEXT[lang]
    out = []
    for item in findings:
        if item["source"] == "measured":
            evidence, threshold, fix = t[item["principle"]]
            out.append({**item, "where": where_text(item, t), "evidence": evidence.format(**item["values"]),
                        "threshold": threshold, "fix": fix})
        else:
            out.append({**item, "threshold": item.get("threshold", "—")})
    return out


def markdown(data: dict, findings: list[dict], lang: str) -> str:
    t = TEXT[lang]
    cell = lambda text: str(text).replace("|", "\\|").replace("\n", " ")  # noqa: E731
    lines = [f"## {t['findings']}", ""]
    if findings:
        lines += [t["head"], "|---|---|---|---|---|---|---|"]
        for index, item in enumerate(rows(findings, lang), start=1):
            source = t["source_m"] if item["source"] == "measured" else t["source_j"]
            lines.append(f"| {index} | {t['sev'][item['severity']]} | {item['principle']} ({source}) | "
                         f"{cell(item['where'])} | {cell(item['evidence'])} | {cell(item['threshold'])} | "
                         f"{cell(item['fix'])} |")
    else:
        lines.append(t["none"])
    lines += ["", f"## {t['runs']}", "", t["run_head"], "|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    shots = []
    for run in sorted(data["runs"], key=lambda r: (r.get("width") or 0, r.get("scheme") != "light")):
        opening = run.get("opening") or {}
        tables = run.get("tables") or []
        row_heights = ", ".join(f"{tb.get('rowMedian')}/{tb.get('rowMax')}" for tb in tables) or "—"
        lines.append(
            f"| {run.get('width')} | {run.get('scheme')} | {run.get('overflowX', 0)} px | "
            f"{opening.get('height', '—')} px ({round((opening.get('ratio') or 0) * 100)} %) | "
            f"{row_heights} | "
            f"{', '.join(str(tb.get('columns')) for tb in tables) or '—'} | "
            f"{(run.get('smallTargets') or {}).get('count', 0)} | {(run.get('smallText') or {}).get('count', 0)} | "
            f"{(run.get('lowContrast') or {}).get('count', 0)} | {(run.get('images') or {}).get('under48', 0)} |")
        shots += [s for s in (run.get("screenshot"), run.get("fullScreenshot")) if s]
    lines += ["", f"## {t['shots']}", ""] + [f"- {s}" for s in shots]
    return "\n".join(lines) + "\n"


def read_metrics(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, str):  # the browser tool returns a quoted JSON string; decode it once more
        data = json.loads(data)
    if not isinstance(data, dict):
        raise ValueError("metrics must be a JSON object")
    return data


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("metrics", type=Path)
    parser.add_argument("--judged", type=Path, help="JSON list of findings judged from screenshots and code")
    parser.add_argument("--lang", choices=sorted(TEXT), default="en")
    parser.add_argument("--json", action="store_true", help="print the merged findings as JSON")
    args = parser.parse_args()
    try:
        data = read_metrics(args.metrics)
        findings = sort(check(data) + load_judged(args.judged))
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(rows(findings, args.lang), ensure_ascii=False, indent=2))
    else:
        print(markdown(data, findings, args.lang), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
