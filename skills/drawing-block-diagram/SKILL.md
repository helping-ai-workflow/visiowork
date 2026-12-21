---
name: drawing-block-diagram
description: Use when drawing or editing an editable architecture block diagram (a module's inside, or a hierarchy / partition view) in Visio — from a paperwork design-doc (replacing its dot / mermaid figure) or from a direct request.
---

# Drawing a block diagram

Prerequisite: `using-visiowork` (golden rules, lifecycle).

## Principle
- The figure is **illustrative (示意), not an RTL netlist**. It shows the structure a reader needs: bundle signals into one edge, omit minor ones, merge or simplify blocks. Never write or say that it is RTL-accurate or complete.
- What IS drawn must exist in the source: every id, name, and signal label comes from the doc / RTL / request, never invented. Doubt about a name → ask.
- The `.vsdx` is the golden. `block.yaml` is a one-time draft that creates the first version; afterwards nothing is regenerated, every change is an edit command (or the user's hand edit in Visio).

## 1. Read the source
- **A. paperwork design-doc** (main use): read the block / sub-module table (names, `HWP_n` ids), the data-path description (order of blocks, buses), neighbour modules, and the services (clk/rst, register config, Status registers, INTR, SAFETY, debug); parameters only where they gate a block (`EN=1`). Note shared / generic utilities (register slice, checker) and clock domains if there is more than one.
- **A large page from design documents**: the control / sideband wires between modules are part of the figure, not decoration. Take them from each module's critical-interface (boundary signal) section and from the integration documents' wiring lists: every request, stop / hold, flow-control, event or tick that goes to ANOTHER module, with the peer the document names. List them (signal, driver, consumer, source section) before drafting, and draw them (`kind: control`, `show_control: true`); a wire you leave out is a choice to report, not an omission.
- **A reference drawing of the user's** is the standard for the look and the layout, not the plugin's defaults: run `block style --doc REF --page N` and paste its `style:` block (rename the classes to what each fill means there); copy its arrangement (what is on one line, what each colour means, what text a box carries); after the build, compare the two pages' numbers (fills, outline, rounding, font size, which blocks share a row) before showing the result.
- **B. direct request**: take the same facts from whatever the user points at (RTL, a doc, a description). Missing facts → ask, don't guess.

## 2. Decide the figure
- **small** = one module's inside (page name = module slug); **large** = RTL hierarchy and partition (APR) relationships.
- A small page holds ≤ 12 sub-blocks and ≤ 25 edges; more → give the busiest sub-block its own small page and link to it (`link:` = that page's name), which also covers anything deeper than 5 container levels in a large page. On a large page a container takes `link:` too (the page that draws its inside).
- Block label = id (`HWP_n` when the doc has one), name on exactly 1 line, optional note ≤ 24 chars. Edge label = signal / bus name ≤ 20 chars (meaning goes into the doc text).
- Roles (fixed palette, never recolour): `datapath`, `control` (FSM), `safety`, outside boxes `neighbour` / `service`. `shared: true` = generic utility (thin dashed outline); `gated: "EN=1"` = parameter-gated (dashed + tag); exclusive variants stack vertically.
- Small layout, the default: leave `cell` out of every block (`layout: flow`). The positions come from the edges you declare: the data chain is the main row, control sits above the block it talks to, a parallel branch below, safety collectors on the bottom row, an outside box level with the blocks it is wired to. So wire an outside box to the block it really feeds (not to the frame) when the document says which; declare every data edge as `kind: data` so the main row is found. `show_id: blocks` keeps `HWP_n` on blocks and drops the id line of outside boxes. Hand-placed cells (the next bullet) are for a figure that must copy an existing layout.
- A note (the third line of a block) says what the block does in the reader's words (`(RX enable gate)`), never an internal signal or state name copied from the document; read every note of a finished page as someone who has not read the document.
- What the user's reference drawing shows is drawn (boxes, their names, clocks, pins, notes): read the container names with `block style`, list what the reference has that the draft does not, and add it; anything still left out is reported with its reason, never dropped silently.
- Small layout by hand: the main data path is one horizontal row (row 1) left → right, upstream neighbour outside left, downstream outside right; off-path blocks in row 0 / 2. clk/rst outside top-left (`side: topleft`); Status registers / INTR / SAFETY / debug outside right below the downstream neighbour (`side: service`), each with ONE edge to the frame, never one per sub-block.
- Large layout: containers nested (at most 5 levels drawn), partition = `bands` with module boxes on their band (a box never spans two bands): horizontal, top to bottom, or `bands_dir: columns` for partitions side by side, left to right; cells local to the parent; TX on top left → right, RX below right → left. A container holding only containers sizes each column to its own child. Large pages show the data layer only (control and review layers are hidden, so a control edge is not in the PNG) unless the spec says `show_control: true`, for a figure whose sideband / control wires are part of the point.
- Large layout by lanes (`layout: lanes`): when the page is read by its data flow. `lanes:` are global rows (a transmit path, a receive path, a row of services), each at one height across the page; a container is a column (`cell: [0, col]`) and draws its own strip of a lane with `lanes: {lane: label}`; a block takes `lane:` and `cell: [row, col]`. Put a path's blocks in one lane row, in slot order: it is drawn as one straight line. A block is as wide as its text. Edges get a stored route through no block (`routes: fixed`; `--via vsdx` only), each label beside its wire, never on a block or a title (a route longer than 6 in: at its arrow head). Every edge end has its own port, spread along the block side (`router: ports`, the default; `router: maze` is the 0.9 search, where edges can end on one spot). The edit commands refuse such a page: change the spec and build again.
- `show_id: false` leaves the id out of a block's text (a large page of module names); the id stays in Shape Data.
- Bus = `bus: true` (thick); control signals `kind: control` (grey dashed); every edge exactly one layer (`layer:` only to put an edge on `review`). More than one clock domain on a small grid page → `domains:` (tints); on a flow / lanes page → a boundary (below).
- **A signal whose other end is not on the page is a port (`ports:`), never an invented box.** No "pins" / "SoC side" box to have something to wire to: `{id, name, dir: in|out|inout, at: <block or container / frame id>}` draws the schematic's input / output symbol on a short stub at that block, or just outside that container's edge (with `to: <block>` the wire goes on from the edge to the block that uses it). `side:` picks the side (default: in / inout left, out right); `kind:` / `bus:` as on an edge.
- **A signal whose peer box is on the page but far away (more than about a third of the page) is a port with `peer:` at each end, not a long wire**: an `out` port at the source (`peer: to check_unit`) and an `in` port at the sink (`peer: from alarm_hub`), both with the signal's name. A reader at either block sees the name and where it goes; a long fly wire shows a line from somewhere.
- **A clock-domain crossing is a boundary (`boundaries:`), never a box and never a clock-name box**: `{id, in: <container / frame>, between: [block, block], left: "clk_a (400MHz)", right: clk_b}` draws one dashed vertical line in the gap between the two blocks' columns, the two clock names left and right of it. The wires that cross it are the crossing.
- **On a `layout: lanes` page a signal that enters or leaves a module is a boundary pin of that module**: `at:` the module's container, `to:` the block that uses it, on the top edge for the upper lanes and the bottom edge for the lower ones (left / right for a signal that travels with the data flow). `at:` a block is for a block with no enclosing container on the page, or for a small `layout: flow` page. Never stack control ports on the top / bottom of blocks inside a lane: one such port makes that whole lane 0.8 in taller (1.0 in with `peer:`; it reuses the 0.3 in lane pad or the 0.5 in row gap) across the page and pushes the horizontal data paths apart; on a container edge the room is taken once, outside the module.
- One source that feeds several consumers through synchronisers is drawn as one source, the synchroniser boxes, then the consumers; not as one port per consumer.
- An edge never names a port, and a port or a block never stands across a boundary (lint B016).
- `jumps: arc | gap | none` (stored routes only, default arc): the line jumps Visio draws where two wires cross, horizontal over vertical. Unverified in Visio; `arc` equals the template's own setting. When the user reports no jumps, try the raw cells (`jumps: {page: {...}, connector: {...}}`, see the spec docstring) on a test page instead of guessing. YAML `off` / `no` is refused: write `none`.

## 3. Draft and build
1. Write `block.yaml` (format: docstring of `visiowork/block/spec.py`); start from `example-small.yaml` / `example-large.yaml` next to this file.
2. `python -m visiowork block build --doc D --spec block.yaml --page N --dry-run` first (simulates the build and audits it; your document is not touched); fix what it reports; then without `--dry-run`. An unscoped build owns its page: it sets the page size to fit the diagram and refuses a page that already holds any shape (use an empty page, or `--scope NAME` to share a page; a scoped build never resizes the page). The build generates the page into the closed .vsdx (`--via vsdx`, the default; refused while the file is open in Visio); a second, scoped diagram on a page that already has one goes through Visio: `--via com` with the file open.
   - Create the pages a `link:` points to **first** (`page add --name <slug> --width W --height H`), so the hyperlink is drawn at build time. Put small pages anywhere except page 1 for a new document: there is no rename command, so page 1 keeps Visio's default name unless the user renames it. If a link was set before its page existed, the audit warns (B010) with `block set --id X --link PAGE`; run that once the page exists.
3. Show the PNG path and the audit report.

## 4. Golden workflow (after the first build)
- All later changes are edit commands, each followed by an automatic audit + PNG: `block add | rm | connect | disconnect | label | set | move | align | relayout`. Shapes already placed never move on their own.
- Something the user drew in Visio without data is reported (missing role / layer): fill it in with `block adopt --shape ID --role ...` (connector: `--flow --label [--bus]`), or remove it. Never silence a rule.
- `block rm` of a block refuses while a hand-drawn connector is glued to it: adopt or delete that connector first.
- Audit after every edit (`audit --doc D --kind block --report R.yaml`; on request after the user's edits too). Fix errors by editing, not by redrawing.
- Never save the document for the user.
- `block move` moves the block only: clock-domain tints and CDC markers stay where they were (fix them by hand, or rebuild a scoped diagram). A new column past the last one is refused while a downstream outside box stands in the way: give `--at X,Y` instead.

## 5. Export into the doc
- `python -m visiowork export --doc D --page N --png OUT.png` renders the visible layers only; re-export every time the figure changes.
- In a paperwork design-doc, before replacing a figure's ```dot / ```mermaid block, check whether a gate of that doc reads the block: the Ch3.2 `ip-top-block-view` must stay a ```dot block because the doc's D2 coverage check (every block-diagram node has a matching Ch3.1 block) reads dot blocks only. If a gate reads it, keep the dot block and put the PNG image reference (`![<title>](<path>)`) next to it, or ask the user. Only a figure no gate reads may be replaced by the image reference. Keep the surrounding text, and keep names in the text consistent with the drawn ids.

## Judgement the lint cannot make
- What belongs on the main path, which blocks to merge or omit, role of each block, when a page must be split.
- That each drawn id / name / signal exists in the source.
- Whether the figure reads well (crossings, alignment): look at the PNG.

Rules: `rules.yaml` here plus `../auditing-visio-figure/rules.common.yaml`.
