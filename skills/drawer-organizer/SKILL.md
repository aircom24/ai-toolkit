---
name: drawer-organizer
description: Plans a Gridfinity layout for a drawer from photos of its tools: recognizes the tools, groups them into Gridfinity bins sized to the drawer, and publishes a claude.ai report with a drawer visualization, the tool list and the bins to print. Use when the user sends drawer or tool photos and asks to organize a drawer, plan Gridfinity bins or decide which boxes to print.
version: 0.2.0
dependencies:
  - rules/accuracy.md
  - rules/environment-preflight.md
  - rules/requirements-interview.md
  - rules/uncertainty-handling.md
  - rules/output-quality.md
---

# Drawer Organizer

## Purpose and scope

- **Purpose:** a Gridfinity plan for one drawer, with every tool from the photos placed in a bin of whole Gridfinity
  units that fits the drawer, shown on a claude.ai report page and an interactive 3D page.
- **In scope:** recognizing tools on photos, asking about unclear items, unsure sizes, stacking and removal,
  grouping tools, choosing bin sizes and positions, checking the plan, and publishing the report.
- **Out of scope:** generating STL or CAD files, slicing or printing, organizers that are not Gridfinity, and
  guessing a size the photo cannot show. For a request to model or print a single bin, say that this skill
  plans drawer layouts only.

## Requirements

No capability from the preflight catalog. Two agent tools are checked directly:

| Tool | Why it is needed |
|------|------------------|
| Image input | reading the user's photos; without photos there is nothing to recognize |
| `Artifact` | publishing the report page. Without it, render the page to a file and give the user its path |

## Inputs

Each required input is asked for in the interview step. Do not work from a guessed value.

| Input | Required | Question to ask the user if missing |
|-------|----------|-------------------------------------|
| `drawer_size` | yes | "What are the inside dimensions of the drawer: width (left to right), depth (front to back) and usable height, in mm?" |
| `photos` | yes | "Please send photos of the tools for this drawer, laid out flat, ideally next to a ruler or a tape measure so I can read their size." |

## Gridfinity rules

The [plan tool](tools/gridfinity_plan.py) holds every constant and does the arithmetic. Use it; do not compute
by hand. What you need to know to design:

- Bins are whole cells of 42 × 42 mm and whole height units of 7 mm; the drawer holds a fixed grid of cells
  on a standard baseplate, and the margin left over is spare space.
- A bin's inside is smaller than its cells (walls, gap, base): an `n`-cell side gives about `42n − 3` mm, an
  `h`-unit bin about `7h − 6` mm of height.
- Stacked tools add their heights. A tool that rests on another is in the same bin.

## Steps

1. **Check requirements.** Follow the [environment preflight](_shared/rules/environment-preflight.md).
   Confirm that you can see images and that the `Artifact` tool is available (load it if deferred). Report both.
2. **Interview the user.** Follow the [requirements interview](_shared/rules/requirements-interview.md).
   Ask for every missing required input in one numbered message, then stop and wait.
3. **Compute the grid.** Run
   `python3 <skill-dir>/tools/gridfinity_plan.py grid --width W --depth D --height H`.
   It prints the columns, rows, the maximum bin height in units and the spare margins. If it reports fewer than
   one cell or a maximum below 2 u, tell the user the drawer cannot take Gridfinity and stop.
4. **Recognize the tools.** For each tool on the photos, note the name, a group (by use: measuring, cutting,
   screwdriving, bits, and so on) and the length, width and height in mm, read against the scale on the photo.
   Mark a size you read with confidence against a scale `photo`; every other size is asked in step 5 and marked
   `user` once answered.
5. **Ask the follow-up questions, in one numbered message.** Follow
   [uncertainty handling](_shared/rules/uncertainty-handling.md). Show the recognized list first, then ask:
   - **Unrecognized:** "What is the item <where on the photo>?" for every object you cannot name.
   - **Unsure size:** "What is the length × width × height of <tool>?" for every tool whose size you cannot read
     with confidence (no scale on the photo, hidden by another tool, folded).
   - **Too big:** "<tool> is <size> and the drawer grid is <cols × 42> × <rows × 42> mm, <max> u high. Can it go
     elsewhere?" for every tool that fits no possible bin.
   - **Stacking:** "Which of these can lie on top of another in the same bin?", naming the flat or similar tools
     that are candidates.
   - **Kept as is:** "Which bins or parts of the drawer stay as they are? For each, how many 42 mm cells wide and
     deep is it, where does it stand, and how high is it?" when the photos show bins or organizers already in the
     drawer. Never guess their footprint and never draw their contents from imagination.
   Stop and wait. Do not plan until the answers are in. Stack only the tools the user named; any other pile is
   your own decision and must be named in the reply. Check the answered sizes against the grid again: a tool
   that is now too big gets the "Too big" question. A new photo or a new tool repeats steps 4 and 5.
6. **Design the plan.** Group tools into bins by use. Size each bin to its tools with at least 10 mm free along each tool's long side and 3 mm above the top tool,
   using the smallest whole cells and height units that hold them. Place the bins on the grid with no gaps you do
   not need. Prefer fewer bin sizes, so the user prints repeats. Write the plan to `<scratchpad>/plan.json`, in
   this format:

   ```json
   {
     "title": "Workshop drawer",
     "drawer": {"width_mm": 400, "depth_mm": 450, "height_mm": 70},
     "lang": "en",
     "bins": [{"id": "B1", "label": "Screwdrivers", "x": 0, "y": 0, "w": 2, "d": 5, "h": 8},
              {"id": "K1", "label": "Old tray", "x": 2, "y": 0, "w": 3, "d": 2, "h": 6, "existing": true}],
     "tools": [{"id": "t1", "name": "Flat screwdriver", "group": "Screwdrivers", "length_mm": 200,
                "width_mm": 30, "height_mm": 22, "size_source": "photo", "bin": "B1", "stack_on": null,
                "model": "screwdriver", "color": "#d8322c"}],
     "removed": [{"name": "Spirit level 60 cm", "reason": "longer than the drawer is deep"}]
   }
   ```

   `x` counts cells from the left, `y` from the back; `w`, `d` are cells, `h` is height units. A bin the user
   keeps gets `"existing": true` with the footprint the user gave; it is drawn but not printed. `lang` (`en` or
   `pl`) sets the language of the 3D page; use the user's language. `model` picks the 3D shape: `wooden-spoon`,
   `wooden-spatula`, `wood-pile` (with `count`), `rolling-pin`, `embossed-pin`, `tongs`, `whisk`, `ball-whisk`,
   `spiral-whisk`, `masher`, `sieve`, `steamer`, `box-grater`, `flat-grater`, `sifter`, `funnel`, `knife`,
   `cheese-knife`, `cake-server`, `skewers` (with `count`), `ladle`, `pasta-server`, `spatula`, `scoop`,
   `nutcracker`, `huller`, `squeezer`, `fry-cutter`, `apple-slicer`, `tea-strainer`, `tea-ball`, `rings`,
   `cookie-cutters`, `oil-pourer`, `mandoline`, `mixer`, `blender`, `beaters`, `jar-lifter`, `container`,
   `screwdriver`, `pliers`, `tape-measure`, or `generic` (a box in `color`). `color` is optional.
7. **Verify the plan in three passes.** A plan is not finished until all three pass in a row; after any change,
   start again at pass 1.
   1. **Tool check.** Run `python3 <skill-dir>/tools/gridfinity_plan.py check <scratchpad>/plan.json --layout`.
      It checks the grid, overlap, heights, that the floor tools of each bin really lie side by side, piles of at
      most 3 tools, no tool resting on one with under half its footprint, and tall narrow piles. Fix every
      `ERROR` (resize, move, split or restack bins) and every `WARNING` while the grid or drawer height has room.
   2. **Bin-by-bin review.** Read the `--layout` printout one bin at a time and ask of each pile: would it stand in
      a real drawer, and can the user take out the tool they need without unpacking the pile? Small loose items
      (tea strainers, rings, spouts) go on a floor of their own, never on top of a pile. Heavy and wide tools go
      at the bottom. A tool that lies in its own bin's group belongs there.
   3. **Review against the user's answers.** Every tool from the photos is in a bin or under `removed`; bins the
      user keeps are `existing` with the footprint the user gave and nothing else is placed in their cells; piles
      use only the tools the user allowed, or are named as your decision; removed tools match what the user said.
   When the tools do not fit after these passes, do not force them: list the leftovers under `removed` with the
   reason "no room", and ask the user which to drop or where they can go.
8. **Render and publish.** Run
   `python3 <skill-dir>/tools/gridfinity_plan.py render <scratchpad>/plan.json --out <scratchpad>/drawer-plan.html`
   and `python3 <skill-dir>/tools/gridfinity_plan.py render3d <scratchpad>/plan.json --out <scratchpad>/drawer-3d.html`,
   then publish both files with the `Artifact` tool (icon `grid`). The 3D page shows every tool as a model in its
   bin; the viewer can hide tools and bins, pan, zoom, read a tool's description on hover, and move a tool to
   another bin or pile, with the same checks re-run live. It saves moves in the viewer's browser and copies the
   changed plan as JSON; when the user pastes it back, write it to `plan.json` and repeat step 7. Use
   `render3d --draft` only to show the user a plan that still has errors, and say so. Do not edit the generated
   HTML by hand; change the plan and render again.
9. **Check quality.** Follow [output quality](_shared/rules/output-quality.md) and the checklist below. Reply with
   the link, the print list in one short table and anything the user still has to decide.

## Output decision

- **Template:** none; the page layout is fixed in the render step of the plan tool.
- **Output format:** an HTML report published as a claude.ai page: the drawer drawn from the top with the grid,
  bins and tools, the bins to print with their sizes in units and in mm, the recognized tools with their group,
  size and bin, and the items left out with the reason. A second page shows the drawer in 3D (template
  `tools/viewer3d.html`, filled by the plan tool).
- **Generator:** `tools/gridfinity_plan.py render` and `render3d`.

## Error handling and missing data

- **Missing required input:** ask for it in the interview step. Never write a placeholder such as "brak" or
  "nie podano" in its place, and never produce output while it is missing.
- **Photo without a scale and no sizes given:** ask for the sizes of the tools; do not estimate from nothing.
- **A tool fits no bin and the user keeps it:** say it cannot go in this drawer, list it under `removed` with that
  reason, and say so in the reply.
- **The plan tool reports bad input (exit 2):** fix the JSON or the arguments it names.
- **Unsupported request:** STL or CAD models, printing, other organizer systems: say this skill plans Gridfinity
  drawer layouts and offer the plan.

## Expected output

- A claude.ai page with the drawer drawing, the bins to print, the recognized tools and the removed items.
- A claude.ai 3D page of the same plan.
- A reply with the page link and the print list (quantity, units, outer size in mm).

## Quality checklist

- [ ] The preflight step ran first, and the interview step ran before any work step.
- [ ] Every unrecognized item, unsure size, too-big tool and stacking candidate was asked about before planning.
- [ ] Every tool from the photos is in a bin or under `removed` with a reason.
- [ ] `gridfinity_plan.py check` prints `OK` for the published plan, and the three passes of step 7 ran.
- [ ] No pile has more than 3 tools, and no small item sits on top of a pile.
- [ ] Bins the user keeps are `existing` with the footprint the user gave; none was guessed or redrawn.
- [ ] No size was invented: each is read from the photo with a scale or given by the user.
- [ ] No placeholder such as "brak" or "nie podano" appears in place of a required value.
