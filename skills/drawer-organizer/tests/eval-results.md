# drawer-organizer evaluation results

Each scenario from `evals.json` was run by a fresh sub-agent that had only `SKILL.md`, its rules and its tool.
Photos were simulated by text descriptions.

| Scenario | Result | Notes |
|---|---|---|
| typical | pass (8/8) | Grid 9 x 10, 8 u; asked about the round object, sizes and stacking; check OK; report rendered. Found zero-headroom and tight bins that the checker did not flag: fixed with grab-room and headroom warnings. |
| edge-too-big-and-missing-size | pass (5/5) | Grid 7 x 5; asked to remove the hammer and level and for sizes (no scale); removed items listed with reasons. Found that a tool too big only after its size is answered had no rule: step 5 now re-checks answered sizes. |
| missing-drawer-size | pass (2/2) | Asked for the drawer size and stopped. |
| must-not-trigger | pass (2/2) | Declined STL generation and said the skill plans drawer layouts. |

Other fixes from the runs: the plan file location (`<scratchpad>/plan.json`) is stated, photo sizes are `photo` only
when read against a scale, and the undefined "most used at the front" rule was removed.
