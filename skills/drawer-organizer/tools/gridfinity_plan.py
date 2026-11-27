#!/usr/bin/env python3
"""Gridfinity drawer planning: grid capacity, plan checking and the HTML report.

Usage:
  gridfinity_plan.py grid --width W --depth D --height H
  gridfinity_plan.py check plan.json [--layout]
  gridfinity_plan.py render plan.json --out report.html
  gridfinity_plan.py render3d plan.json --out drawer-3d.html

`grid` prints how many 42 mm cells fit in the drawer and the tallest bin it can hold.
`check` validates a plan (see SKILL.md for the format) and prints every error and warning.
`check --layout` also prints, bin by bin, where each tool lies on the floor and what rests on what, for the
review passes in SKILL.md.
`render` runs the same check and writes the report page only when there are no errors.
`render3d` runs the same check and writes the interactive 3D page (tools/viewer3d.html filled with the plan).

Exit codes: 0 ok, 1 the plan has errors, 2 bad input (missing file, invalid JSON, bad arguments).
Python standard library only.
"""

from __future__ import annotations

import argparse
import html
import json
import math
import sys
from pathlib import Path

EXIT_OK, EXIT_PLAN_ERRORS, EXIT_BAD_INPUT = 0, 1, 2

# Gridfinity standard (Zack Freedman's specification).
GRID_MM = 42.0           # pitch of one grid cell in X and Y
HEIGHT_UNIT_MM = 7.0     # one height unit ("u") of a bin
BIN_GAP_MM = 0.5         # a bin's outer size is n * 42 - 0.5 so neighbouring bins slide in
WALL_MM = 1.2            # typical printed wall thickness, taken off each side for the inside size
BIN_FLOOR_MM = 6.0       # base profile (about 4.75 mm) plus the floor; space a tool cannot use
STACKING_LIP_MM = 4.4    # lip on top of the bin, above its nominal 7 * u height
BASEPLATE_MM = 5.0       # standard baseplate under the bins (without magnets)
DRAWER_CLEARANCE_MM = 2.0  # room left above the lip so the drawer closes freely
MIN_BIN_UNITS = 2        # 2 u (14 mm) is the lowest bin that still has a usable inside
FILL_WARN = 0.85         # above this share of the bin floor, tools are hard to grab
GRAB_MM = 10.0           # free length along a tool's long side so a finger can lift it out
HEADROOM_MM = 3.0        # free height above the top tool so it does not rub the bin above or the drawer
MAX_STACK = 3            # tools in one pile, counting the one on the floor
SUPPORT_RATIO = 2.0      # a tool may cover at most this many times the footprint of the tool it rests on
TOWER_RATIO = 2.0        # a pile taller than this many times the narrow side of its base tool tips over
PACK_GAP_MM = 2.0        # space between tools lying side by side on a bin floor
PALETTE = ["#4e79a7", "#f28e2b", "#59a14f", "#e15759", "#76b7b2", "#edc948", "#b07aa1", "#9c755f"]


def grid_capacity(width: float, depth: float, height: float) -> dict:
    cols, rows = int(width // GRID_MM), int(depth // GRID_MM)
    usable = height - BASEPLATE_MM - STACKING_LIP_MM - DRAWER_CLEARANCE_MM
    max_u = int(usable // HEIGHT_UNIT_MM)
    return {
        "cols": cols,
        "rows": rows,
        "max_height_units": max_u,
        "margin_x_mm": round(width - cols * GRID_MM, 1),
        "margin_y_mm": round(depth - rows * GRID_MM, 1),
    }


_ORDERS = (
    lambda t: (-max(t["length_mm"], t["width_mm"]), -min(t["length_mm"], t["width_mm"])),
    lambda t: (-min(t["length_mm"], t["width_mm"]), -max(t["length_mm"], t["width_mm"])),
    lambda t: -t["length_mm"] * t["width_mm"],
)


def _rows(tools, inner_w, inner_d, along_w, order, strict=False):
    """Shelf packing: tools lie in rows; each row runs along the bin's width (along_w) or its depth."""
    run_len, cross_len = (inner_w, inner_d) if along_w else (inner_d, inner_w)
    placed, pos, row, row_size = [], 0.0, 0.0, 0.0
    for t in sorted(tools, key=order):
        a, b = max(t["length_mm"], t["width_mm"]), min(t["length_mm"], t["width_mm"])
        turns = [o for o in ((a, b), (b, a)) if o[0] <= run_len + 0.01] or [(a, b)]
        in_row = [o for o in turns if pos + o[0] <= run_len + 0.01]
        if pos > 0 and in_row:
            run, cross = in_row[0]
        else:
            if pos > 0:
                pos, row, row_size = 0.0, row + row_size + PACK_GAP_MM, 0.0
            run, cross = turns[0]
        if strict and (run > run_len + 0.01 or row + cross > cross_len + 0.01):
            return None
        x, y, w, d = (pos, row, run, cross) if along_w else (row, pos, cross, run)
        placed.append((t, x, y, w, d))
        pos += run + PACK_GAP_MM
        row_size = max(row_size, cross)
    return placed


def pack_floor(tools: list[dict], inner_w: float, inner_d: float):
    """Lays the floor tools of one bin side by side, without overlap. Returns [(tool, x, y, w, d)] or None."""
    for along_w in (inner_w >= inner_d, inner_w < inner_d):
        for order in _ORDERS:
            placed = _rows(tools, inner_w, inner_d, along_w, order, strict=True)
            if placed is not None:
                return placed
    return None


def bin_inner(b: dict) -> tuple[float, float, float]:
    w = b["w"] * GRID_MM - BIN_GAP_MM - 2 * WALL_MM
    d = b["d"] * GRID_MM - BIN_GAP_MM - 2 * WALL_MM
    h = b["h"] * HEIGHT_UNIT_MM - BIN_FLOOR_MM
    return w, d, h


def bin_outer_mm(b: dict) -> tuple[float, float, float]:
    return (b["w"] * GRID_MM - BIN_GAP_MM, b["d"] * GRID_MM - BIN_GAP_MM, b["h"] * HEIGHT_UNIT_MM)


def _positive_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _positive_num(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0


def check_plan(plan: dict) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    drawer = plan.get("drawer") or {}
    dims = [drawer.get(k) for k in ("width_mm", "depth_mm", "height_mm")]
    if not all(_positive_num(v) for v in dims):
        return ["drawer: width_mm, depth_mm and height_mm must be positive numbers"], []
    cap = grid_capacity(*dims)
    if cap["cols"] < 1 or cap["rows"] < 1:
        errors.append(f"drawer: smaller than one {GRID_MM:.0f} mm cell")
    if cap["max_height_units"] < MIN_BIN_UNITS:
        errors.append(f"drawer: {dims[2]} mm is too low for a {MIN_BIN_UNITS} u bin on a baseplate")

    bins = plan.get("bins") or []
    tools = plan.get("tools") or []
    if not bins:
        errors.append("bins: the plan has no bins")
    if not tools:
        errors.append("tools: the plan has no tools")

    bin_ids: dict[str, dict] = {}
    occupied: dict[tuple[int, int], str] = {}
    for b in bins:
        bid = b.get("id")
        if not bid or bid in bin_ids:
            errors.append(f"bin {bid!r}: missing or duplicate id")
            continue
        bin_ids[bid] = b
        if not all(_positive_int(b.get(k)) for k in ("w", "d", "h")) or not all(
            isinstance(b.get(k), int) and b.get(k) >= 0 for k in ("x", "y")
        ):
            errors.append(f"bin {bid}: x, y must be whole cells >= 0 and w, d, h whole units > 0")
            continue
        if b["x"] + b["w"] > cap["cols"] or b["y"] + b["d"] > cap["rows"]:
            errors.append(f"bin {bid}: reaches outside the {cap['cols']} x {cap['rows']} grid")
        if b["h"] > cap["max_height_units"]:
            errors.append(f"bin {bid}: {b['h']} u is taller than the drawer allows ({cap['max_height_units']} u)")
        if b["h"] < MIN_BIN_UNITS:
            errors.append(f"bin {bid}: {b['h']} u is lower than the minimum {MIN_BIN_UNITS} u")
        for cx in range(b["x"], b["x"] + b["w"]):
            for cy in range(b["y"], b["y"] + b["d"]):
                if (cx, cy) in occupied:
                    errors.append(f"bin {bid}: overlaps bin {occupied[(cx, cy)]} at cell ({cx}, {cy})")
                else:
                    occupied[(cx, cy)] = bid

    tool_ids: dict[str, dict] = {}
    for t in tools:
        tid = t.get("id")
        if not tid or tid in tool_ids:
            errors.append(f"tool {tid!r}: missing or duplicate id")
            continue
        tool_ids[tid] = t
        if not t.get("name"):
            errors.append(f"tool {tid}: missing name")
        if not all(_positive_num(t.get(k)) for k in ("length_mm", "width_mm", "height_mm")):
            errors.append(f"tool {tid}: length_mm, width_mm and height_mm must be positive numbers")
        if t.get("bin") not in bin_ids:
            errors.append(f"tool {tid}: bin {t.get('bin')!r} does not exist")

    def stack_height(t: dict, seen: set) -> float:
        below = t.get("stack_on")
        if not below:
            return t["height_mm"]
        if below in seen or below not in tool_ids:
            raise ValueError(below)
        return t["height_mm"] + stack_height(tool_ids[below], seen | {below})

    floor_area: dict[str, float] = {bid: 0.0 for bid in bin_ids}
    for tid, t in tool_ids.items():
        b = bin_ids.get(t.get("bin"))
        if b is None or not all(_positive_num(t.get(k)) for k in ("length_mm", "width_mm", "height_mm")):
            continue
        if "x" not in b or not _positive_int(b.get("w")):
            continue
        iw, idp, ih = bin_inner(b)
        long_side, short_side = max(t["length_mm"], t["width_mm"]), min(t["length_mm"], t["width_mm"])
        if long_side > max(iw, idp) or short_side > min(iw, idp):
            errors.append(
                f"tool {tid} ({t.get('name')}): {long_side:g} x {short_side:g} mm does not fit the inside of "
                f"bin {b['id']} ({max(iw, idp):.1f} x {min(iw, idp):.1f} mm)"
            )
        elif max(iw, idp) - long_side < GRAB_MM:
            warnings.append(
                f"tool {tid} ({t.get('name')}): leaves {max(iw, idp) - long_side:.1f} mm along its long side in "
                f"bin {b['id']}; under {GRAB_MM:g} mm it is hard to lift out"
            )
        below = t.get("stack_on")
        if below:
            if below not in tool_ids:
                errors.append(f"tool {tid}: stack_on {below!r} is not a tool")
                continue
            if tool_ids[below].get("bin") != t.get("bin"):
                errors.append(f"tool {tid}: stacked on {below}, which is in another bin")
        try:
            height = stack_height(t, {tid})
        except ValueError:
            errors.append(f"tool {tid}: stack_on forms a loop or names a missing tool")
            continue
        if below:
            chain, base = 1, t
            while base.get("stack_on"):
                base, chain = tool_ids[base["stack_on"]], chain + 1
            lower = tool_ids[below]
            if chain > MAX_STACK:
                errors.append(
                    f"tool {tid} ({t.get('name')}): is tool {chain} in a pile on {base.get('name')}; "
                    f"at most {MAX_STACK} tools per pile"
                )
            if _positive_num(lower.get("length_mm")) and _positive_num(lower.get("width_mm")):
                own, under = t["length_mm"] * t["width_mm"], lower["length_mm"] * lower["width_mm"]
                if own > SUPPORT_RATIO * under:
                    errors.append(
                        f"tool {tid} ({t.get('name')}): rests on {lower.get('name')}, which has under half its "
                        f"footprint; it would tip over. Put the bigger tool below or give it its own place"
                    )
                narrow = min(base["length_mm"], base["width_mm"])
                if height > TOWER_RATIO * narrow:
                    warnings.append(
                        f"tool {tid} ({t.get('name')}): pile on {base.get('name')} stands {height:g} mm on a "
                        f"{narrow:g} mm wide base; a tall narrow pile tips over"
                    )
        if height > ih:
            errors.append(
                f"tool {tid} ({t.get('name')}): stands {height:g} mm high, bin {b['id']} holds {ih:.1f} mm; "
                f"raise it to {math.ceil((height + BIN_FLOOR_MM) / HEIGHT_UNIT_MM)} u or restack"
            )
        elif ih - height < HEADROOM_MM:
            warnings.append(
                f"tool {tid} ({t.get('name')}): {ih - height:.1f} mm headroom in bin {b['id']}; "
                f"under {HEADROOM_MM:g} mm it rubs; raise the bin or restack"
            )
        if not below:
            floor_area[b["id"]] += t["length_mm"] * t["width_mm"]

    for bid, area in floor_area.items():
        b = bin_ids[bid]
        if not _positive_int(b.get("w")) or not _positive_int(b.get("d")):
            continue
        iw, idp, _ = bin_inner(b)
        share = area / (iw * idp)
        floor = [t for t in tool_ids.values() if t.get("bin") == bid and not t.get("stack_on")
                 and all(_positive_num(t.get(k)) for k in ("length_mm", "width_mm", "height_mm"))]
        if area == 0:
            if not b.get("existing"):
                warnings.append(f"bin {bid}: empty")
        elif share > 1:
            errors.append(f"bin {bid}: tools cover {share:.0%} of the floor; use a bigger bin or split it")
        elif pack_floor(floor, iw, idp) is None:
            errors.append(
                f"bin {bid}: the floor tools ({', '.join(t.get('name', '') for t in floor)}) do not lie side by "
                f"side in {iw:.1f} x {idp:.1f} mm; use a bigger bin, split it or stack a tool"
            )
        elif share > FILL_WARN:
            warnings.append(f"bin {bid}: tools cover {share:.0%} of the floor; tight to grab")

    for r in plan.get("removed") or []:
        if not r.get("name") or not r.get("reason"):
            errors.append("removed: every entry needs name and reason")
    return errors, warnings


# ---------- report ----------

def _shelf_pack(tools: list[dict], inner_w: float, inner_d: float) -> list[tuple[dict, float, float, float, float]]:
    """Placement for the drawing; pack_floor gives the checked one, this falls back to plain rows."""
    return pack_floor(tools, inner_w, inner_d) or _rows(tools, inner_w, inner_d, inner_w >= inner_d, _ORDERS[0])


def _drawing(plan: dict, cap: dict, colors: dict) -> str:
    dr = plan["drawer"]
    W, D = dr["width_mm"], dr["depth_mm"]
    pad = 6
    parts = [
        f'<svg viewBox="{-pad} {-pad} {W + 2 * pad} {D + 2 * pad}" role="img" '
        f'aria-label="Top view of the drawer with Gridfinity bins">',
        f'<rect x="0" y="0" width="{W}" height="{D}" class="drawer"/>',
    ]
    for cx in range(cap["cols"]):
        for cy in range(cap["rows"]):
            parts.append(
                f'<rect x="{cx * GRID_MM}" y="{cy * GRID_MM}" width="{GRID_MM}" height="{GRID_MM}" class="cell"/>'
            )
    by_bin: dict[str, list] = {}
    for t in plan["tools"]:
        by_bin.setdefault(t["bin"], []).append(t)
    for b in plan["bins"]:
        x0, y0 = b["x"] * GRID_MM + BIN_GAP_MM / 2, b["y"] * GRID_MM + BIN_GAP_MM / 2
        ow, od, _ = bin_outer_mm(b)
        color = "#55595c" if b.get("existing") else colors[b["id"]]
        parts.append(
            f'<rect x="{x0}" y="{y0}" width="{ow}" height="{od}" rx="3" fill="{color}" class="bin"/>'
        )
        iw, idp, _ = bin_inner(b)
        base = [t for t in by_bin.get(b["id"], []) if not t.get("stack_on")]
        for t, tx, ty, tw, td in _shelf_pack(base, iw, idp):
            ix = x0 + BIN_GAP_MM / 2 + WALL_MM + tx
            iy = y0 + BIN_GAP_MM / 2 + WALL_MM + ty
            parts.append(
                f'<rect x="{ix:.1f}" y="{iy:.1f}" width="{min(tw, iw):.1f}" height="{min(td, idp):.1f}" '
                f'rx="1.5" class="tool"><title>{html.escape(t["name"])}</title></rect>'
            )
        label = html.escape(f'{b["id"]} · {b.get("label", "")}'.strip(" ·") + (" (existing)" if b.get("existing") else ""))
        parts.append(
            f'<text x="{x0 + 3}" y="{y0 + 8}" class="lbl">{label}</text>'
            f'<text x="{x0 + 3}" y="{y0 + od - 3}" class="dim">{b["w"]}×{b["d"]}×{b["h"]}u</text>'
        )
    parts.append("</svg>")
    return "".join(parts)


def render(plan: dict) -> str:
    dr = plan["drawer"]
    cap = grid_capacity(dr["width_mm"], dr["depth_mm"], dr["height_mm"])
    colors = {b["id"]: PALETTE[i % len(PALETTE)] for i, b in enumerate(plan["bins"])}
    esc = html.escape
    title = esc(plan.get("title") or "Drawer layout")
    tools_by_id = {t["id"]: t for t in plan["tools"]}

    tool_rows = "".join(
        f'<tr><td>{esc(t["name"])}</td><td>{esc(t.get("group", ""))}</td>'
        f'<td class="num">{t["length_mm"]:g}×{t["width_mm"]:g}×{t["height_mm"]:g}</td>'
        f'<td>{"user" if t.get("size_source") == "user" else "photo"}</td>'
        f'<td><span class="sw" style="background:{colors[t["bin"]]}"></span>{esc(t["bin"])}'
        + (f' · on {esc(tools_by_id[t["stack_on"]]["name"])}' if t.get("stack_on") else "")
        + "</td></tr>"
        for t in sorted(plan["tools"], key=lambda t: (t["bin"], t["name"]))
    )

    counts: dict[tuple[int, int, int], list[str]] = {}
    for b in plan["bins"]:
        if b.get("existing"):
            continue
        counts.setdefault((b["w"], b["d"], b["h"]), []).append(b["id"])
    print_rows = "".join(
        f'<tr><td class="num">{len(ids)}</td><td class="num">{w}×{d}×{h}u</td>'
        f'<td class="num">{w * GRID_MM - BIN_GAP_MM:g}×{d * GRID_MM - BIN_GAP_MM:g}×{h * HEIGHT_UNIT_MM:g}</td>'
        f'<td>{esc(", ".join(ids))}</td></tr>'
        for (w, d, h), ids in sorted(counts.items(), key=lambda kv: (-kv[0][0] * kv[0][1], -kv[0][2]))
    )
    removed = plan.get("removed") or []
    removed_html = (
        "<h2>Left out of the drawer</h2><ul>"
        + "".join(f'<li><b>{esc(r["name"])}</b>: {esc(r["reason"])}</li>' for r in removed)
        + "</ul>"
        if removed
        else ""
    )
    used = sum(b["w"] * b["d"] for b in plan["bins"])
    to_print = sum(1 for b in plan["bins"] if not b.get("existing"))
    total = cap["cols"] * cap["rows"]
    stats = [
        ("Drawer", f'{dr["width_mm"]:g}×{dr["depth_mm"]:g}×{dr["height_mm"]:g} mm'),
        ("Grid", f'{cap["cols"]}×{cap["rows"]} cells'),
        ("Cells used", f"{used} of {total}"),
        ("Max bin height", f'{cap["max_height_units"]} u'),
        ("Bins to print", str(to_print)),
        ("Spare margin", f'{cap["margin_x_mm"]:g} / {cap["margin_y_mm"]:g} mm'),
    ]
    stats_html = "".join(f'<div class="stat"><span>{k}</span><b>{v}</b></div>' for k, v in stats)

    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
:root {{ --bg:#f7f7f5; --fg:#1d1d1b; --muted:#6b6b66; --line:#d9d9d4; --card:#ffffff; --cell:#ecece8; --tool:rgba(255,255,255,.75); }}
@media (prefers-color-scheme: dark) {{ :root:not([data-theme="light"]) {{ --bg:#161615; --fg:#ecece8; --muted:#a3a39d; --line:#3a3a37; --card:#1f1f1d; --cell:#262624; --tool:rgba(0,0,0,.45); }} }}
:root[data-theme="dark"] {{ --bg:#161615; --fg:#ecece8; --muted:#a3a39d; --line:#3a3a37; --card:#1f1f1d; --cell:#262624; --tool:rgba(0,0,0,.45); }}
* {{ box-sizing:border-box; }}
body {{ margin:0; background:var(--bg); color:var(--fg); font:15px/1.5 system-ui,-apple-system,sans-serif; }}
main {{ max-width:960px; margin:0 auto; padding:24px 16px 48px; }}
h1 {{ font-size:1.5rem; margin:0 0 4px; }} h2 {{ font-size:1.1rem; margin:32px 0 8px; }}
.sub {{ color:var(--muted); margin:0 0 16px; }}
.stats {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(140px,1fr)); gap:8px; }}
.stat {{ background:var(--card); border:1px solid var(--line); border-radius:8px; padding:8px 12px; }}
.stat span {{ display:block; color:var(--muted); font-size:.8rem; }} .stat b {{ font-variant-numeric:tabular-nums; }}
figure {{ margin:16px 0 0; background:var(--card); border:1px solid var(--line); border-radius:8px; padding:12px; }}
svg {{ width:100%; height:auto; display:block; }}
.drawer {{ fill:none; stroke:var(--fg); stroke-width:1.2; }} .cell {{ fill:var(--cell); stroke:var(--line); stroke-width:.4; }}
.bin {{ fill-opacity:.85; }} .tool {{ fill:var(--tool); stroke:var(--fg); stroke-width:.3; }}
.lbl {{ font-size:6px; font-weight:600; fill:#fff; }} .dim {{ font-size:5px; fill:#fff; }}
figcaption {{ color:var(--muted); font-size:.8rem; margin-top:8px; }}
.tw {{ overflow-x:auto; }} table {{ width:100%; border-collapse:collapse; background:var(--card); }}
th,td {{ text-align:left; padding:6px 8px; border-bottom:1px solid var(--line); vertical-align:top; }}
th {{ font-size:.8rem; color:var(--muted); font-weight:600; }} .num {{ font-variant-numeric:tabular-nums; white-space:nowrap; }}
.sw {{ display:inline-block; width:10px; height:10px; border-radius:2px; margin-right:6px; }}
</style></head>
<body><main>
<h1>{title}</h1>
<p class="sub">Gridfinity plan: {GRID_MM:g} mm grid, {HEIGHT_UNIT_MM:g} mm height units, on a standard baseplate.</p>
<div class="stats">{stats_html}</div>
<figure>{_drawing(plan, cap, colors)}
<figcaption>Top view, front of the drawer at the bottom. Tool positions inside a bin are a suggestion; stacked tools are not drawn.</figcaption></figure>
<h2>Bins to print</h2>
<div class="tw"><table><thead><tr><th>Qty</th><th>Size (units)</th><th>Outer size (mm)</th><th>Bins</th></tr></thead>
<tbody>{print_rows}</tbody></table></div>
<h2>Recognized tools</h2>
<div class="tw"><table><thead><tr><th>Tool</th><th>Group</th><th>L×W×H (mm)</th><th>Size from</th><th>Bin</th></tr></thead>
<tbody>{tool_rows}</tbody></table></div>
{removed_html}
</main></body></html>
"""


def layout_text(plan: dict) -> str:
    """Bin-by-bin description of the floor arrangement and the piles, for the review passes."""
    tools = plan.get("tools") or []
    lines = []
    for b in plan.get("bins") or []:
        iw, idp, ih = bin_inner(b)
        kind = "existing, not printed" if b.get("existing") else "to print"
        lines.append(f"{b['id']} {b.get('label', '')} ({b['w']}x{b['d']}x{b['h']}u, inside {iw:.0f} x {idp:.0f} x "
                     f"{ih:.0f} mm, {kind})")
        mine = [t for t in tools if t.get("bin") == b["id"]]
        floor = [t for t in mine if not t.get("stack_on")]
        for t, x, y, w, d in pack_floor(floor, iw, idp) or _rows(floor, iw, idp, iw >= idp, _ORDERS[0]):
            lines.append(f"  floor  x {x:5.0f} y {y:5.0f}  {w:4.0f} x {d:4.0f} x {t['height_mm']:g} mm  {t['name']}")
            top, level = t, t["height_mm"]
            while True:
                above = [u for u in mine if u.get("stack_on") == top["id"]]
                if not above:
                    break
                for u in above:
                    lines.append(f"    on {top['name']}: {u['name']} ({u['length_mm']:g} x {u['width_mm']:g} x "
                                 f"{u['height_mm']:g} mm, top at {level + u['height_mm']:g} mm)")
                top = above[0]
                level += top["height_mm"]
        if not mine:
            lines.append("  (no tools listed)")
    return "\n".join(lines)


def render3d(plan: dict) -> str:
    template = (Path(__file__).resolve().parent / "viewer3d.html").read_text(encoding="utf-8")
    consts = {"GRID_MM": GRID_MM, "HEIGHT_UNIT_MM": HEIGHT_UNIT_MM, "BIN_GAP_MM": BIN_GAP_MM, "WALL_MM": WALL_MM,
              "BIN_FLOOR_MM": BIN_FLOOR_MM, "STACKING_LIP_MM": STACKING_LIP_MM, "BASEPLATE_MM": BASEPLATE_MM,
              "DRAWER_CLEARANCE_MM": DRAWER_CLEARANCE_MM, "MIN_BIN_UNITS": MIN_BIN_UNITS, "FILL_WARN": FILL_WARN,
              "GRAB_MM": GRAB_MM, "HEADROOM_MM": HEADROOM_MM, "MAX_STACK": MAX_STACK,
              "SUPPORT_RATIO": SUPPORT_RATIO, "TOWER_RATIO": TOWER_RATIO, "PACK_GAP_MM": PACK_GAP_MM,
              "PALETTE": PALETTE}
    data = json.dumps(plan, ensure_ascii=False).replace("</", "<\\/")
    title = html.escape(plan.get("title") or "Drawer layout")
    return (template.replace("__TITLE__", title).replace("__PLAN__", data)
            .replace("__CONST__", json.dumps(consts)))


def _load(path: str) -> dict:
    p = Path(path)
    if not p.is_file():
        raise SystemExit(f"ERROR: plan file not found: {p}")
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SystemExit(f"ERROR: {p} is not valid JSON: {exc}")
    if not isinstance(data, dict):
        raise SystemExit(f"ERROR: {p} must contain a JSON object")
    return data


def _report(errors: list[str], warnings: list[str]) -> None:
    for e in errors:
        print(f"ERROR: {e}")
    for w in warnings:
        print(f"WARNING: {w}")
    if not errors:
        print("OK: the plan is valid." + (f" {len(warnings)} warning(s)." if warnings else ""))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("grid", help="grid size and maximum bin height for a drawer")
    for name in ("width", "depth", "height"):
        g.add_argument(f"--{name}", type=float, required=True, help=f"drawer inside {name} in mm")
    c = sub.add_parser("check", help="validate a plan")
    c.add_argument("plan")
    c.add_argument("--layout", action="store_true", help="also print the floor arrangement and piles per bin")
    for name, text in (("render", "the report page"), ("render3d", "the interactive 3D page")):
        r = sub.add_parser(name, help=f"validate a plan and write {text}")
        r.add_argument("plan")
        r.add_argument("--out", required=True)
        if name == "render3d":
            r.add_argument("--draft", action="store_true",
                           help="write the page even when the plan has errors; the page lists them")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return EXIT_OK if exc.code == 0 else EXIT_BAD_INPUT

    try:
        if args.cmd == "grid":
            if min(args.width, args.depth, args.height) <= 0:
                print("ERROR: drawer dimensions must be positive")
                return EXIT_BAD_INPUT
            cap = grid_capacity(args.width, args.depth, args.height)
            print(json.dumps(cap))
            return EXIT_OK
        plan = _load(args.plan)
    except SystemExit as exc:
        print(exc)
        return EXIT_BAD_INPUT

    errors, warnings = check_plan(plan)
    _report(errors, warnings)
    if args.cmd == "check" and args.layout and not any("must be" in e or "missing" in e for e in errors):
        try:
            print(layout_text(plan))
        except (KeyError, TypeError):
            print("LAYOUT: fix the errors above first")
    draft = args.cmd == "render3d" and args.draft
    if errors and not draft:
        return EXIT_PLAN_ERRORS
    if args.cmd in ("render", "render3d"):
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(render(plan) if args.cmd == "render" else render3d(plan), encoding="utf-8")
        print(f"WROTE {out}" + (" (draft with errors)" if errors else ""))
    return EXIT_PLAN_ERRORS if errors else EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
