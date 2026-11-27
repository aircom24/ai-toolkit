"""Tests for the drawer-organizer Gridfinity plan tool."""

from __future__ import annotations

import contextlib
import copy
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOL = HERE.parent / "tools" / "gridfinity_plan.py"
spec = importlib.util.spec_from_file_location("gridfinity_plan", TOOL)
gp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gp)

VALID = json.loads((HERE / "fixtures" / "plan_valid.json").read_text(encoding="utf-8"))


def run(argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = gp.main(argv)
    return code, out.getvalue()


class GridTest(unittest.TestCase):
    def test_capacity(self):
        cap = gp.grid_capacity(400, 450, 70)
        self.assertEqual((cap["cols"], cap["rows"], cap["max_height_units"]), (9, 10, 8))
        self.assertEqual(cap["margin_x_mm"], 22.0)

    def test_grid_command_rejects_negative(self):
        code, _ = run(["grid", "--width", "-1", "--depth", "100", "--height", "50"])
        self.assertEqual(code, gp.EXIT_BAD_INPUT)


class CheckTest(unittest.TestCase):
    def errors(self, plan):
        return gp.check_plan(plan)[0]

    def test_valid_plan(self):
        self.assertEqual(self.errors(VALID), [])

    def test_bin_outside_grid(self):
        plan = copy.deepcopy(VALID)
        plan["bins"][0]["x"] = 8
        self.assertTrue(any("outside" in e for e in self.errors(plan)))

    def test_overlap(self):
        plan = copy.deepcopy(VALID)
        plan["bins"][1]["x"] = 1
        self.assertTrue(any("overlaps" in e for e in self.errors(plan)))

    def test_bin_too_tall(self):
        plan = copy.deepcopy(VALID)
        plan["bins"][0]["h"] = 9  # 8 u is the maximum for 70 mm
        self.assertTrue(any("taller than the drawer" in e for e in self.errors(plan)))

    def test_tool_too_long_for_bin(self):
        plan = copy.deepcopy(VALID)
        plan["tools"][3]["length_mm"] = 250
        self.assertTrue(any("does not fit" in e for e in self.errors(plan)))

    def test_stack_too_high(self):
        plan = copy.deepcopy(VALID)
        plan["bins"][0]["h"] = 4  # 28 - 6 = 22 mm inside, two 22 mm screwdrivers do not fit
        self.assertTrue(any("stands 44 mm high" in e for e in self.errors(plan)))

    def test_stack_loop(self):
        plan = copy.deepcopy(VALID)
        plan["tools"][0]["stack_on"] = "t2"
        self.assertTrue(any("loop" in e for e in self.errors(plan)))

    def test_unknown_bin(self):
        plan = copy.deepcopy(VALID)
        plan["tools"][0]["bin"] = "B9"
        self.assertTrue(any("does not exist" in e for e in self.errors(plan)))

    def test_overfull_bin(self):
        plan = copy.deepcopy(VALID)
        plan["tools"].append({"id": "t5", "name": "Block", "length_mm": 75, "width_mm": 75,
                              "height_mm": 10, "bin": "B2"})
        self.assertTrue(any("of the floor" in e for e in self.errors(plan)))

    def test_tight_fits_warn(self):
        plan = copy.deepcopy(VALID)
        plan["tools"][3]["length_mm"] = 200  # 1x5 bin is 206.6 mm inside: under the grab margin
        plan["tools"][1]["height_mm"] = 27   # 22 + 27 = 49 of 50 mm inside an 8 u bin
        errors, warnings = gp.check_plan(plan)
        self.assertEqual(errors, [])
        self.assertTrue(any("hard to lift out" in w for w in warnings))
        self.assertTrue(any("headroom" in w for w in warnings))

    def test_removed_needs_reason(self):
        plan = copy.deepcopy(VALID)
        plan["removed"] = [{"name": "Hammer"}]
        self.assertTrue(any("removed" in e for e in self.errors(plan)))


class RenderTest(unittest.TestCase):
    def test_render_writes_page(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "report.html"
            code, text = run(["render", str(HERE / "fixtures" / "plan_valid.json"), "--out", str(out)])
            self.assertEqual(code, gp.EXIT_OK, text)
            page = out.read_text(encoding="utf-8")
            for part in ("<title>Workshop drawer</title>", "<svg", "Bins to print", "2×5×8u",
                         "Recognized tools", "Spirit level 60 cm", "prefers-color-scheme"):
                self.assertIn(part, page)

    def test_render_refuses_invalid_plan(self):
        plan = copy.deepcopy(VALID)
        plan["bins"][0]["h"] = 20
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "plan.json"
            src.write_text(json.dumps(plan), encoding="utf-8")
            out = Path(tmp) / "report.html"
            code, _ = run(["render", str(src), "--out", str(out)])
            self.assertEqual(code, gp.EXIT_PLAN_ERRORS)
            self.assertFalse(out.exists())

    def test_missing_file(self):
        code, _ = run(["check", "/nonexistent/plan.json"])
        self.assertEqual(code, gp.EXIT_BAD_INPUT)


class PileAndPackingTest(unittest.TestCase):
    def plan_b2(self, *tools):
        plan = copy.deepcopy(VALID)
        plan["bins"][1]["h"] = 8
        plan["tools"] = [t for t in plan["tools"] if t["bin"] != "B2"] + [
            {"id": tid, "name": tid, "length_mm": l, "width_mm": w, "height_mm": h, "bin": "B2", "stack_on": on}
            for tid, l, w, h, on in tools]
        return plan

    def test_pile_deeper_than_limit(self):
        plan = self.plan_b2(("a", 60, 60, 5, None), ("b", 60, 60, 5, "a"), ("c", 60, 60, 5, "b"), ("d", 60, 60, 5, "c"))
        errors = gp.check_plan(plan)[0]
        self.assertTrue(any("tool 4 in a pile" in e for e in errors), errors)

    def test_big_tool_on_small_one_tips(self):
        plan = self.plan_b2(("a", 30, 20, 5, None), ("b", 70, 70, 5, "a"))
        self.assertTrue(any("tip over" in e for e in gp.check_plan(plan)[0]))

    def test_tall_narrow_pile_warns(self):
        plan = self.plan_b2(("a", 30, 20, 20, None), ("b", 30, 20, 25, "a"))
        errors, warnings = gp.check_plan(plan)
        self.assertEqual(errors, [])
        self.assertTrue(any("narrow pile" in w for w in warnings))

    def test_floor_tools_must_lie_side_by_side(self):
        # 2x2 bin is 80.7 mm inside: two 50 mm squares cover 77 % of the floor but cannot lie next to each other
        plan = self.plan_b2(("a", 50, 50, 5, None), ("b", 50, 50, 5, None))
        self.assertTrue(any("side by side" in e for e in gp.check_plan(plan)[0]))

    def test_pack_turns_a_tool_to_fill_a_row(self):
        tools = [{"name": "a", "length_mm": 150, "width_mm": 110}, {"name": "b", "length_mm": 110, "width_mm": 90}]
        self.assertIsNotNone(gp.pack_floor(tools, 249, 112))

    def test_existing_bin_is_not_printed_and_may_be_empty(self):
        plan = copy.deepcopy(VALID)
        plan["bins"].append({"id": "X1", "label": "Old box", "x": 5, "y": 0, "w": 2, "d": 2, "h": 4, "existing": True})
        errors, warnings = gp.check_plan(plan)
        self.assertEqual(errors, [])
        self.assertFalse(any("X1" in w for w in warnings))
        page = gp.render(plan)
        self.assertIn("Old box (existing)", page)
        self.assertIn("<b>3</b>", page)  # bins to print stays 3

    def test_layout_lists_floor_and_piles(self):
        text = gp.layout_text(VALID)
        self.assertIn("floor", text)
        self.assertIn("on Flat screwdriver: Phillips screwdriver", text)


class Render3dTest(unittest.TestCase):
    def test_render3d_embeds_plan(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "drawer-3d.html"
            code, text = run(["render3d", str(HERE / "fixtures" / "plan_valid.json"), "--out", str(out)])
            self.assertEqual(code, gp.EXIT_OK, text)
            page = out.read_text(encoding="utf-8")
            for part in ("<title>Workshop drawer</title>", "Phillips screwdriver", '"MAX_STACK": 3', "three.min.js",
                         "OrbitControls", "prefers-color-scheme"):
                self.assertIn(part, page)
            self.assertNotIn("__PLAN__", page)
            self.assertNotIn("__CONST__", page)

    def test_render3d_draft_writes_page_with_errors(self):
        plan = copy.deepcopy(VALID)
        plan["bins"][0]["h"] = 20
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "plan.json"
            src.write_text(json.dumps(plan), encoding="utf-8")
            out = Path(tmp) / "drawer-3d.html"
            code, _ = run(["render3d", str(src), "--out", str(out)])
            self.assertEqual(code, gp.EXIT_PLAN_ERRORS)
            self.assertFalse(out.exists())
            code, text = run(["render3d", str(src), "--out", str(out), "--draft"])
            self.assertEqual(code, gp.EXIT_PLAN_ERRORS)
            self.assertTrue(out.exists())
            self.assertIn("draft", text)


if __name__ == "__main__":
    unittest.main()
