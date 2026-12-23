---
name: using-visiowork
description: Use when the user wants a digital-circuit schematic or timing waveform drawn, read back or checked in Visio, before touching any Visio file or running any visiowork command.
---

# Using visiowork

Draws **editable** schematics and waveforms in Visio with a maintained stencil, then lints them mechanically.
Pick the skill: `drawing-logic-schematic` (circuit), `drawing-timing-waveform` (waveform), `drawing-block-diagram` (architecture / hierarchy block diagram, e.g. replacing a design-doc dot / mermaid figure), `auditing-visio-figure` (check / fix an existing figure).

## Golden rules
- 只有一份 golden：使用者的 Visio 檔。不建版本檔、不另存副本、不生成 SVG/PNG 當成品（PNG 只是預覽）。
- 新頁直接產生（v0.3.0）：`page add|size`、`wave import`、`schem build`、`block build` 預設 `--via vsdx`，把**新頁**直接寫進 .vsdx 檔（檔案不存在就新建）；文件在 Visio 開著時一律拒絕（rc 2），不會改寫使用者開著的文件。
- 其餘指令（所有編輯指令、`export`、`--via com`）只改開著的文件、不自動存檔，存檔由使用者決定。
- Rules live in each skill's `rules.yaml`; run the audit, don't memorise them. Fix what it reports.
- 不確定的規格（RTL 沒寫、VCD 超過 400 格、`Primary` 有歧義）→ 停下來問使用者，不要猜。
- 不留下 Visio instance，也不留下 Document Recovery 項目：自己啟動的 Visio 一律先關文件（`Saved = True`）再 `Quit()`，Stop-Process 只是掛住時的最後手段；CLI 結束時會自動清掉自己（`%TEMP%\visiowork` 下）在 `AutoRecover11.ini` 的項目（`visiowork.com.scrub_recovery()`），別人的項目不動。自己另外啟動 Visio 的腳本請照做。

## Generated pages (`--via vsdx`, the default for page add|size, wave import, schem build, block build)
- The page is generated as XML straight into the file in a second or two (a 2 × 8 lanes × 150 cells waveform page took about an hour through COM). Earlier pages of the file are kept byte for byte.
- Refused (rc 2, the file untouched): the file is open in Visio (its `~$$<name>.~vsdx` lock file exists), the target page already has shapes, or the file is not `.vsdx`. Close the file first, or use `--via com` to draw into the open document the old way (also the way to put a second schematic / waveform on a page that already has one).
- Where Windows Visio is reachable, Visio then opens the file once, headless (recalculate, heal, save), and the audit reads the saved XML; the PNG follows as before. Without Visio (Linux, CI, `VISIOWORK_NO_VISIO=1`) the generated file is the output: tell the user to open it in Visio once (it recalculates on open), then audit it.
- `audit` reads a closed local `.vsdx` from its XML (milliseconds); an open document, `--fix` and `--via com` go through Visio.
- Before telling the user a document is done: `python -m visiowork check --doc F.vsdx` must pass (exit 0). Every `--via vsdx` build prints it under `check:` for the page it wrote and fails when it fails; the whole-document run is still required. Fix the cause and regenerate; never hand over a document it fails (see `auditing-visio-figure`).
- The visiowork stencil comes with every generated file, nothing to install. The document stencil holds every visiowork master, not only the ones the pages use. The file opens with `visiowork.vssx` docked in the Shapes pane: it is referenced by bare file name and found next to the drawing, where the generator puts a copy (an existing `visiowork.vssx` there is kept). If the drawing is moved without that file, use More Shapes ▸ Show Document Stencil: it holds the same parts.

## Looking at what you drew (no Visio)
- After every page generated without Visio, run `python -m visiowork preview --doc D --page N --out page.png` (`.svg` needs nothing, `.png` needs Pillow) and look at the image before going on. Where LibreOffice is installed, `python -m visiowork render --doc D --page N --out lo.png` draws the same page with a reader that is neither Visio nor this plugin: look at it as a second opinion (boxes, fills, dashes, stored routes), not as what Visio shows (a connector Visio routes itself is drawn along the path the generator stored; line jumps and exact text metrics are missing; exit 3 = LibreOffice / pdftoppm not installed).
- The preview is an approximation drawn from the document model: module and region tints, ports, parts in their domain colour, wires routed from pin to pin, wave lanes with their role colours, groups and spans. It is good for checking layout, colours, wiring, values and spans, not exact looks (fonts, master outlines and Visio's own wire routing differ). The deliverable is still the .vsdx; the preview is only for checking.
- When the request leaves the style open (colours, grouping, what to mark) and the job is several pages, draw ONE sample page first with the defaults (`wave import` prints the groups and roles it chose), preview it, show it, and ask the user to confirm or change the style before drawing the rest. Do not silently produce dozens of pages in a style nobody chose.

## Visio lifecycle (`--via com` and every edit command)
- File already open in the user's Visio → edited in place, left unsaved.
- File closed: `read` / `export` / `attach` use a transient headless instance; `apply` opens it visibly without stealing focus and leaves it unsaved.
- Through COM only `attach` may create a missing document (`page add --via vsdx` creates one too); `read` / `export` / the edit commands / `audit` on a missing path stop with rc 2 (`document not found`).
- A `~$$<name>.~vsdx` lock file with no matching open instance means the file is open elsewhere: the tool refuses to open a second copy (rc 2); open it in Visio or close it.
- A COM call is bounded by `VISIOWORK_COM_TIMEOUT` seconds (default 3600); on timeout look for a modal dialog in Visio.
- `VISIOWORK_SHOW=1` is only for watching tests; never set it for the user's work.

## CLI
The plugin root is the parent of `skills/`. From a consumer repo run `PYTHONPATH=<plugin-root> python -m visiowork ...` (or `pip install -e <plugin-root>` once).
`python -m visiowork <command> --doc <file>`: `attach`, `read --out`, `page add [--name N] [--width W --height H]`, `page size --page N --width W --height H`, `wave import|readback|add-lane|delete-lane|sweep|insert-cycle|set-unit|set-period|set-phase`, `schem build --spec`, `schem tree --rtl-files F... --top T` (RTL instance tree), `block build|add|rm|connect|disconnect|label|set|move|align|relayout|adopt` (see `drawing-block-diagram`), `audit --report`, `export --page N --png`, `preview --page N --out F.svg|F.png` (approximate picture of a page without Visio), `render --page N --out F.png` (the page drawn by LibreOffice, when installed), `masters` (schematic master/pin listing).
`wave import` needs an explicit `--page` (create it first with `page add`). Exit codes: **0** = PASS, **1** = audit FAIL (read the report), **2** = error (bad input / missing file / COM / yosys; message on stderr). `audit` prints a one-line summary; `audit --fix` also exports a PNG of each repaired page.
Every write command ends with an automatic audit and a PNG in the Temp dir: show the user the PNG path and the report.
`--dry-run` (`schem build`, `wave import`) simulates in memory with no Visio: use it to try a spec/VCD first.
`--via vsdx|com` (`page add|size`, `wave import`, `schem build`, `block build`): `vsdx` (default) generates the new page into the closed file, `com` draws through Visio into the open document.

## Manual UI actions (tell the user, don't automate)
- Select a WaveBlock and type: one of `0 1 x z p n |` sets the level; text starting with `=` is data (the label is the rest); any other text is a data label. Right-click → `visiowork ▸` sets the level or inserts a cell before / after.
- Human: right-click a signal name ▸ visiowork ▸ 在下方 / 上方新增訊號. Agent: `wave add-lane --page N --after NAME --name NEW [--cycles K] [--value V]`; `wave delete-lane --lane NAME` removes one.
- Diagram Unit / NameCol and lane Period / Phase are changed with `wave set-unit` / `set-period` / `set-phase`, never in the UI (a plain edit pops the cells out of their lists). A whole column is inserted with `wave insert-cycle` (all targeted lanes must share one Period: a column is time; otherwise name lanes of one period with `--lanes`). `set-period` / `set-phase` need `--lane ID`, `--diagram ID` or an explicit `--all`.

## Golden recipe (multi-page figure such as pulse_sync_example_proof.vsdx)
With `D` = the golden's path and the file **closed** in Visio (the generated pages are written into it), one command at a time (show every PNG + report):
1. `page add --doc D --name N --width 26 --height 10` (creates D with its schematic page 1; for an existing D whose page 1 is empty: `page size --doc D --page 1 --width 26 --height 10`), then `schem build --doc D --spec S --page 1 --rtl-files ... --top T --param K=V --define SIM_MODEL` (strings such as `LIB_NAME` are not `--param`: pass `--define <value>`).
2. One `page add --doc D --name N --width W --height H` per further page, in page order (state / table pages first, then one per waveform).
3. State and table pages have no CLI: the user, or the agent with plain Visio shapes, draws them.
4. Per waveform page P: compute from its source `units = max over lanes of (phase + cells*period)`, `unit_in = round(12/units, 4)`, `origin_y = round(0.4*lanes + 1.6, 2)` (0.4 = lane pitch, 1.6 = room for the note box below the last lane); page size `width = round(1.0 + 1.5 + units*unit_in + 2.0, 2)`, `height = origin_y + 0.9`. Then `page size --page P --width W --height H` and `wave import --doc D --wavedrom F|--vcd F --signals ... --clocks ... --t-start T --page P --unit-in <unit_in> --origin 1.0,<origin_y>`.
5. `audit --doc D --report R.yaml --rtl-files ... --top T --define SIM_MODEL`; fix what it reports (the edit commands work on the document open in Visio, unsaved: the user saves).
