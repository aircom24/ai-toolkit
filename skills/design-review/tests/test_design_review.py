"""Tests for the design-review tools: snippet preparation and threshold checks (no browser needed)."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parent.parent / "tools"
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "report-before.html"
sys.path.insert(0, str(TOOLS))

import check_metrics  # noqa: E402
import measure_page  # noqa: E402


def run(width: int, scheme: str = "light", **overrides) -> dict:
    """One measurement run of a clean page; overrides make it fail specific thresholds."""
    base = {
        "width": width, "scheme": scheme, "screenshot": f"/tmp/shot-{width}-{scheme}.png",
        "title": "Report", "h1Count": 1, "viewport": {"w": width, "h": 900}, "overflowX": 0,
        "opening": {"el": "section.hero", "height": 300, "ratio": 0.33},
        "tables": [{"el": "table.rank", "columns": 6, "rows": 10, "rowMedian": 90, "rowMax": 96,
                    "width": 900, "inScroller": True}],
        "smallText": {"count": 0, "examples": []}, "lowContrast": {"count": 0, "examples": []},
        "smallTargets": {"count": 0, "examples": []},
        "images": {"count": 4, "under48": 0, "minSize": 72, "broken": 0, "noAlt": 0},
        "unnamedControls": [], "unnamedCount": 0, "unlabelledInputs": [], "unlabelledCount": 0,
        "weight": {"html": 200_000, "resources": 100_000, "dataUris": 4, "duplicateDataUris": 0},
        "background": "rgb(245, 246, 242)" if scheme == "light" else "rgb(18, 22, 28)",
    }
    base.update(overrides)
    return base


class CheckMetricsTest(unittest.TestCase):

    def test_clean_page_has_no_findings(self) -> None:
        data = {"runs": [run(w, s) for w in (390, 1366) for s in ("light", "dark")]}
        self.assertEqual(check_metrics.check(data), [])

    def test_flawed_page_findings_are_prioritized(self) -> None:
        bad = dict(
            overflowX=608, opening={"el": "section.hero", "height": 958, "ratio": 1.14},
            tables=[{"el": "table", "columns": 12, "rows": 4, "rowMedian": 230, "rowMax": 300, "width": 982,
                     "inScroller": False}],
            smallText={"count": 5, "examples": [{"el": "button.more", "size": 11, "text": "open"}]},
            lowContrast={"count": 2, "examples": [{"el": "p.faint", "ratio": 1.82, "need": 4.5, "text": "x"}]},
            smallTargets={"count": 4, "examples": [{"el": "button.more", "w": 42, "h": 17, "text": "open"}]},
            images={"count": 2, "under48": 2, "minSize": 40, "broken": 0, "noAlt": 0},
            weight={"html": 4402, "resources": 0, "dataUris": 2, "duplicateDataUris": 1},
            background="rgb(246, 247, 244)")
        data = {"runs": [run(390, "light", **bad), run(390, "dark", **bad)]}
        findings = check_metrics.check(data)
        by_rule = {f["principle"]: f for f in findings}
        self.assertEqual(set(by_rule), {"R1", "H3", "D3", "D4", "L1", "R5", "T5", "C4", "M2", "C2"})
        self.assertEqual(by_rule["R1"]["severity"], "critical")
        self.assertEqual(by_rule["H3"]["severity"], "critical")
        texts = {r["principle"]: r for r in check_metrics.rows(findings, "pl")}
        self.assertIn("1.82:1", texts["C4"]["evidence"])
        self.assertIn("przewija się w bok o 608 px", texts["R1"]["evidence"])
        self.assertEqual(texts["C4"]["where"], "390 px · jasny i ciemny")
        self.assertEqual(texts["R1"]["evidence"], "strona przewija się w bok o 608 px (390 px)")
        self.assertIn("elementy tekstu poniżej minimum kontrastu: 2", texts["C4"]["evidence"])
        severities = [check_metrics.SEVERITIES.index(f["severity"]) for f in findings]
        self.assertEqual(severities, sorted(severities))
        self.assertTrue(all(r["fix"] for r in texts.values()))

    def test_same_problem_at_several_widths_is_one_finding(self) -> None:
        tall = {"el": "section.hero", "height": 900, "ratio": 0.9}
        data = {"runs": [run(390, opening={**tall, "ratio": 1.1}), run(768, opening=tall),
                         run(1366, opening={**tall, "ratio": 0.5})]}
        findings = check_metrics.check(data)
        self.assertEqual(len(findings), 1)
        self.assertEqual((findings[0]["widths"], findings[0]["severity"]), ([390, 768, 1366], "critical"))
        self.assertIn("= 110 % of the first screen", check_metrics.rows(findings, "en")[0]["evidence"])

    def test_judged_findings_merge_into_one_ordered_table(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            metrics = Path(tmp) / "metrics.json"
            metrics.write_text(json.dumps({"runs": [run(1366, overflowX=20)]}), encoding="utf-8")
            judged = Path(tmp) / "judged.json"
            judged.write_text(json.dumps([
                {"severity": "critical", "principle": "S4", "where": "wiersz 2", "evidence": "warunek ukryty",
                 "fix": "chip przy cenie"},
                {"severity": "minor", "principle": "T3", "where": "tabela", "evidence": "liczby do lewej",
                 "fix": "wyrównaj do prawej"}]), encoding="utf-8")
            out = subprocess.run([sys.executable, str(TOOLS / "check_metrics.py"), str(metrics), "--judged",
                                  str(judged), "--lang", "pl"], capture_output=True, text=True, check=False)
            self.assertEqual(out.returncode, 0, out.stderr)
            lines = [line for line in out.stdout.splitlines() if line.startswith("| ") and "Priorytet" not in line]
            self.assertTrue(lines[0].startswith("| 1 | krytyczny | S4 (ocena)"), lines)
            self.assertTrue(lines[1].startswith("| 2 | ważny | R1 (pomiar)"), lines)
            self.assertTrue(lines[2].startswith("| 3 | drobny | T3 (ocena)"), lines)
            judged.write_text(json.dumps([{"severity": "huge", "principle": "X"}]), encoding="utf-8")
            out = subprocess.run([sys.executable, str(TOOLS / "check_metrics.py"), str(metrics), "--judged",
                                  str(judged)], capture_output=True, text=True, check=False)
            self.assertEqual(out.returncode, 2)

    def test_overflow_on_desktop_only_is_important(self) -> None:
        data = {"runs": [run(1366, overflowX=40)]}
        self.assertEqual([(f["principle"], f["severity"]) for f in check_metrics.check(data)],
                         [("R1", "important")])

    def test_duplicates_count_only_on_heavy_pages(self) -> None:
        heavy = {"runs": [run(1366, weight={"html": 900_000, "resources": 0, "dataUris": 6, "duplicateDataUris": 3})]}
        rows = check_metrics.rows(check_metrics.check(heavy), "pl")
        self.assertEqual([(r["principle"], r["severity"], r["evidence"]) for r in rows],
                         [("M4", "minor", "900 KB, zdublowane osadzone zasoby: 3")])

    def test_sideways_scroll_lists_each_width(self) -> None:
        data = {"runs": [run(390, overflowX=608), run(768, overflowX=230)]}
        row = check_metrics.rows(check_metrics.check(data), "en")[0]
        self.assertEqual(row["evidence"], "page scrolls sideways by 608 px (390 px), 230 px (768 px)")

    def test_weight_and_title(self) -> None:
        data = {"runs": [run(1366, title="", weight={"html": 12_000_000, "resources": 4_000_000,
                                                      "dataUris": 0, "duplicateDataUris": 0})]}
        rules = {(f["principle"], f["severity"]) for f in check_metrics.check(data)}
        self.assertIn(("M4", "critical"), rules)
        self.assertIn(("W4", "critical"), rules)

    def test_cli_markdown_json_and_quoted_input(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "metrics.json"
            data = {"runs": [run(390, overflowX=10)]}
            path.write_text(json.dumps(json.dumps(data)), encoding="utf-8")  # saved still quoted
            out = subprocess.run([sys.executable, str(TOOLS / "check_metrics.py"), str(path), "--lang", "pl"],
                                 capture_output=True, text=True, check=False)
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertIn("| 1 | krytyczny | R1 (pomiar) | 390 px · light |", out.stdout)
            self.assertIn("shot-390-light.png", out.stdout)
            out = subprocess.run([sys.executable, str(TOOLS / "check_metrics.py"), str(path), "--json"],
                                 capture_output=True, text=True, check=False)
            self.assertEqual(json.loads(out.stdout)[0]["principle"], "R1")
            path.write_text("{}", encoding="utf-8")
            out = subprocess.run([sys.executable, str(TOOLS / "check_metrics.py"), str(path)],
                                 capture_output=True, text=True, check=False)
            self.assertEqual(out.returncode, 2)


class MeasurePageTest(unittest.TestCase):

    def test_snippet_has_config_and_file_url(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = measure_page.build(str(FIXTURE), Path(tmp), [390, 1366], ["light", "dark"], 500)
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("/*CONFIG*/", text)
            config = json.loads(text.split("const CONFIG = ", 1)[1].split(";\n", 1)[0])
            self.assertEqual(config["url"], FIXTURE.resolve().as_uri())
            self.assertEqual(config["widths"], [390, 1366])
            self.assertEqual(config["outDir"], Path(tmp).resolve().as_posix())
            self.assertTrue(text.lstrip().startswith("//") and "async (page) =>" in text)

    def test_invalid_inputs_are_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            for args in (("no-such-file.html", [390], ["light"]), (str(FIXTURE), [100], ["light"]),
                         (str(FIXTURE), [390], ["sepia"])):
                with self.assertRaises(ValueError):
                    measure_page.build(args[0], Path(tmp), args[1], args[2], 500)
            self.assertEqual(measure_page.target_url("https://example.com/a"), "https://example.com/a")


if __name__ == "__main__":
    unittest.main()
