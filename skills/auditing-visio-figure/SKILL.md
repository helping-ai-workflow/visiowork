---
name: auditing-visio-figure
description: Use when an existing Visio schematic or waveform must be checked or repaired, after any edit the user made by hand, or before telling the user a figure is done.
---

# Auditing a Visio figure

Prerequisite: `using-visiowork`.

1. `python -m visiowork audit --doc F --report R.yaml [--kind schematic|waveform|block] [--rtl-files ... --top ... --param K=V] [--define NAME]`; integer RTL parameters go in `--param`, a string parameter (e.g. `LIB_NAME`) is selected with `--define SIM_MODEL`. Without `--rules` it runs the common rules plus the kind's own.
2. Exit code: **0** = PASS, **1** = FAIL (any `error`), **2** = error (e.g. missing file, bad rules, Yosys failure; message on stderr). `warn` and `info` never fail but are reported to the user. The command prints a one-line summary and writes the full report to `--report`.
3. `--fix` applies only the auto-fixable repairs to the open document (never saves) and exports a PNG of each repaired page; re-run the audit afterwards and report what remains.
4. `--scope NAME` audits only the schematic drawn with `schem build --scope NAME` (RTL cross-check flags then apply to it); without it every scope on the page is linted on its own.
5. Non-fixable errors: fix in the spec / source and redraw, or ask the user; never silence a rule by editing a rules file.

## The document check: must pass before handing a document to a user
`python -m visiowork check --doc F.vsdx [--vcd-root DIR] [--report R.yaml]` reads the FINISHED file, the drawn shapes and not the spec. It exits 1 on any error. Every `--via vsdx` build runs it at the end on the page it wrote (plus the document-level rules) and prints it under `check:`; run it once on the whole finished document. Never hand a document over while it reports an error. Each rule is a defect a user found in a delivered document:
- **C014 damaged file** (any page, hand-drawn ones too; `audit` as well): shapes name a master the document does not have, or one without a shape in it (or an unreadable one), also when only a master they use names it. The message names the master and the shapes. Rebuild the page, or take the file from a backup: `page` and `build` commands refuse to write into such a file.
- **D001 waveform truth:** every lane with a `src` is compared with its VCD at every transition and every cell boundary (levels, clock edges, bus values). The VCD and window come from one of three places:
  - `wave import --vcd` records them on the diagram;
  - a WaveDrom JSON records them with `"visiowork": {"vcd": FILE, "window_ns": [T0, T1]}`;
  - `check --vcd PAGE=FILE:T0_NS:T1_NS` gives them for a page, overriding the record.
  Give `--vcd-root` when the VCD moved.
- **D002 glitch:** an edge drawn where the level does not change (a clock cell after the same level), or none where it does.
- **D003 connectivity:**
  - an input pin of a part, or a black-box input, with no wire (unless the instance's `open:` names it);
  - an output that drives nothing (warning);
  - a connector end that is not glued.
- **D004 overlap** (schematic pages):
  - text over text or over a part body;
  - a wire through a part (errors);
  - a wire through text (warning).
- **D005 stencil:** visiowork.vssx docked in the Shapes pane, and every master in the document stencil.
- **D006 IP blocks:** two top-level IP blocks without their gap and header, a single IP block without its header above the first lane, or a span (reset shading) across two blocks.
- **D008 edge count:** a lane draws as many edges in the window as its VCD signal has (a short pulse swallowed by quantising).
- **D009 causality:** inside a reset span, no lane changes before the reset edge it is attributed to.
- **D001 / D008 window end:** each lane is compared up to the window end (`TEndNs`); a lane that stops before it is a warning.
- **D010 arrows:** an arrow end on a cell corner (the lane boundary) instead of its mark, or drawn outside its target lane's level band.
- **D011 spans:** a span hidden under another; a span or arrow label reaching into the lane-name column, or a span label running past its span over a signal edge (errors); a label over another label or closer than 0.1 in beside it in one row (warning).
- **D012 junction dots:** a dot on another net's wire; three or more branches of a net meeting without a dot (a T, at a bend or a pin with two wires too); a wire ending or turning on another net's wire.
- **D013 arrow direction** (warning): an arrow whose target is earlier than its source.
- **D014 wave labels** (warning): a span or arrow label drawn over, or within 0.03 in of, a waveform line, or crossed by an arrow; a span / arrow label, group tag or lane name under 8 pt as drawn or at print scale (a page wider than 17 in printed 17 in wide; judged on the stored label geometry); span labels of one page in more than one size.
- **D015 wire routes:** a wire turning back over its own line (a U-turn), or two wires of one net drawn over each other.
- **D018 dropped arrows:** an edge of the source that the page does not draw (its node is on no cell).
- **D019 net spacing:** two different nets' parallel wires closer than 0.05 in (error) or 0.1 in (warning).
- **D020 arrow time:** an arrow end drawn more than 0.02 in away from its mark time (the node cell's start, or a lane `marks` time inside the cell).
- **D021 label attachment:** a span label outside the vertical extent of its span's own rows (unless `wave import` placed it centred right above / below them, Shape Data `LabelAt`, or a leader line joins it to the span); a span label centred outside its span's time range (the x axis is time: a label beside its span reads as a note on another time), or running more than 0.15 in past either end of the span over a row whose lane changes value there; an arrow label more than 0.25 in from its arrow, or inside a span that holds neither of its ends.
- **D022 ruler** (warning): a diagram with exact times (run lanes or a VCD window) and `unit_ns` but no ns ruler under it (unless built with `--ruler off`).
- **D023 arrows read as waveform:** a level leg within 0.06 in of a trace for over 0.3 in, or a vertical leg within 0.03 in of another lane's edge (errors); a level leg inside a lane's level band within 0.12 in of its trace for over 0.3 in, a vertical leg within 0.05 in of a trace's edge, or an arrow in a lane trace's colour (warnings).
- **D024 span z-order:** a span drawn in front of a waveform cell it covers.
- **D025 hidden label:** a span label under the fill of another span drawn in front of it.
- **D026 span rows:** a span whose stored box does not cover exactly the rows of its lanes (Shape Data `Lanes`), or a reset span widened over more than one clock-domain group.
- **D027 span label lane** (warning): a span label neither on its span's own rows nor reaching the lane row right above / below them (a label lanes away reads as a note on a lane the span does not cover), unless joined by a leader and on rows of its span's own lane group; or one on a row of another lane group than its span's, leader or not (it reads as an event of that group).
- **S024 repeated name** (warning, schematic pages): a free text label (spec `labels:`) whose text is exactly a name the same page already shows for an instance or a net (a part's name, a module / black-box title, a net-label tag, a port), so the name appears twice.
- **D016 page fit** (warning): the figure uses less than 60% of the page's width or height.
- **D007 pages:** every page named, and names unique. Two pages with the same title is an error; a page without a title is a warning.

## Hand-drawn files
`check` and `audit` recognise a page a person drew in Visio by themselves and judge it by rules of its own; no flag is needed. Such a page (nothing on it comes from visiowork) is named as `hand-drawn page(s)` in the output; one visiowork shape makes it an ordinary page. A person's own stencil may use names such as INV or DFF. On a hand-drawn page:
- errors: **C005** a box off the page; **C008** a line's text on a box or on another text (a caption outside its shape too; the free area of a frame round other boxes is fine, and so is the box a wire's own blocks stand in); **C009** a line drawn away from its own ends (typical after a copy); **C010** a glued end that does not stand on its connection point; **C014** a master that is missing or empty; **D004** two texts on each other;
- warnings: **C001** an end that is not glued; **C004** boxes that overlap in part (one inside the other is fine); **C011** two lines so close that they read as one; **C012** a line glued to nothing and without a text; **C013** a line off the page; **D004** a line through a text.

Report these to the user and let them decide: some ends are left free on purpose, and nothing is repaired automatically.

Rules: `rules.common.yaml` (any figure), `rules.hand.yaml` (hand-drawn pages), `rules.file.yaml` (the file itself), `../drawing-logic-schematic/rules.yaml`, `../drawing-timing-waveform/rules.yaml`, `../drawing-block-diagram/rules.yaml` (B001–B016, ports and boundaries included; the block figure is illustrative, so there is no RTL cross-check).
