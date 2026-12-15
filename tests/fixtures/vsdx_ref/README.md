# vsdx_ref — reference fixtures (the oracle for the direct-.vsdx generator)

Each folder was built through the CURRENT COM path (own headless Visio) from abstract Ops and saved. A generator that interprets the same
`ops.json` and produces a .vsdx must, after ONE headless Visio open + recalc + heal + save, give a `visiowork.vsdxdump` dump equal to
`dump.json` except for the fields listed below.

| file | content |
|---|---|
| `ops.json` | `{"stencil": "@STENCIL@", "steps": [{"page": N, "ops": {...Ops...}}]}` — the exact Ops the COM build consumed, in order. `@STENCIL@` replaces the local path of the stencil in every `master` (`@STENCIL@!WaveLane`). A `page` is the default page of the step's integer shape ids. |
| `ref.vsdx` | the saved COM-built document (author scrubbed). Not stored for `wave_big`. |
| `dump.json` | `python3 -m visiowork.vsdxdump ref.vsdx`: per page the page sheet, every shape (flat, `parent` = nesting) with cells `[V, F]`, every section row (User, Prop = Shape Data, Geometry, Connection, Hyperlink, Actions ...), `members` (ids of each `DEPENDSON` group of `Relationships`, in order = list / container membership), `layers`, `links`, and `connects`. |
| `page<N>.png` | Visio's export of page N of `ref.vsdx`. |
| `slots.json` | wave fixtures: per lane the slots `User.Sl<i>` the COM path left vs the `User.Sig` of the cell with `Idx` i (`stale` = count of differing slots). |

## Fixtures
| name | covers |
|---|---|
| `wave_small` | one WaveDiagram, 3 lanes × 40 cells: a clock lane, a data lane with labels (+ node `a`), a lane with Phase 3 and Lead `0` (first cell 1 → lead edge at the boundary; node `b`), one edge (`a~>b setup`), one span over `data`..`ctl`, title and note. Page 24 × 4.5 in (Visio widens it to the content). |
| `wave_p2ph1` | the A5 stale-slot case: 4 lanes × (110, 5, 8, 110) cells, random values, seed 1, lane 4 (`s3`) period 2 / phase 1, nodes `a` / `b`. **Verdict: the COM path DOES leave stale slots**: `slots.json` — lane 208 (period 2 / phase 1) has `Sl66`, `Sl89`, `Sl94`, `Sl107` = `0` while the cells say `p`, `x`, `1`, `x`; the other three lanes have none. Correct slots: `Sl<i>` = `User.Sig` of the cell with `Idx` i (what `slots.json` calls `cells_say`). `wave_small`'s phase-3 lane shows the same defect (4 data-label slots hold `=` where the cells say `=D7` etc.). A generator must write the correct slots; those are differences it is allowed (and expected) to have. |
| `wave_two` | two diagrams stacked on one page (v0.1.1): origin y 6.0 and 3.0, each with its own title; the second also a note and a Phase 1 / Lead 1 lane. |
| `schem_sync2` | page 1: `skills/drawing-logic-schematic/example-sync2.yaml` (modules, ports, DFF-CLR + SYNC2 instances, dynamic-connector nets, junction); page 2 `two_scopes` (24 × 8.5 in): the same spec twice, scope `a` at offset (0, 0) and scope `b` at (11, 0). |
| `block_small` | `skills/drawing-block-diagram/example-small.yaml` alone on page 1 (layers, hyperlink data, Bk* Shape Data, legend). |
| `block_large` | one document, 2 pages: page 1 = `example-large.yaml`, page 2 = the small example named `alarm_hub`; the large page's block `alarm_hub` carries the hyperlink to page 2. |
| `wave_big` | 2 diagrams × 8 lanes × 150 cells (seeds 1, 2; lane 0 a clock). **Only `ops.json`**: its reference is produced in the local verification phase (`python3 scripts/make_vsdx_ref.py wave_big`, ≈ 1 h through COM, needs Visio) — it is the performance / determinism case. |

## Regenerate
`python3 scripts/make_vsdx_ref.py [name ...]` (needs Windows Visio via WSL; own `Visio.InvisibleApp` only; never run two Visio scripts at once).
`python3 scripts/make_vsdx_ref.py --ops-only wave_big` writes `ops.json` without Visio. Any re-run changes ids' cached values slightly
(COM build is timing dependent), so review `git diff --stat` before committing regenerated fixtures.

## Fields that may differ between a generated document and `dump.json`
Compare after one Visio open + save of the generated file.
* **Build history**: `User.SpNeed`, `User.SpPos`, `User.SpRow` (and `User.Sp*`) of lanes — they record how the lane was edited, not what it shows.
* **Pin drift**: about 0.0001 in per insert-below on lane pins (`PinY` / `PinX` of lanes and their members) in the COM reference; compare with a tolerance of 1e-3 in.
* **Stale slots of the COM path**: `User.Sl<i>` / `Join*` and the caches derived from them (`Pb`, `Pi`, `Cur`, `Kp`, `Bd`, `X0`, `Show`, `Out`) on lanes listed in `slots.json` with `stale > 0`. The generated value (`Sl<i>` = the cell's `Sig`) is the correct one.
* **Ids**: shape ids may differ if the allocation order differs; compare by (page, master, name, parent chain, order) when they do. `dump.json` `members` order is the list order and must match.
* **Document-level**: `docProps`, timestamps, `Saved` state, page `ID`s, window / view cells.
* Known gap in the dump: `layers` lists names by the order of the page's Layer rows; rows with an empty name are Visio's own (auto "Connector" layer etc.); the raw rows are in `page_sheet.sections.Layer`.
