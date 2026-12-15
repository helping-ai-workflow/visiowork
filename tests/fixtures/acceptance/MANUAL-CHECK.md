# Pulse synchronizer example proof — manual acceptance checklist (user-driven)

The automated acceptance (`tests/visio/test_acceptance.py`) builds the whole proof (reference look) into a Temp document that is never saved.
The delivered file is `%USERPROFILE%\Downloads\pulse_sync_example_proof.vsdx`, built and saved once by `python -m tests.fixtures.acceptance.deliver [--overwrite]`
(own headless instance; it builds beside a copy of `visiowork.vssx`, docks it, verifies the pair by reopening a Temp copy, and only then replaces the two deliverables `pulse_sync_example_proof.vsdx` + `visiowork.vssx`; a Visio lock file stops it). Keep both files in the same folder: opening the document then docks the stencil automatically (relative path). Open it in Visio and compare it with your reference figure.
To redraw the pages yourself with the CLI (`D` = a document you opened; each command is unsaved, run one at a time; formulas in
`skills/using-visiowork/SKILL.md`, section "Golden recipe"):

1. `page size --doc D --page 1 --width 20.6 --height 7.9`; `schem build --doc D --spec tests/fixtures/acceptance/schem.yaml --page 1 --rtl-files <rtl/*.sv> --top pulse_sync_example --param SYNC_STAGES=2 --param RESET_VALUE=1`
2. `page add --doc D --name <name> --width <W> --height <H>` x11: pages 2-3 (state diagram, reset table: 15 x 8.5), then W1..W7, then P1..P2 (sized per the recipe; leave 1.6 in below the last lane for the note box).
3. Pages 2-3 (state diagram / reset table) are plain shapes with no CLI: you draw them (the automated run uses the test-only helper `tests/visio/fixture.ps1 -Cmd plain`).
4. (The pages are drawn with ONE `WaveDiagram` per page; importing into a page that already has a diagram adds a second one.) For each of W1..W7 (`--wavedrom <file>`; the files carry colours, groups, title and note) and P1..P2 (the same, made from the VCD by `tests/fixtures/acceptance/proof.py`): `wave import --doc D ... --page <4..8> --unit-in <12/units, 4 d.p.> --origin 1.0,<0.4*lanes+1.6>`.
5. `audit --doc D --report R.yaml --rtl-files <rtl/*.sv> --top pulse_sync_example`.

Before any run against a file, delete a stale `~$$<name>.~vsdx` lock file next to it (left by a Visio crash); otherwise read / apply refuse the document.

Nothing below has been run by the agent; every
result field is blank until you fill it in.

How to read the fields: **Result** = PASS / FAIL / PARTIAL; **Notes** = what you saw (screenshot name welcome).

| # | Step (you do it in Visio) | Expected | Result | Notes |
|---|---|---|---|---|
| 1 | Open page `P1`. Select the `toggle_b` lane's middle block, right-click -> `visiowork ▸` -> 插入下一格 (insert next cell); also drag one block to another position inside the lane. | The lane re-flows (blocks to the right move one cell, the new cell copies the previous value and label); edges are recomputed live; annotations / span ends glued to blocks follow. No agent action needed. | | |
| 1b | Type into a selected block: `1`, `0`, `x`, `z`, `p`, `n`, `|`; then `=` (data), `=A` (data with label `A`), a plain word `foo` (data label). | A single character sets the level; text starting with `=` is data (label = the rest); any other text is a data label; non-empty typed text wins over the Shape Data value. Edges around the block redraw at once. Consecutive data blocks with the same label show the label once (no crossing between them). | | |
| 1c | Right-click a block -> `visiowork ▸` -> 設為 0 / 1 / x / z / data / 設 data… | One top-level `visiowork ▸` entry with the eight sub-items (設為 0/1/x/z/data, 設 data…, 插入下一格, 插入上一格); 設為 data keeps the previous cell's label if it is data. The text you had typed is ignored afterwards until you type something different. | | |
| 1d | Drag a block to another cell of the lane (drag values). `WaveBlock` is hidden in the stencil: new cells come only from right-click `insert next / previous` or by typing into a block. | The dragged block keeps its own value / label; the lane stays aligned to the grid. | | |
| 1e | Whole-column insert is agent-only: run `python -m visiowork wave insert-cycle --doc <golden> --page <W1> --col 5` on a single-period page such as `W1` (all its lanes share Period 1; add `--lanes a b` for some lanes only; on a page with mixed periods such as `P1` the tool refuses and asks for `--lanes`). | Every lane of the diagram gets a new cell at column 5 (copy of the previous cell); "插整排" is NOT in the right-click menu (agent-only by design). | | |
| 1f | Drag `WaveDiagram` from the stencil onto an empty page. Click a signal name, right-click -> `visiowork ▸` -> 在下方新增訊號 / 在上方新增訊號 / 刪除這條訊號; click the name again and type a new one. Agent alternative: `wave add-lane --doc <golden> --page <W1> --after <lane> --name n`. | The drop dissolves into a `clk` (p x8) and `rst_n` (00111111) lane; a new lane is named `Signal`, all 0, as long as the longest lane; delete makes the lane vanish (the tool sweeps it later). | | |
| 1g | Drag the begin / end handle of a span (`WaveSpan`) onto another block. | Begin glues to the left-top (`lt`) of the first covered cell, end to the right-bottom (`rb`) of the last one; the shaded box stays behind the waveforms. | | |
| 2 | On `P1`, change one block's `Value` in Shape Data (e.g. a `1` cell of `toggle_b` to `0`), then run `python -m visiowork audit --doc <golden> --kind waveform --report r.yaml`. | Edges around the cell are recomputed by Visio itself (there is no stored `Entry` any more, W001 is gone); the audit reports no error (W008 warns only when lanes of one diagram span different times (phase + sum of periods), W009 errors on a slot / block mismatch or a lane over 400 cells). Nothing is saved by the agent. | | |
| 3 | On the schematic page move a flip-flop (or drag one junction dot off its line; the dynamic connectors re-route by themselves), then run `audit` (no `--fix`). | The audit only **reports** the dot (S011 when a vertical drop is no longer aligned with its junction, S012-S015 for diagonal / non-dynamic wires and a lopsided junction); it does not move it back. | | |
| 4 | Look at the stencil: is every master icon understandable (WaveDiagram, WaveSpan, WaveEdge, Module, ports, gates, FFs, SYNC cell, junction)? | Each visible master has a recognisable icon, bilingual name and tooltip. | | |
| 5 | Compare the schematic page against the RTL (`rtl/pulse_sync_*.sv`): ports, the two SyncStage FFs of `u_sync` (2 stages, SET = reset value 1), net names. | Matches; `audit --rtl-files ...` reports S007 / S008 PASS and no S010 / S011. | | |
| 6 | Right-click a logic gate on the schematic page (e.g. `xor_pulse_b`): use the **Type** and **Inputs** toggles (e.g. XOR -> XNOR, 2 -> 3 inputs). | The symbol changes in place (bubble / extra input pin appears), existing glued wires stay glued; `audit` afterwards reports no new error for the shape. | | |
| 7 | While another application has focus, run an agent `apply` (e.g. `page add`) against the golden. | The OS focus is not stolen and the window does not jump (Window.Activate stays inside Visio). | | |
| 8 | Press **Save** yourself (Ctrl+S) and reopen the file. | Lanes, annotations and junction dots are all still editable (no agent-side saving happened before this). | | |
| 9 | Compare each page of the delivered `pulse_sync_example_proof.vsdx` with your reference figure (page 1 schematic, P2 waveform). | Same structure and colours. Known differences (CHANGELOG 0.1.0): Visio's own wire routing, crossing labels are free text. | | |
