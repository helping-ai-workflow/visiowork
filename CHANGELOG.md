# Changelog

## [0.11.0] - 2026-12-19

### Added
- **`ports:` on a flow / lanes block page**: a signal end that has no box on the page. `{id, name?, dir: in|out|inout, at: block | container | frame, side?, peer?, kind?, bus?, to?}`. Drawn with the stencil's `PortIn` / `PortOut` / `PortInOut` master on a 0.5 in stub that ends on its own connection point of `at`; the name (1..3 lines) stands beyond the symbol, `peer` (such as "from pulse_b") under it as a smaller line. `at` a block: the symbol stands beside that side; the ports of one side are spread in declaration order (top to bottom, left to right), no two closer than the symbol's height + 0.1 in, clear of the middle of a side an edge is expected on, and the layout makes the room (a wider gap, a taller row, a wider block). `at` a container / frame: the symbol stands just outside the edge; with `to: <block>` it stands level with that block and one connector runs symbol -> edge -> block, routed like any edge. An `in` port points at its box and its wire has the arrow head; an `out` port points away (the wire ends in its notch); `inout` is the hexagon. A port is an obstacle for routes and labels; its stub is a pin in the `ports` router's port assignment. Shape Data: BkKind `port`, BkId, BkDir, BkPeer, BkAt, BkTo, BkName; its wire carries BkPort. An edge that names a port is refused (a port is wired by its own `at` / `to`).
- **`boundaries:` on a flow / lanes block page**: one dashed vertical line through a container, its two names beside it: `{id, in: container | frame, between: [block, block] | after: slot / column, lanes?, left, right}`. The line (pattern 2, the outline colour, a thin edge's weight) stands in the middle of the gap between the two neighbours' columns over the height of the given lanes; `left` / `right` are written just left / right of it under the top of every lane it crosses. The layout widens the gap so both names fit. Routes cross it at right angles; none runs along it; no edge label lies on it. Shape Data: BkKind `boundary`.
- **Line jumps for stored routes** (`jumps: arc | gap | none`, default arc with `routes: fixed`): the page sheet gets `LineJumpCode` 1 (horizontal lines jump), `LineJumpStyle` 1 / 2, `LineJumpFactorX` / `Y`, `PageLineJumpDirX` / `Y` 0; every routed connector gets `ConLineJumpCode` 0 (as the page specifies), `ConLineJumpStyle` 1 / 2, `ConLineJumpDirX` / `Y` 0. `none`: page `LineJumpCode` 0, connector `ConLineJumpCode` 1. The stored geometry has no arcs: Visio draws the jumps. New op `set_page_cells`.
- Lint: `port` and `boundary` are known kinds (B001), their ids are unique (B007), a port symbol overlaps no block / box / legend (B016) and no edge runs through it (B005); B016 also reports a block, outside box or port that lies across a boundary line and an edge that runs along one.

### Changed
- **A flow / lanes page built from an old spec gets the line-jump cells** (the page sheet and every routed connector). Nothing else of it changes: shapes, places, routes, labels and connection points are the ops of 0.10.0, op for op (a test compares them with recorded hashes).
- The skill: a signal whose other end is not on the page is a port, never an invented box; a signal whose peer is far away (more than about a third of the page) is a port with `peer:` at each end instead of a long wire; a clock-domain crossing is a boundary, never a box.
- The skill, rule of use for ports on a lanes page: a signal that enters or leaves a module is a boundary pin of that module (`at:` its container, `to:` the block, top edge for the upper lanes, bottom edge for the lower ones); `at:` a block is for a block without an enclosing container or for a flow page, because a port on the top / bottom of a block makes its whole lane 1.1 to 1.3 in taller. One source feeding several consumers through synchronisers is one source, the synchroniser boxes, the consumers: not one port per consumer.

### Fixed
- **`preview` draws a block edge in its stored line pattern**: a control edge stored dashed (pattern 2) was drawn solid. A legend's line sample is drawn as the one line it is, in its pattern.
- `render`: the temporary copy hides a Geometry section an instance deletes from its master (libvisio still drew the master's), so a shape that draws its own path is shown as stored.

### Limits
- Not run in Visio: the line-jump cells are written from Microsoft's ShapeSheet reference (Page Layout: LineJumpCode, LineJumpStyle, LineJumpFactorX / Y, PageLineJumpDirX / Y; Shape Layout: ConLineJumpCode, ConLineJumpStyle, ConLineJumpDirX / Y, ConFixedCode) and checked structurally only.
- A port symbol's outline is written per instance (the master's flag / notched arrow / hexagon, turned to the side it stands on), so the shape is never rotated; the master's own Dir menu therefore does not redraw it. Its name is a text beside it, not the master's text inside the flag.
- The edit commands refuse flow / lanes pages as before: a port or a boundary is changed in the spec of a new page, or by hand in Visio.
- A scoped build (several diagrams on one page) writes the connector cells only: the shared page's own line-jump setting decides.

### Migration
- Nothing to change in a spec. To keep a page without line jumps, set `jumps: none`.
- Replace an invented "pins" / "outside world" box and its edges by `ports:`, a long control wire by an `out` port at its source and an `in` port at its sink (both with `peer:`), and clock-name boxes or `domains:` on a flow / lanes page by a `boundaries:` entry, then rebuild the page.

## [0.10.0] - 2026-12-19

### Added
- **`router:` for the stored routes** (`routes: fixed`; spec key, and `block build --router`): `ports` (default) | `maze`. The build prints the router that drew the page. Pure Python; one spec builds one page on every machine.
  - `ports`: every edge end gets its own port before any edge is routed. Two boxes in one column are joined top to bottom, every other pair left to right; the ports of one side follow the order of where their edges go and are spread evenly, at least 0.1 in apart and 0.1 in off the corners; a straight hop between two facing sides keeps one height on both and goes through the middle of the side (or the nearest spot from where it crosses no container title / strip label); a second edge between the same two sides runs straight beside it. A side that cannot hold its ends that way gives the least important one (control before data, the longest first) to the top or bottom side: a box is never resized. A port never sits under a gated block's condition tag, nor under a strip label or container title that lies within 0.6 in in front of its side. A control edge keeps off the sides the data path uses: on a box with a data edge on its left / right side it ends on the top or bottom unless both are full; between two boxes level with each other and nothing between them it is one straight piece; else it leaves and enters at the top or bottom, or takes the one-bend way out of the side of a box that has no data edge there. Two edges of one side whose routes cross change places, or are routed in the other order, until none does. The maze search then runs between the given ports.
  - `maze`: the router of 0.9 (every edge searches its own way and takes any free spot of a side).
- **A point where a route crosses an outline** (`ports`): the frame / container gets a connection point `x<edge>_<n>` on its outline where an edge crosses it. The route's own geometry is unchanged.

### Changed
- **`ports` is the default router.** Edges no longer bunch on one spot of a block side (`maze` put ends 0.05 in apart and bent the data path around them).
- **A long route carries its label at the sink end** (both routers): on a route longer than 6 in the whole label lies within 1.5 in of the arrow head, beside a horizontal piece where there is one. A reader at a block sees what arrives there; before, the label sat on the longest piece, which on a long wire is far from both ends. One label per wire: a connector has one text. Shorter routes keep the label on their longest piece. A label is never farther than 0.3 in from its own wire.
- **An edge label never lies on a block, a container title, a strip label or another label** (both routers) while its route has a spot clear of them; among the clear spots, one no edge crosses. Before, a block counted like three crossed wires, so in a crowded channel the label could land on a block's own text. A long route whose head has no clear spot takes the nearest clear one further back. Two labels that would still overlap are placed together: of two short edges side by side one label goes left of the pair and one right, or they are staggered along their wires, each beside its own wire.
- **`check` D011 reports an edge label that lies on a block** (error). No rule saw it before: D004 judges schematic texts, D011 judged label against label only.
- The title rectangle a route keeps off is as wide as the title is drawn (`style.font_size` above 10 pt made it wider than the rectangle).

### Decision record
- ELK's layered algorithm (elkjs 0.12.2) was evaluated as the engine for ports, routes and labels. It cannot keep given box positions (fed with ours it moved columns by 0.4 to 12.7 in on the test pages), and its port order gave the same routes as the plugin's own port assignment on every test page, so no dependency was added: the plugin stays pure Python.

### Migration
- A lanes / flow page is drawn by `ports` from now on, so its routes and label spots differ from 0.9. Set `router: maze` (or `--router maze`) to keep the 0.9 routes; with `maze` only the label of a route longer than 6 in and a label that lay on a block or text move, and on a page with `style.font_size` above 10 pt a route may go round a container title it ran through.
- Nothing to install.

## [0.9.1] - 2026-12-19

### Added
- **`render --doc D --page N --out X.png [--dpi N] [--raw]`**: the page drawn by LibreOffice, a reader that is neither Visio nor this plugin. It is a second opinion beside `preview` (which draws the document model with the plugin's own code and so cannot see a file that is wrong for other readers), never a replacement, and no other command uses it. It needs `soffice` (or `libreoffice`) and `pdftoppm` on PATH and exits 3 with a message naming the missing one. LibreOffice reads the stored XML and evaluates no formula: a connector Visio has not routed yet is drawn as its master's placeholder, and line jumps, theme effects, exact text metrics and fonts the machine lacks are not there. A temporary copy is corrected for two things libvisio 0.1.7 misreads in files Visio itself saves (`TextBkgnd` 0 painted black; an emptied text showing the master's placeholder text); `--raw` renders the file as it is.

### Fixed
- **A generated .vsdx is readable outside Visio.** The package's relationship and content-type parts were written with a namespace prefix (`<ns0:Relationship>`). Visio resolves the prefix; LibreOffice matches the element name as written, found no master behind any shape and no page after the first, and drew a generated page as text on an empty sheet (after the stored-value pass: each box as a triangle of its three local rows). They are written with a default namespace now, as Visio writes them. What Visio shows does not change.
- **A formula built on a theme value keeps its stored value.** `THEMEVAL()` was evaluated as 0, so the Connector style's text background (`THEMEVAL("BackgroundColor")+1`, stored white) was stored as 1 = colour 0 on a span or an arrow that does not clear it: a black box behind its label for every reader that does not recalculate.

### Changed
- The using-visiowork skill: `render` is the second look at a generated page where LibreOffice is installed; `preview` stays the first.

### Migration
- None. Regenerate a document to make an existing generated file readable outside Visio; a file Visio has saved once already is.

## [0.9.0] - 2026-12-19

### Added
- **`layout: flow`** (small block diagram; the default when no block has a `cell`): the positions come from the wiring instead of a hand-filled grid. Columns are the longest-path layers of the data edges; the longest data chain is the main row; a parallel data branch sits right under it, a control block above the block it talks to, the safety collectors on a bottom row of their own. An outside box stands level with the blocks it is wired to (inputs left, outputs right), so its wire is one straight piece. A block is as wide as its text. Every edge, the frame's own included, gets a stored orthogonal route (`routes: fixed`). A spec with `cell` on every block builds on the grid as before.
- **`show_id: blocks`**: the id line on blocks only; an outside box shows its name alone.
- **Edge `color:` / `weight:`**: one edge in its own colour and weight (a path to point out).
- **Container `frameless: true`** (`layout: lanes`): a group that only sets its blocks side by side, no box drawn.
- **`block style` lists the container names of the reference page**: a Visio container keeps its name in a heading sub-shape inside the group, which a top-level read of the page does not see.

### Fixed
- **A legend line sample is one line.** It was a flat box, whose top and bottom edges lie on each other, so a dashed sample (shared / gated / control) read as a solid line and the legend did not explain the dashes on the page.
- **An edge keeps square corners**: `style.rounding` rounded the connectors' bends too; it is for boxes only.
- **A gated block's condition tag sits on top of the block's top edge** where the block is as wide as its text (`flow` / `lanes`): inside the corner it lay over the block's own text.

### Changed
- The drawing-block-diagram skill: a small page is drafted without cells (`layout: flow`); a note says what the block does in the reader's words, never an internal signal name; what the user's reference drawing shows is drawn, and anything left out is reported, not decided silently.

### Migration
- None for existing specs. A small spec that leaves `cell` out of every block was an error before and now builds with `layout: flow`.

## [0.8.0] - 2026-12-19

### Added
- **`layout: lanes`** (large block diagram): columns are the hierarchy, rows are the lanes. `lanes:` declares global rows, top to bottom; every lane sits at one height across the whole page, so a data path whose blocks are in one lane row is one straight horizontal line through every container it crosses. A container is a column (`cell: [0, col]`) that spans the lanes its blocks use, and draws its own strip of a lane (the lane's fill, a label) with `lanes: {lane: label}`; a block takes `lane:`, `cell: [row, col]` and `rowspan`. The blocks of one slot sit on one vertical axis in every lane; two things may share a slot when they use different lanes. A block is as wide as its text, so no text wraps.
- **Stored routes: `routes: fixed`** (the default with `layout: lanes`, `--via vsdx`). Every edge between two blocks gets an orthogonal route on a 0.05 in grid that enters no block: a maze search per edge, data edges first and short before long, a bend, a crossing, a shared track and a crossed title each at a cost; a data edge leaves and enters on the sides that face its flow, a control edge at the top or bottom. Each end is glued to its own connection point on the route's end, the route is the connector's Geometry (`ConFixedCode` 2), and the label is placed beside its own wire, off every block, label and other edge. New op `route`. `routes: visio` and `--via com` leave routing to Visio as before.
- **`style:`**: the look of a page, instead of the plugin's own: `rounding`, `line_color`, `line_weight`, `font_size`, `label_size`, `edge_weight`, `bus_weight`, `arrow`, `control_color`, `control_pattern`, `container_fills` (by nesting depth) and `classes` (`name: {fill, label}`). A block / container takes `class:`; the legend lists the classes used. Shape Data `BkClass` / `BkFill` record the declared fill: B011 checks a shape against it, B006 expects the class in the legend.
- **`block style --doc REF --page N`**: reads a reference page's look (rounding, outline, font size, edge look, fills by use with example texts) and prints it as a `style:` block. A team's own drawing is the standard for a new page beside it.
- **`show_id: false`**: a block's text is its name (+ note); the id stays in Shape Data (`BkShowId` 0).
- Containers take `class:` and `dashed: true`.
- The preview draws a block edge's arrow head, and its label where a stored route places it.

### Changed
- The drawing-block-diagram skill: on a large page drawn from design documents, the control wires come from each module's critical-interface section and the integration wiring lists, listed before drafting; a reference drawing of the user's sets the look and the arrangement, and the result is compared with it by numbers.
- The edit commands refuse a page built with `layout: lanes` or a `style` (they draw the plugin's own look and grid): change the spec and build again.

### Migration
- None: a spec without the new keys builds as before.

## [0.7.0] - 2026-12-18

### Added
- **A large block diagram nests up to 5 container levels** (`block build`, R14 / B009). A hierarchy such as chip > subsystem > layer > module > unit fits on one page: a container may sit in a container down to `MAX_CONTAINER_LEVELS` = 5 levels, a block in the innermost one (B009 now reports only past 5). A block below depth 0 keeps the grandchild size (1.4 x 0.6 in); containers are drawn parents behind children at every level.
- **Partitions side by side: `bands_dir: columns`** (large only). Bands are vertical strips left to right in declared order, every band as tall as the tallest, the band name in a strip along its top; the band shape carries Shape Data `BkBandDir`. `block add` / `move` that grows a container keeps its column band around it (the band widens sideways, refused when it would run into the next band; every band takes the same new height; the label strip stays on top). Default `rows` is unchanged.
- **`show_control: true`** (large only): the control layer is visible and printed on a large page, for a figure whose sideband / control wires are part of the point (default unchanged: a large page shows the data layer only).
- **A container takes `link:`** (large): the container box gets `BkLink` and a hyperlink to the page that draws its inside, as a block does; B010 checks it the same way.

### Changed
- **A container that holds a container sizes each column / row to its own children** (large layout). One wide child no longer widens its narrow siblings (blocks beside it included), nor every level above them. Such a container's `BkGrid` lists its tracks after the pitch (`x0,y,px,py|col offsets|row offsets`, `/`-separated, relative to its lower-left corner; past the last track the pitch continues), so `block add / move / align / relayout` land on the drawn columns and rows; a container of blocks only keeps one uniform pitch, as before.
- **The legend steps aside instead of blocking an edit** (`block add` / `move` growing a container into it): it moves right, past the boxes level with it, and the page widens. Growth into any other box is still refused.

### Fixed
- **An unrouted connector reads with no route** (`--via vsdx` read): a dynamic connector Visio never routed has no Geometry of its own, and used to read back the Dynamic connector master's cached placeholder bend as its route, so the route rules (B005 and kin) judged a path that does not exist. It now reads with empty `verts`, reported as unchecked (B014), as the reader always documented.

### Migration
- None: existing pages and specs build and audit as before (`bands_dir` defaults to `rows`, `show_control` to false). Rebuild a large page to get the tighter column sizes.

## [0.6.12] - 2026-12-17

### Fixed
- **A label no longer wraps in Visio, not even inside a word** (`wave import`). A span label shape (Role `WaveSpanLabel`) and an arrow label's text block (`WaveEdge` `TxtWidth`) were as wide as visiowork's own estimate of the text (0.55 em a character + 0.08 in): narrower than Arial's real widths for capitals and wide letters, and than the shape's own 4 pt + 4 pt margins, so Visio broke a label over two lines (split inside a single word) while `check` and the preview, using the same estimate, saw one line. The label shape's `Width` and an arrow label's `TxtWidth` are now the formula `GUARD(TEXTWIDTH(TheText)+0.02 in)` (Visio sizes them to the text it composes; TEXTWIDTH counts the margins), with 4 pt margins written on the arrow label. The estimate that places labels, sizes the stored values (the vsdx writer evaluates TEXTWIDTH with it) and drives the preview and `check` is now Arial's advance widths times 1.15, never below the old one (`visiowork.textw`); a group tag counts Arial Bold. A label placed on two lines carries an explicit line break instead of relying on a narrow box; readers (`wave readback`, `check`, `wave_label`) read it as one line.
- **A span label's leader is glued: it follows the label** (`wave import`). The leader joining a label placed away from its span was a Text shape drawing a line as its own geometry: moving the label left the line behind. It is now a 1-D line (the `WaveEdge` master: no arrowheads, no text, 0.5 pt grey; Shape Data `Role` = `WaveLeader`) glued at its begin to a connection point `ld` of the label shape and at its end to a connection point of the span's waveform cell (`PAR(PNT(...))` glue formulas + Connect rows, as arrows and spans glue), so moving the label, or the diagram, keeps it attached. Label placement is unchanged. Arrow rules (D010, D013, D020), the lint wave rules and `wave readback` skip leaders; the preview and D021 read a leader from its drawn ends, a page built before 0.6.12 (Text-shape leader, ends in Shape Data `X0`..`Y1`) still reads.

### Migration
- Re-import (`wave import`) waveform pages: pages built before keep fixed-width labels (that may wrap in Visio) and unglued leaders until re-imported.

## [0.6.11] - 2026-12-17

### Added
- **A lane can say what it is in the explanation: `"role": "request"` (the cause) or `"role": "output"` (the effect)** (WaveDrom lane key, `--roles NAME=request`, Python `lane.role`). `request` is a new role (it gives the lane no colour); every role round-trips through the WaveDrom codec, is stored on the drawn lane as Shape Data `Role` (only when the source sets one) and is read back by `wave readback`.
- **W014 (warn): the page shows effects but no request.** A page with spans whose request lanes all stay idle (no edge: no change of value, no clock cell, no lead edge) inside the drawn window: the page that explains an event lost its cause (a window cut after the request, or the wrong lane marked).

### Changed
- **No text has a text background** (`wave import`, `block` build / edit). Span labels (`Text`, Role `WaveSpanLabel`: white since 0.6.8), spans (`WaveSpan`) and arrow labels (`WaveEdge`) inherited or carried a white box behind their text, as did a block diagram's edge labels (dynamic connectors: Visio's default label box); all are now written with `TextBkgnd` = 0. Label placement already keeps span and arrow labels off the traces, so they read the same without the box (D014 stays clean); a block edge label now sits on its edge's line without a gap. The preview never drew such a box.

### Fixed
- **A span label on a crowded lane group lands on a free spot again** (`wave import`; regression from 0.6.10). Keeping span labels inside their own lane group left some labels with no free spot next to their span (in a group of clocks, toggling lanes and buses), and they fell back to "centred on the span", lying over its traces and running past its ends over a signal edge (D014, D011 / D021 errors on pages with two IP blocks). After the searches next to the span (and the room under a diagram's last lane), a label now takes the nearest free flat stretch on ANY row of its span's own group, farther and farther along time, on one line else two, joined to the span by a leader; for a span touching another, on its own side first, then either side. Only a group with no free flat stretch at all still falls back to centred on the span.
- **D027 accepts a leadered label lanes away on its own group's rows** (Shape Data `Leader` = 1, the box on rows of the span's lane group only): the group tag says whose event it is and the leader says which span. A label lanes away without a leader, or one on a row of another lane group (leader or not), still warns.

### Migration
- Re-import (`wave import`) waveform pages built with 0.6.10 whose check reports D011 / D014 / D021 on span labels.
- Re-import (`wave import`) waveform and block pages to drop the text backgrounds (pages built before keep them until re-imported).
- Mark the cause lane of an explaining page `"role": "request"` (and the effect `"role": "output"`) so W014 can tell when the drawn window misses the request.

## [0.6.10] - 2026-12-17

### Fixed
- **A span label stays on its own lane group's rows** (`wave import`). On a diagram with lane groups (a group tag left of each run of lanes), a narrow span on a group's second lane whose own rows held no free spot for its label (the lane above is the group's clock, the lane below a bus) took the free side of the previous group's last lane, joined by a leader: the reader took the label for an event of the other group. Every placement stage now keeps a span label off the rows of any lane group its span does not cover: right above / below its rows only where that row belongs to its own group, the leader search only inside the group, the last-resort spots above / below only inside it (else centred on the span in its rows). Diagrams without groups place labels as before.
- **D027 also warns a span label on another group's row**: a label within a lane of its span (the old test) that reaches more than 0.02 in into a row of a lane group the span does not cover. Same rule id: it is the same fault D027 reports (a label that reads as a note on a lane the span does not cover), seen through the group tags.
- **Two spans that touch read as two** (`wave import`, preview). Two spans on one row, the first ending where the second starts, in one colour, drew as one block, their two labels pointing into it (the leaders could cross). Such spans now get a thin outline (0.5 pt) in the master's darker shade of their fill (Visio and the preview), so the shared boundary shows; spans that touch nothing keep the plain look. A touching span's label is first sought centred over its own span (it may overhang the span it touches by the usual 0.1 in), and never centred over or past the span it touches: each label sits over, or on the outer side of, its own span.

### Migration
- Re-import (`wave import`) waveform pages to get the moved labels and the outlined spans. Pages built before read and preview as before; `visiowork check` may now warn (D027) on their labels that sit on another group's row.

## [0.6.9] - 2026-12-16

### Fixed
- **A waveform diagram can be selected and moved by clicking its frame** (`wave import`). A diagram's control shape D (the shape that holds Unit / NameCol and its lanes' registry, the box the lanes sit in) was drawn with no line and no fill, so nothing of it could be hit: every click on a diagram landed on a lane block or a cell (list members, which do not move on their own; a lane dragged alone snaps back), and the only way to move a diagram was to lasso it. D now has a thin light-grey solid frame (0.5 pt, `#bfbfbf`) on its own outline, 0.1 in outside its lanes, and still no fill, so it never takes a click meant for a cell inside it. A click on the frame line selects D (the whole diagram); dragging it moves the lanes (each lane follows D by its own position cells), their names and cells, and every span and arrow (both ends glued to cells of the diagram). One frame per diagram: the lanes have none (a lane moves only with its diagram; to reorder or remove one use its right-click `visiowork ▸` menu or `wave add-lane` / `wave delete-lane`).
- **What a frame drag leaves behind:** the text shapes around a diagram are not glued to it: the IP block title above it, the group tags left of the lanes, the span label shapes (in front of the page since 0.6.8) and their leader lines, the time ruler and the note under it. To move a diagram with everything around it, lasso it as before (a lasso takes the whole diagram, frame included); a frame drag is for moving the waveform itself. Why not make those shapes follow: D is the lanes' registry, not a Visio container, and making it one (members kept inside its box, the box resized to them) would fight the formulas that size D from its lanes and place the lanes from D's corner; that is a stencil change that cannot be built or verified here without Visio.
- Nothing written next to the frame crosses it: a group tag that would straddle the frame's left edge (a diagram whose longest lane name fills the name column) is moved just left of it (the tag column widens to hold it); an IP block title is centred above the frame (a bottom margin of 0.1 in), no longer touching it with its descenders; a span label in the row of room under the last lane (Shape Data `LabelAt` = below, 0.6.4) sits below the frame instead of across it (the row between the frame and the ruler is the same height, so the page does not grow); the ruler's `ns` unit sits right of the frame's corner.
- The preview draws each frame (D's top-left corner, its margin around its live lanes) behind the lanes, and centres a text box's text between its top and bottom margins as Visio does. `visiowork check` reports nothing about the frame.
- The ops schema (`schemas/ops.schema.json`) lists `set_cells`, which the frame uses.

### Migration
- Re-import (`wave import`) a waveform page to get the frames. Pages built before keep frameless diagrams (select them with a lasso) and read, check and preview as before.

## [0.6.8] - 2026-12-16

### Fixed
- **A span label can be clicked and edited in place** (waveforms). 0.6.6 made the label the WaveSpan's own plain text, but a span is sent to the back (its translucent fill sits behind the waveform), so every lane / cell / diagram shape drawn after it is hit first: clicking the label selected the cell under it and double-clicking edited that cell's value. `wave import` now draws the span with no text and its label as a separate text-only shape: a `Text` master shape (Shape Data `Role` = `WaveSpanLabel`), no fill and no line, so Visio hits it only on its text and it hides no cell elsewhere from a click. It is drawn after everything else on the page (after every block of a multi-block page), so it is in front of every shape, and it is linked to its span by Shape Data `LabelKey` (the same value on both: a hash of where the label is drawn, the span's lanes, times and label; a key rather than a shape id, because the build's ops name shapes before they have ids). It sits exactly where the span's text block put the label (same centre, width and height), in the span label look: Arial, the page's one span-label size, black, centred, 4 pt margins, a white text background (the span master's). The span keeps its text-block cells, empty. Why not bring the whole span to the front: its fill would then cover the cells it shades and take their clicks. Why no new master: the stencil cannot be rebuilt without Visio, and the existing `Text` master (already used for titles, notes and leader lines) does the job.
- The label shape's text is the label everywhere: `wave readback`, `visiowork check` (D011 / D014 / D021 / D025 / D027 and every message naming a span) and the preview read it, so an edit made in Visio wins. When a span has no label shape (deleted by hand, or a page built before 0.6.8) or its text is empty, they fall back to the span's own text (pages built by 0.6.6 / 0.6.7), then to Shape Data `Label` (pages built before 0.6.6, label shown by the master's field). Deleting the label shape therefore does not remove the label from readback / check (Shape Data `Label` still holds it); clear `Label` too to drop it. The label shape does not follow its span when the span is re-glued or cells are inserted (a leader line never did either); D021 reports a label left off its span's time range. D025 (a span label under the fill of a span drawn in front of it) judges the label shape's own place in z-order: in front of every span, it is never covered.
- Arrow (WaveEdge) labels are unchanged: each arrow is drawn after every cell of its diagram and nothing drawn after it overlaps its label (checked on a two-block page), so a click on an arrow label already selects the arrow and a double-click edits its text.
- The vsdx writer caches the font name for a `FONT("...")` formula (as Visio does), so the preview and checks read the label shape's font.

### Migration
- Re-import (`wave import`) a waveform page to get clickable span labels. Pages built before keep the span's own text (0.6.6 / 0.6.7) or the field-driven label (older) and read as before. The preview of a re-imported page is unchanged.

## [0.6.7] - 2026-12-16

### Changed
- CI runs the test suite in parallel (`pytest -n auto`, pytest-xdist added to the `dev` extra) and caches pip downloads. The same tests run; locally the CI selection takes 2 min 23 s on 4 workers instead of 6-9 min serially on the runner.

## [0.6.6] - 2026-12-16

### Changed
- **Span and arrow labels are plain text you can edit in place** (waveforms). A WaveSpan / WaveEdge showed its label through a text field bound to Shape Data `Label`; Visio treats a field as one atomic object, so double-clicking the label and typing did nothing useful. `wave import` now writes the label as the shape's own plain text (still storing Shape Data `Label`, same value), so a double-click opens ordinary text editing. The shape text is the label everywhere: readback (`wave readback`), `visiowork check` (D011 / D014 / D021 / D027 and the messages naming a span or arrow) and the preview read it, so an edit made in Visio wins. When the text is empty they fall back to Shape Data `Label`, so pages built before 0.6.6 (label shown by the master's field) read as before. Font, size, colour and the label position the builder computes are unchanged (the generated page differs only in the two shapes' text; the preview is pixel-identical). The stencil masters keep their field (a WaveSpan / WaveEdge dragged straight from the stencil still shows `Label`); only the drawn shapes carry plain text. Waveform cells (double-click edits their value) and schematic names (still field-driven) are unchanged.

### Migration
- Re-import (`wave import`) a waveform page to get editable span / arrow labels; pages built before keep the field-driven label (still read correctly).

## [0.6.5] - 2026-12-15

### Added
- **A lane can mark its name as an intentional rename of its `src`** (waveforms). WaveDrom / JSON lane key `"alias": true`, Python `Lane.alias = True`; stored on the drawn lane as Shape Data `Alias` = 1 (written only when set, like `Runs`) and read back from the drawing, so it round-trips. W006 (lane name differs from the last segment of `Src`: renamed signal?) skips such a lane, so a document whose lanes are renamed on purpose (`data (valid)` for `tb.pipe_core.data`, `clk_a` for `tb.clk_x`) no longer drowns its real stale-name warnings. Named `alias` because the lane's name is an alias of the signal its `src` names; a boolean rather than a second name string, because the `src` already holds the real name. Stored as Shape Data (like the lane's other per-signal values `Src` / `Async` / `Runs`) rather than a User cell, so it can be set by hand in Visio's Shape Data window.
- **New check W013** (info): a lane marked `alias` whose name equals the last segment of its `Src` anyway. The mark is unneeded and would keep W006 quiet once the signal really is renamed. Info, not warn: it is harmless today.
- **New check S024** (warn, schematics): a free text label (spec `labels:`) whose text is exactly a name the same page / scope already shows for an instance or a net (a part's name, a module / black-box title, a net-label tag, a port), e.g. a free label `reg_a` next to flip-flop `reg_a`: the name appears twice. Exact text only, same page only.

### Migration
- None required. Add `"alias": true` to lanes renamed on purpose and re-import to silence their W006 warnings. Schematics with a free label repeating a shown name may now get S024 warnings.

## [0.6.4] - 2026-12-15

### Fixed
- **A span label stays on its span's own lanes or right next to them** (`wave import`). A span whose rows had no free spot (a bus lane holds no label: its segments are filled, so the span's text behind them would be hidden) got its label from the nearest free spot up to three lanes away, joined by a leader: on a page with two IP blocks, the labels of spans on a block's bottom data lane were drawn three lanes up, on the free side of a flat lane the span does not cover, the leader crossing the lanes between. A label joined by a leader now sits on, or reaches into, the lane row right above / below its span, and a span whose rows hold no flat trace over its time (it has no spot of its own) picks from those neighbour rows before the other labels take them. A span on a diagram's last lane whose rows hold no flat trace over its time (bus / clock lanes) and that finds no such spot has its label centred right below that lane (Shape Data `LabelAt` = below), in a row of room the diagram then keeps under its lanes, above its ruler (the page height grows by that row). **New check D027** (warn): a span label that is neither on its span's rows nor reaching the lane row right above / below them, leader or not.
- **A flip-flop's instance name clears every wire** (schematics, `--via vsdx`). v0.6.1 tried three spots under the part (left / right of the pin's centre line, below-centre) and kept the old one when all three touched a wire, so a register with its EN / clk wires coming up just left of the box, its clr drop down the middle and its Q wire turning down just right of it still had its name on a wire (S023). The name now also drops below its row (0.16 / 0.32 in) and slides sideways (0.05 in steps, up to 1.2 in), taking the cheapest spot 0.1 in clear of every wire, off every part body and inside its module; else one at least 0.08 in clear (the S023 threshold); else the farthest from a wire. The move is recorded as User.InstDX / InstDY (inches right / down from the side's spot), which the preview and S023 read.

### Migration
- None required. A re-import moves span labels that sat lanes away from their span (a page with such a label on a bottom lane grows by one label row); a rebuild moves instance names that sat on a wire. Documents built before may now get D027 warnings.

## [0.6.3] - 2026-12-15

### Fixed
- **`visiowork check` is fast again on long documents.** Every rule re-opened the package and re-drew the preview of every page it judged, so a check parsed the whole .vsdx dozens of times (a 16-page waveform document: about 77 parses, ~8 min). A check now parses the package once (`vsdx.effective.load`, keyed by the file's bytes, so a file rewritten in place is read afresh), draws each page's preview once (`preview.shared_scene`), and reuses master cells and tokenized formulas. The same 16-page document checks in ~26 s (was ~500 s); the output is unchanged.
- **A build's `--check` judges only the page it wrote.** `wave import` / `schem build` / `block build` (`--via vsdx`) re-checked every page of the document after adding one, so building N pages took O(N^2) (page 16 of a 16-page document: ~8 min). It now checks the page just written plus the document-level rules (D005 stencil, D007 page names and titles over every page; block link targets still see every page name), so each build takes the same time whatever the page count. Run `visiowork check --doc` once on the finished document, as before.

### Migration
- None required. `check(path, pages=[...])` is new; `check(path)` judges every page as before.

## [0.6.2] - 2026-12-15

Round-7 review: four defects of `wave import` (WaveDrom JSON with run lanes, lane `marks`, edges, spans; wide pages with two IP blocks each, every block split into clock-domain groups, a reset span over every lane of its group), each seen on a real multi-page document.

### Fixed
- **A span label stays over its span's time range** (item 1). On a waveform the x axis is time, and v0.5.2 could place a label that did not fit inside its span "beside the span in its own rows" -- over another time (a span 191-211 ns labelled "earlier event" drew its text at ~212-238 ns, where the lane had already fallen). A span label now runs at most 0.1 in past either end of its span: inside the span's rows on one line, else on two; else centred right above or below the span's rows over the same time range (Shape Data `LabelAt` = above / below); else in the nearest free spot joined by a leader. With no free spot it is centred on the span: on one or two lines, in its rows or right above / below them, over its time range where it can, clear of the other labels (pushed right only as far as the lane-name column needs). It is never shifted sideways in time. **D021** (error) now also fails a span label whose centre is outside its span's time range, and one that runs more than 0.15 in past either end over a row whose lane changes value there. It accepts a label right above / below its span's rows only when `LabelAt` says so. The old "more than 0.3 in beside the span" rule is gone (superseded).
- **A mark at a fractional time is glued at that time** (item 2). A lane mark at a non-integer base-unit time (`marks: {"a": 200.5}`) named its connection point `nd200.5`, and Visio read `Connections.nd200.5.X` as a row that does not exist: the arrow's ends fell to the page origin (D010 / D020 errors). Connection-point names now hold letters, digits and `_` only (`nd200_5`); a span end inside a cell uses the same naming.
- **A span on a reset lane that never moves covers that lane's row** (item 3). The house style (no `--plain`) widened every span naming only reset lanes to the lanes' OUTERMOST group: on a page of IP blocks split into clock-domain groups, the whole block, and both blocks when each held such a span. A reset span now widens to its reset lane's clock-domain group (its innermost group), and not at all when the reset lane holds one value for the whole window (a span on it is a note on that lane). Every span records the lanes it covers (Shape Data `Lanes`, group-qualified; `Widened` = 1 for a widened reset span). **New check D026** (error): a span whose stored box does not cover exactly the rows of its `Lanes`, or a widened reset span over more than one clock-domain group (a recorded lane the page no longer draws, e.g. renamed by hand, is a warning).
- **No span label is covered by another span's fill** (item 4). A label is its span's own text, drawn with the span. A later span drawn over the same time (a mechanism span over part of a reset span) covered the reset span's label. Every span label is now placed off the box of every span drawn in front of its own. Arrow labels already sit in front of every span; an arrow label with no free spot now keeps 0.1 in from the other labels all round where it can (it kept 0.04 in above / below). **New check D025** (error): a span label under the fill of another span drawn in front of it.

### Migration
- None required. A re-import moves span labels that sat beside their span (now inside, on two lines, or centred above / below it), widens reset spans to their clock-domain group instead of their IP block, and records `Lanes` / `Widened` / `LabelAt` on spans. Documents built with v0.6.0 may now fail D021 (a label beside its span), D025 or D026; D026 skips a span without `Lanes` (built before 0.6.2).

## [0.6.1] - 2026-12-15

### Fixed
- **A flip-flop's instance name keeps clear of the wires** (schematics). The name was always put 0.06 in left of its clr / set wire (User.InstLeft), and the last piece into a net's trunk-end pin is one straight vertical, so on a clr pin ending its net's trunk the name sat right beside the red reset drop and read as a label on it. After the stored routes are written (`--via vsdx`), each flip-flop's name keeps its spot when no wire runs within 0.1 in of it, else moves left (0.12 in off the pin's centre line), right, or below-centre, the first that is clear (User.InstSide records it; the preview and the lint read it). **New lint S023** (warn): an instance name within 0.08 in of a wire. The COM path (`--via com`, Visio routes) keeps the builder's spot; S023 reports it there.

### Migration
- None required. A rebuild (`--via vsdx`) moves a flip-flop's name that sat beside a wire; older documents may now get S023 warnings.

## [0.6.0] - 2026-12-15

### Changed
- **The repository is public and was rebuilt from one de-identified commit** (2026-12-15). Examples and test data use made-up names only: the block-diagram examples (`skills/drawing-block-diagram/example-small.yaml`, `example-large.yaml`) now draw `pipe_core` with `stage_in`, `check_unit`, `fill_unit`, `alarm_hub`, `stat_regs` (the hierarchy example: `check_grp`, `alarm_grp`, clocks `clk_core` / `clk_alarm`); the fixtures built from them were renamed to match (their PNGs are now the visiowork preview of the renamed `ref.vsdx`; `scripts/make_vsdx_ref.py` regenerates the Visio export).
- **Privacy guard** `tests/unit/test_privacy.py`: no in-house IP name, consumer module name, e-mail address or working-state path in any tracked file (the XML inside drawings included); see `CLAUDE.md`.
- **CI runs once per commit** (`.github/workflows/ci.yml`): on pull requests (the PR's merge commit is tested) and by hand; a new push to the same PR cancels the older run.

- **auto-tag skips an `[Unreleased]` CHANGELOG heading** (`.github/workflows/auto-tag.yml`): it said so in its comment, but failed instead ("does not name X.Y.Z").

### Migration
- A document or script that built the block examples by their old block names must use the new ones.

## [0.5.2] - 2026-12-14

Round-6 review: a blind review of a 16-page waveform document built with v0.5.1 (`wave import` from WaveDrom JSON: run lanes, lane `marks`, edges, spans; 27-28 in pages, two IP blocks per page, each split into clock-domain groups, a reset span over every lane of its group).

### Fixed
- **A span label sits on its span's own rows** (item 1). It used to fall back to the lane just above / below the span, or to the band on the span's edge, so a reset label was drawn on another group's lane (and ran into the lane-name column), a two-lane span's label sat on the lane below it, and a one-lane span's label sat on its neighbours. Now the label goes inside the span's rows (one line, else two), else beside the span in its own rows (horizontally adjacent, at most 0.3 in off; past the span only over a flat stretch of the row), else in the nearest free spot joined to the span by a short leader line (a Text shape, Role `WaveLeader`; the span records Shape Data `Leader` = 1). No label is placed left of the waveform (in the lane-name column).
- **D021** (error) now fails a span label outside the vertical extent of its span's rows unless a leader joins it to the span, and one more than 0.3 in beside the span (it used to accept any label overlapping the span's time range). **D011** (error) fails a span or arrow label reaching into the lane-name column, and a span label running past its span over a signal edge (item 2). The old D011 warnings "wider than its span and drawn over it" and "away from its span's lanes" are gone (superseded by these errors).
- **Arrow legs keep clear of the traces** (item 3). The gap leg of an elbow runs in the band between two lanes where their traces are farthest apart (midway between the upper lane's lowest and the lower lane's highest line over the leg), and when every simple elbow would put a vertical leg on another lane's edge (an arrow from or to a clock edge), the arrow jogs: across in the gap next to its source to a time clear of every edge, down / up there, across in the gap next to its target (`Route` `|-|-|`). Two arrows leaving one node no longer count as running along each other. **D023** now errors on a level leg within 0.06 in of a trace for over 0.3 in and on a vertical leg within 0.03 in of another lane's edge (the 0.12 in / 0.05 in warnings stay).
- **An arrow label stays out of a span that is not its own** (item 4): it avoids every span holding neither of the arrow's ends, and the lane-name column. **D021** (error) fails an arrow label inside such a span.
- **Lane names scale with the page** (item 5). They were 10 pt on a 28 in page (about 6 pt on paper; ~4 pt on letter). They now grow with the same print-scale rule as the annotation text (10 pt x page width / 17 in, at most 2x), and the name column widens to hold the longest one. **One span-label size per page**: 9 pt at print scale, or every span label at the 8 pt print floor when one fits its span only at the floor (they used to shrink one by one: 11.9 / 12.8 / 13.2 pt on one page). **D014** (warn) reports a lane name under 8 pt at print scale and a page whose span labels come in more than one size. The preview draws lane names at their stored size, and draws leader lines.

### Migration
- None required. A re-import moves span labels that sat outside their span's rows (beside the span, or with a leader), re-routes elbow arrows, and enlarges lane names (and the name column) on pages wider than 17 in. Documents built with v0.5.1 may now fail D011 / D021 / D023 errors where a label or an arrow leg sat as described above. `wave import`'s page layout (`build.layout`) now also returns the name column; `build.page_ops` widens the name column by default (`name_col` given: kept).

## [0.5.1] - 2026-12-14

Round-5 review: a blind review of a 16-page waveform document built with v0.5.0 (`wave import` from WaveDrom JSON: run lanes, `marks`, edges, spans; ~27 in pages, two IP blocks each).

### Fixed
- **A span label stays attached to its span** (item 1). A label that did not fit inside its span was moved *beside* it (right, then left, up to 0.8 in plus its width away), so a reset label was drawn over the time after the release, and "lost" / "phantom" notes floated over another signal. Now a span label goes inside its span when it fits there: at its size, shrunk to the 8 pt print floor, or wrapped to two lines (its lanes, or the lane just above / below within the span's time range); otherwise it is centred over the span's own time range in the lane just above or below it (overhanging it, never over its own rows); else on the span's edge in the band between lanes, lifted clear of the span's rows. It is never moved sideways past the span's ends. An arrow label is kept within 0.25 in of its own arrow (the fallback now sits right beside one of the arrow's legs, also for elbows, instead of at the straight-line midpoint). The preview wraps a two-line label as its stored text block does.
- **New check D021** (error): a span label whose box does not overlap its span's time range, or an arrow label more than 0.25 in from its arrow.
- **Every exact-time page gets its ruler** (item 2). `--ruler auto` drew a ruler only on a page with a run lane, so a VCD page whose lanes all happened to sit on their clock grid (a window starting on a clock edge, every signal synchronous: no run lane) got none, while the other pages had one per block. Auto is now also on for a page with a VCD window (`window_ns` / `vcd`). Each diagram records Shape Data `Ruler` (1 / 0). **New check D022** (warn): a diagram with exact times (run lanes or a VCD window) and `unit_ns` but no ruler under it, unless built with the ruler off.
- **Elbow arrows no longer read as waveform** (item 3). The `|-` elbow ran its long level leg at the target lane's mid-row, 0.12 in above its low line, in the master's red, the same as a red lane: it read as that signal stepping up. An auto / elbow arrow now picks, among `|-`, `-|` and `|-|` (down / up at the source time to the gap between two lanes, across there, down / up at the target time), the route with the least length inside a lane's level band near its trace or within 0.05 in of a trace's edge (not along another arrow). Arrows are drawn in an annotation colour no lane on the page uses (purple, else dark magenta / teal / dark grey), or the source's new `visiowork.edge_color`. **New check D023** (warn): a level leg inside a lane's level band within 0.12 in of its trace for over 0.3 in, a vertical leg within 0.05 in of a trace's edge for over 0.1 in (the rows of its own ends aside), an arrow in a lane trace's colour.
- **Spans never hide a trace** (item 4). Every span now stores its own translucent fill (`FillForegndTrans` 0.5, not only inherited from the master) and stays sent to the back. **New check D024** (error): a span drawn in front of a waveform cell it covers (page order = z order).
- **Two annotations in one row are placed apart** (item 5). A band label (no free spot) was only kept off other band labels, so it could sit on a span or arrow label placed in a free spot; it now steps clear of every label placed so far. Every label keeps 0.1 in beside another in its row. D011 also warns about two labels closer than 0.1 in in one row.
- D011 reports a label wider than its span only when it is drawn over the span's own rows, and D014 judges a wrapped label by its font size.

### Migration
- None required. A re-import changes the look of pages with long arrows (gap routes, purple), spans whose labels did not fit, and VCD pages without run lanes (a ruler; `--ruler off` keeps them without). Older documents may now get D021 / D022 / D023 findings.

## [0.5.0] - 2026-12-14

### Added
- **Arrow ends at their exact time: lane `marks`** (round 4, item 1). A WaveDrom node can only name a cell, and an arrow end was glued to the node cell's start, so a mark inside a long run cell was drawn at that run's start (a "no event" arrow meant for 381 ns landed on an edge at 374 ns). A lane now takes `"marks": {"n": 381}` (node letter -> time in base units, any lane): the arrow end is glued to a connection point at that fraction of the cell, mid-row. Every WaveEdge records its end times (Shape Data `T0` / `T1`; `N0` / `N1` for a mark node), readback restores the marks, and the WaveDrom emitter writes them. A mark that repeats a node letter is refused.
- **New check D020** (error): an arrow end drawn more than 0.02 in from its mark time, or glued to a cell that does not hold it.
- **Elbow arrows** (item 4). An arrow over 3 or more lane rows is drawn as an elbow instead of a long diagonal: down / up at its source time, then across to its target (`|-`), or across first (`-|`) where that would run along another arrow. WaveDrom's own `-|` / `|-` / `-|-` shapes (they used to be drawn straight) are always drawn orthogonal, and `~` rounds the corners; `->` / `~>` keep their arrowheads. `visiowork.edge_route` / `wave import --edge-route auto|straight|elbow` picks it (default auto). The corners are WaveEdge Geometry rows written as formulas of the glued ends, so they follow the cells (new op `geometry`; Shape Data `Route`).
- **Time ruler** (item 5). A thin ns axis (ticks at a round step, labels at least their width apart, the VCD time `window start + t * unit_ns`, an `ns` unit) under each waveform diagram. On by default for a page with run lanes (exact times); `visiowork.ruler: true|false` or `wave import --ruler auto|on|off`. Needs `unit_ns`. Shapes: Text with Role `WaveRuler` (axis and ticks) and `WaveRulerTick` (Shape Data `Ns`).

### Changed
- **Labels in a free spot, clear of arrows** (item 2). Every arrow's path is computed before any label is placed, and no span or arrow label is placed across one. A span label that fits its span sits inside it (its lanes, then the lane above / below); a label wider than its span goes beside it (right, then left, in its lanes or the one above / below) instead of hanging over it. An arrow label sits near the middle of its arrow's longest leg.
- **Readable text at print scale; group tags next to their lanes** (item 3). A page wider than 17 in prints scaled down, so span / arrow labels (9 pt), group tags (9 pt bold) and ruler labels (8 pt) grow with the figure width / 17 in (at most 2x): about 9 pt on paper on a 27 in page, where they came out 5-6 pt. Each group tag is right-aligned next to its lanes' longest name (a nested group's tag between its lanes and the outer one), not at the far left; the tag column and the page origin widen to fit.
- **D014** also warns about a span / arrow label crossed by an arrow, and about a span / arrow label or group tag under 8 pt at print scale (the page printed 17 in wide).
- **D011** judges the labels where their stored cells put them: a label wider than its span drawn over it, two overlapping labels (span or arrow), a span label away from its span's lanes.
- The preview draws an elbow arrow's every leg and a group tag at its stored size and alignment.

### Migration
- None required. Without `marks` an arrow end stays at its node cell's start. Long arrows are now elbows (`--edge-route straight` keeps the diagonal), run-lane pages get a ruler (`--ruler off`), and pages wider than 17 in get larger annotation text, so a re-import changes those pages' look. The COM path (`--via com`) has the new `geometry` op in vw.ps1 but it has not been run against Visio yet.

### Fixed
- **D012 no longer counts a bend as a pin.** A bend waypoint of a `jog_x` / `via` / `branch_via` net (invisible, Shape Data Role = Bend, the net's connectors glued through it) was taken for a part / port pin. So every corner counted as wire end + wire begin + pin = 3 branches and was reported as "3 wire branches meet ... without a junction dot". A `jog_x` net gave 2 such errors, and real comparison documents gave about 150. Bends are now passed through like corners. A genuine T without a dot (two wires on one real pin, or a wire ending mid-wire of its net) is still an error. D015 / D019 never read glues and were not affected.
- **D012 finds the T-junctions it missed** (round 3, item 4).
  - **A pin now counts as a branch:** two wires of a net on one part or port pin read as a T, for example the inner fan-out of a module or black-box port. They used to count as 2 and pass.
  - **A wire ending or turning on another net's wire** is reported. It reads as a connection between the two nets, the dot-less T a reviewer saw near a black box and inside an expanded module. A plain crossing is fine.
  - **Pieces of one signal** (`toggle_s` / `toggle_s [fb]`) count as one net.
- **Different nets keep a gap** (round 3, item 5). The stored-route pass now treats another net's parallel run within 0.1 in, or a contact with another net's wire away from a crossing, as a fault, and offers columns / rows 0.15 in beside the nearby wires. A clk riser no longer runs 0.02 in beside a reset drop. **New check D019:** two different nets' parallel wires closer than 0.05 in (error: one doubled wire) or 0.1 in (warn).
- **An arrow is never dropped silently** (round 3, item 3).
  - Two marks on one instant (a run written twice by float noise, 230.2 then 230.20000000000002) made a zero-width cell, and one of their nodes was lost. Such runs now merge into one cell, and an edge naming the merged node uses the kept one.
  - An edge whose node is on no cell (WaveDrom ignores it) is printed by `wave import` as "edge ... - not drawn" and recorded on D (`EdgesDropped`).
  - **New check D018** (error): an edge of the source the page does not draw.
- **Span and arrow labels get their own clearance and a readable size** (round 3, item 6). A label now sits inside a lane, on the free side of a flat trace: above a low line or below a high one, where there is 0.4 of the row free. It used to sit in the 0.16 in band between two lanes, touching the clock trace and the lane above.
  - **Spans:** in one of the span's lanes, else the lane above or below. Span labels are placed before arrow labels.
  - **Arrows:** next to the arrow, clear of its line.
  - **Size:** 9 pt (lane names 10 pt). The band is the last resort, and a band label shrinks no further than 8 pt.
  - **D014** now also warns about a label within 0.03 in of a waveform line, or under 8 pt.
  - The preview draws the labels at their stored size.
- **The schematic preview draws a part as the file stores it.** It drew flip-flops, sync cells and gates from hard-coded glyphs that ignored their props, so a blind reviewer read a correct circuit as wrong. A DFFE had no EN pin (its enable wire ended in free space), and a `QQN` flip-flop had no QN label, so Q-bar fed back read as Q. An AND2 with `InvertIn=01000000` had no bubble on in2, and a SYNC2 with `ResetValue=1` read CLR. The stored file was right in every case: the geometry sections' NoShow, the label sub-shapes' HideText and the field text already followed the props. The preview now draws every Geometry section whose stored NoShow is 0 (MoveTo / LineTo / EllipticalArcTo / ArcTo / Ellipse) and every label whose stored HideText is 0, with its stored text. So preview, Visio and the props agree, and the body is drawn at its real inset.
- **New check D017** (error): a part's stored geometry section NoShow, label HideText or label field text disagrees with the value its props give (evaluated fresh). Otherwise the file shows another circuit until Visio recalculates it, and other viewers never do. A wire glued to a pin the part hides stays C006.
- **Formula evaluation keeps string cells as text.** `ShapeView` read a `U="STR"` cell such as `InvertIn = "01000000"` as the number 1000000, which shifted the inversion mask. It also gets recalc's string functions (`LEFT`, `MID` ...) where a caller passes them.
- **A span starting in a clock lane's lead keeps its start.** A VCD clock whose first edge comes after the window start draws its lead `[0, phase)` as no cell. A reset span glued on that lane and starting in the lead (603 ns = unit 37, the first edge at unit 60) was glued to the first cell's corner. It then read back from the first edge. D009 missed the reset's fall at the span start, took the release as the cause and reported every change in between (x13). The span's begin is now glued to a point left of the first cell (`cp_add` takes `fx < 0`), and readback accepts the recorded `Start` anywhere in the lead.
- **D016 keeps a small figure's margins.** A short page sized to its figure (2.1 in tall) was warned about. The unused part must now also exceed 2 in.
- **Spans on run lanes read back at their exact times.** Readback took a span's start / end as phase + cell index × period, which is wrong for a run lane (each cell has its own duration). So D009 judged changes before the span: "data_in changes at 7, before the reset edge at 302". It now uses the glued cells' own times.
- **Span labels that would overlap are moved.** A span label that would sit on another label (two reset pulses close together, or an arrow label) moves to the span's bottom edge, then steps down 0.14 in per further clash (Shape Data `LabelRow`), and D011 accounts for it.
- **Clocks run to the window end** (R1). A VCD clock whose window ends inside a cycle keeps that cut last cycle: a shorter last clock cell whose mid edge stays half a period in (Shape Data `Half`; the edge is not drawn when it falls after the cut). It used to stop at its last whole cycle and look stopped. D001 / D008 now compare every lane up to the window end (`TEndNs`), and D001 warns about a lane that ends before it.
- **Arrow and span geometry is stored right** (R2, R5). The stored-value pass had no `ATAN2` / `COS` / `SIN` / `TAN` / `PI`, so a WaveEdge kept the master's angle and width: its head was stored at the target block's top-left corner, and `TxtPinX` / `TxtPinY` / `TxtAngle` of WaveEdge / WaveSpan were stale. D010 now also checks that a stored arrow end lies inside its target lane's level band (0.2–0.8 of the row).
- **D009 attributes a reset span to the reset's assertion.** A span starting exactly on the reset's falling edge (an active-low reset) skipped that edge when float noise put it a hair before the span start (window 599.3 ns, unit 0.1). It then took the release as the cause and reported every change in between ("rd_ptr changes at 130, before the reset edge at 560"). An edge within one unit of the span start now counts, and the asserting edge (falling for `*_n`) comes before the release.
- **New check D013** (warn, R3): an arrow whose target cell starts before its source cell (it runs back in time).
- **Labels in a free spot** (R6). A span label sits centred on the span's top edge, in the band between two lanes where no waveform line runs (it was centred in the span, over the traces). An arrow label sits in that band too: on the lane's top edge for an arrow within one lane, else beside the middle lane boundary the arrow crosses. Its text block is as wide as the label, so a steep, short arrow no longer wraps it. Span labels keep clear of arrow labels. The preview draws both labels where the stored cells put them, the arrows from their stored ends, and the lane lines at the master's 0.2 / 0.8 of the row. **New check D014** (warn): a span or arrow label over a waveform line.
- **A single IP block's title is a header above it** (R7). A page that is one top-level group over nested groups (one IP block) used to show that title as a side label centred on its lanes, between its groups. It now gets the bold block header above the first lane, as each block of a multi-block page does. D006 reports a single block without it.
- **Waveform pages are sized to the figure** (R8). Without `--origin`, `wave import --via vsdx` sizes the page to the figure plus a margin (it used to keep the default Letter page, with 40–45% of it empty below the figure). **New check D016** (warn): a figure using under 60% of the page's width or height.
- **Wires of one net no longer double back or overlap** (R4, R9). The stored-route pass rejects a route that runs along, or touches, another wire of its net away from its own ends, and one that U-turns. Without a clean route it takes the candidate with the fewest such faults. A junction dot (a shape under 0.1 in) gives no direction to the route. D012 now finds a branch point by degree: three or more branches of a net meeting without a dot are reported, whether at a wire end, a bend or in the middle of a run. **New check D015** (error): a wire turning back over its own line, or two wires of a net drawn over each other.
- **INV / BUF have one input.** The INV preset carries the gate master's `Inputs=2` in its Shape Data, so S021 / D003 reported `in2` of an inverter as unconnected. A BUF-type gate now draws and needs exactly `in1`.
- **W008 no longer warns about a clock that ends at its last whole cycle.** A clock lane drawn as runs (Period 1, its cells carrying their own duration) got a one-unit tolerance instead of one clock cycle. The tolerance is now the lane's clock-cell duration, and 0 for data lanes.
- **Bus labels keep their leading zeros** (`00`, `0a`, `0200`, `003e`). The stored-value pass and the XML reader treated a label like `00` as the number 0. A data block then showed `=0` while its lane slot held `=00` (W009), and readback lost the zeros. A string cell (`U="STR"`, or Shape Data of a string type) now stays text.
- **The instance name clears a drawn clr wire.** A flip-flop whose bottom clr pin has a drawn wire (not only a label stub) gets the right-aligned name left of it, as #36 did for clr labels. The wire used to run up through the name (D004).
- **Build output ends with a one-line check summary per rule:** `check: FAIL <file> p<page> <rule> <severity> x<count>: <first message>`. `--check warn` on `wave import` / `schem build` / `block build` (`--via vsdx`) prints the check but exits 0, so a multi-page build can run to the end and show every page's failures.
- **Timing arrows point at the right signal** (P6). A WaveEdge end is glued at its mark time (the node cell's start) mid-row: a connection point `nd` at (0, 0.5). It used to sit on the cell's top-left corner, the boundary with the lane above. New check **D010** (error): an arrow end glued to a cell corner.
- **Span labels and stacking** (P7).
  - A span label wider than its span shrinks (8 to 6 pt), then stays on one line instead of wrapping down over the traces.
  - Spans are stacked largest at the back, so a small span is never hidden under a larger one.
  - New check **D011:** a span fully hidden under another (error); a label wider than its span or over another label (warn).
- **Junction dots** (P8). A stored route never passes through a junction dot of another net, which would read as a connection between the two. New check **D012** (error): a dot on a wire of another net; a T of one net without a dot.
- **Docked stencil window size** (P9). `windows.xml` docks the stencil 230 px wide at left 0 (it was the reference's collapsed 42 px at left -46, which may open hidden). D005 now flags a collapsed or off-screen window.
- **VCD clocks that stop and restart are exact** (P2). A clock whose edges the cycle grid does not reproduce is drawn as a run lane: a stop / restart off its grid, or a non-50% duty. A `p` / `n` cell covers each full regular cycle, and level runs cover the rest, every edge at its exact time. It used to draw a phantom pulse after a stop and miss the first rise after the restart.
  - The clock's period is its most common rise spacing, not the gcd of all spacings (a restart off the grid gave a 2-tick "period").
  - The WaveBlock draws no edge from a clock cell into a level cell. So a stretch that ends at the other level (a clock that stops high) is drawn as levels, and a partial cycle at the window end is dropped.
  - A restart back on the grid stays a cycle lane with levels while stopped.
- **A bus that already has a value at the window start shows its label** (P3). The lead before the first change cannot carry a label, so such a lane is a run lane starting with the labelled value.
- **Waveform pages start at the page top** (P4). Without `--origin`, `wave import --via vsdx` places the title just below the page's top edge and the lanes under it; a page too short grows. The title used to sit above the page top, with the lower half of the page empty.
- **No lane runs past the window end** (P5).
  - A data lane ends exactly at the window end: its last cell is clipped, written `end` in WaveDrom. A cell starting at the window end is dropped.
  - A clock ended at its last whole cycle inside the window (superseded by R1: it now runs to the window end).
  - W008 allows a clock to be up to one period shorter.
- **A generated document reads right AS STORED** (before Visio recalculates it: other viewers, `audit --via xml`, the preview, readback). A file generated without Visio used to carry stale cached values: lane cells' `User.Val` / `Sig` of the cell they were copied from, cell widths at the master's 0.5 in, gates' bubbles at the master default, a sync cell's `CLR` field with `ResetValue=1`, connectors with no end points and no route, spans at a placeholder rect. A new `visiowork/vsdx/recalc.py` runs on every `--via vsdx` write:
  - **Cached values:** it evaluates every formula of the generated shapes, local and inherited, in the shape's context. That covers `Sheet.N!` (master sheet ids mapped to the instance's own shapes), `LISTSHEETREF()`, `LISTORDER()`, `PAR(PNT(..))` connector ends and text fields. Local cells get their value, inherited ones a local `F="Inh"` cell with the fresh value (as Visio stores them), and a changed field a local text copy. A cycle keeps the stored value, as Visio's previous-value semantics give.
  - **Connector routes:** a dynamic connector glued at both ends gets a stored orthogonal route (`visiowork/vsdx/route.py`). It leaves and enters each pin along the pin's facing (a top / bottom pin vertically), goes around part bodies and black boxes, and does not run on top of its own net. Visio re-routes it on open.
  - **Page fit:** a page too small for what was generated on it grows to fit (never shrinks).
  - **`check` runs the xml audit:** `visiowork check` now also runs `audit --via xml` on the stored values and fails on any error.
- **Readback of a generated waveform that Visio has not opened yet.** `wave readback` (and the preview's lanes) read a cell's cached `User.Val`. A generated file still carries the cache copied from the inserted cells, so a cell could read back as the previous cell's value. It now computes the cell's value with the WaveBlock's own formula (typed text, else `Prop.Value`). The new document check (D001) found this.
- **A part with an empty pin no longer passes the lint.** A flip-flop whose d (or clk, en) had no net, a gate with an unconnected input or a part whose output drove nothing passed `schem build --dry-run` with 0 errors. The pins a part draws follow its master and props (`schem.build.part_pins`).
  - **Lint S021** (error): an input pin a part draws is on no net.
  - **Lint S022** (warn): an output pin drives nothing.
- **Two IP blocks on one waveform page no longer stick together.** This applies to a page with two or more top-level groups holding nested groups (e.g. `xfer_a` above `xfer_b`, each with master / slave). The second block's first lane used to sit right under the first block's last lane, with only a thin dashed line between them. Now each top-level group is its own wave diagram (D Shape Data `Block`, `BlockOf`):
  - **Header:** a bold 12 pt header with the block's title (Text, `Role=WaveBlockTitle`, in the group colour) sits above each block's diagram. It replaces the block's side label.
  - **Gap:** one lane height between one block's frame and the next header.
  - **Nothing bridges the gap:** spans and reset shading are clipped to each block. An edge between two blocks is not drawn, and the import prints a note.
  - **Readback:** `wave readback` without `--diagram` reads such a page back as one waveform: groups, spans, colours, title and note.
  - **Flat groups** (the default source / destination domain groups) stay one diagram with the dashed separator, and nested groups inside a block keep it too.
  - **Preview** shows the blocks.
- **Generated documents open with the visiowork stencil in the Shapes pane.** Without a flag:
  - **Complete document stencil:** every master of `visiowork.vssx` is embedded, not only the ones the pages use. The used masters keep their template IDs. A file written by an older visiowork gets the missing masters the next time a page is added to it.
  - **Docked stencil:** `visio/windows.xml` has a Stencil window docked in the Drawing window's Shapes pane (as Visio saves a stencil the user docked: `WindowState 67109889`, stencil group 10). Its `Document` is the bare file name `visiowork.vssx`, never a path from the build machine; Visio looks a bare name up next to the drawing (found with the real-UI harness).
  - **Stencil file next to the drawing:** `--via vsdx` writes a copy of `visiowork.vssx` next to the drawing, and leaves an existing file of that name alone. When the Windows Visio finalize step saves the file, the window is written again, replacing any absolute path Visio saved.
  - **Drawing moved without the stencil file:** More Shapes ▸ Show Document Stencil offers the same parts. Not checked in Visio: whether the docked window is then just left out.
- **VCD clock lanes no longer draw a false edge (glitch) at the start of the window.** A clock lane was anchored on its first RISING edge, with the level at `--t-start` drawn as the lead before it. When the window started in the clock's high phase, the lead was drawn high straight over the falling edge, and the first `p` cell then rose from an already-high level: in Visio a spike in the middle of a high level. Now a clock lane is anchored on its FIRST edge in the window: `p` cells when it rises, `n` cells (WaveDrom: falling edge at the cell start, rising at mid-cell) when it falls. The lead is always the level before that edge and lasts at most half a period, and every edge is at its true time. An edge exactly at `--t-start` gives phase 0 and no lead. A stopped / gated clock cycle is drawn at its level (it used to be always `0`). The non-50% duty note names the cell kind used.
- **Preview draws a clock cell's starting edge as Visio does.** The WaveBlock's `p` / `n` geometry always starts from its own base level (p from low, n from high), whatever is drawn before it. The preview used to skip that edge when the previous level matched, hiding the glitch above; it now draws it, so a hidden edge shows up in `visiowork preview` too. As in Visio, a clock cell derives no edge into the next cell.
- **Preview: equal consecutive data cells are one bus segment.** WaveDrom `"=.....=..."` with data `["a1", "a2"]` previewed as one hexagon and label per cell. It now draws two segments, labelled once each, and an `x` run as one hatched segment. Visio itself already drew it this way: its WaveBlock draws no crossing when the previous block's signal equals its own and shows the label on the first block only, given correct lane slots, which the generator writes (a test now checks them). The blocks stay per cell for editing.
- **Preview PNG: wires and lane lines are at least 2 px wide.** A 1 pt line is a single pixel at 60-100 dpi, so a viewer scaling a wide page down blended a dark red reset wire into the background and it read as black. The wire colour itself was right: the reported "black" reset wires carry `#c81e1e`, and nothing is drawn over them. SVG output is unchanged.
- **Preview: wires keep their colour on Visio-saved pages.** A connector whose LineColor does not read back as a plain cached `#rrggbb` was drawn black. That includes a palette index cached next to the `RGB(...)` formula, or a connector without its own colour cell. The colour now comes from the cell's own `RGB(...)` formula, then the net's Role colour from the theme (reset red, clock grey, enable orange, cdc blue), and only then the cached value.
- **Wave spans are drawn at their exact start / end times.** They used to snap to the cells of their first and last lane, so a reset span over a group whose last lane has coarse cells ended up to one cell late (e.g. `rst_s_n` low 211..246 ns, span ending about 10-14 ns late).
  - **How:** an end that falls inside a cell glues to an instance-level connection point at that exact fraction of the cell's width (`cp_add`). The span still covers its rows and moves / re-flows with the cells, and Shape Data `Start` / `End` record the times.
  - **Readback** returns the exact times (while they still fall in the glued cells), W004 compares them, and the preview draws the span exactly.
  - **Unchanged:** a span whose ends sit on cell boundaries is built exactly as before (`lt` / `rb`, no extra data), so the Visio reference fixtures are unchanged. The stencil master is untouched, so no `.vssx` rebuild is needed.
- **Black boxes with the same `inst` under different parents** (RTL instance names are unique only within their parent, e.g. a `u_event` in both `u_master` and `u_slave`): the schem spec identifies a box by (`parent`, `inst`) and accepts both; nets spell their ports `<parent>/<inst>.<port>` (plain `<inst>.<port>` stays valid while it is unique, and is an error when it is ambiguous). Box ports carry Shape Data `BoxParent`, and the lint ties each port to its own box (by `BoxParent`, else by the box container holding it), so S007 / S009 / S017 judge each box against its own RTL instance instead of mixing their ports, and S016 no longer lets a box under one parent cover a same-named instance under another. Fixture `tests/fixtures/rtl/twin_parents.sv`.
- **Single-node WaveDrom edges** (`"a phantom"`: a note on node `a`): the WaveEdge is now glued at both ends to the node's cell (a zero-length connector carrying the label) instead of leaving its end unglued, so `wave import` no longer fails its own audit with C001. Readback still reads it as a note (an Arrow-less connector whose ends sit on the same cell); `a~>a` stays a self-edge.

### Added
- **Run lanes: exact VCD timing at a bounded cell count.** A lane whose changes are on no clock grid used to step by the gcd of its own spacing, which explodes past the 400-cell cap (thousands of cells for an async reset at 217.0 ns on a 10 ns clock at 85.3 + k*10, or a TB input 0.5 ns after an edge). The workaround of moving changes to the next clock edge drew resets late and swallowed pulses. A lane may now be a list of runs, one cell per value, each with its own duration:
  - **JSON:** WaveDrom lane key `runs: [[t, v], ...]` plus an optional `end`, in integer base units, with `v` a WaveDrom character or `"=<label>"`. It round-trips through readback.
  - **VCD import:** `quantize` makes every lane that is off its clock grid a run lane (`runs=None`, the default; `True` for every non-clock lane, `False` for the old gcd fallback). The cap counts runs.
  - **Drawing:** one WaveBlock per run, with instance formulas Width = `Prop.Dur × Unit` and the slot X from `Prop.Start`, so a Unit change keeps the times. The lane carries Shape Data `Runs=1`. Generated with `--via vsdx` only (the COM builder refuses run lanes).
  - **Everything else follows:** preview, readback, `check` (D001 / D002 / D008, with exact time arithmetic) and lint W008 use the per-cell durations.
  - **Lint W012** (info): a run lane is not cycle-editable in Visio; edit its `runs` and re-import.
- **`visiowork check --doc X.vsdx [--vcd-root DIR] [--report R.yaml]`**: the document checker. It reads the FINISHED file (drawn shapes, not the spec) and exits 1 on any error; the report is the audit's YAML. Every defect an end user found in a delivered document is a rule:
  - **D001 waveform truth:** every lane with a `Src` is compared with its VCD at every transition and every cell boundary / clock mid-cell. The VCD and window (ns) come from one of three places:
    - the diagram's Shape Data `Vcd` / `TStartNs` / `TEndNs`, which `wave import --vcd` writes;
    - the same Shape Data from `--wavedrom`, when the JSON carries the new `visiowork` keys `vcd` / `window_ns` (they round-trip through readback);
    - `check --vcd PAGE=FILE:T0_NS:T1_NS` (repeatable), which overrides the record.
  - **D002 glitch:** an edge drawn where the level does not change, or none where it does.
  - **D003 connectivity:** an unwired input pin, an output that drives nothing, a black-box input with no wire, a connector end not glued.
  - **D004 overlap:** text over text or over a part, a wire through a part or through text. Text extents are estimated as the preview draws them, and only routes Visio draws as the preview does are judged.
  - **D005 stencil:** visiowork.vssx docked in the Shapes pane, and every master in the document stencil.
  - **D006 IP blocks:** two IP blocks without their gap and header, or a span across two blocks.
  - **D007 pages:** page names present and unique, titles present and unique. The schematic page title now carries Shape Data `Role=PageTitle`.
  - **D008 edge count:** a lane draws as many edges in the window as its VCD signal has (a short pulse swallowed by quantising).
  - **D009 causality:** in a span that marks a reset, no other lane (clocks aside) changes after the span starts but before the reset lane's edge.
  Every `--via vsdx` build (`wave import`, `schem build`, `block build`) runs it at the end, prints it under `check:` and exits 1 when it fails. The preview marks a guessed connector route (`routed: False`).
- **`open: {pin: reason}` on a schem instance**: a pin left unconnected on purpose. The reason is required. The pin is drawn as a short grey stub out of it, ending in a small `… <reason>` note (plain shapes, `Role=OpenStub` / `OpenPin`, not a net), and S021 / S022 skip it. The spec refuses an empty reason, a pin the part does not draw, and a pin that is also on a net.
- **Lint W011** (error): a lane's lead hides an edge. Its first cell is a clock cell whose starting edge goes to the level the lead already has (`p` after lead `1`, `n` after lead `0`), or a clock lane's phase is more than half its period.
- **Instance names clear of a clr label.** When a flip-flop's bottom pin (clr) carries a label net, its stub runs straight down where Visio centres the instance name. The builder now right-aligns the name in a 2 in text block ending just left of the stub (`TxtWidth`, `TxtPinX`, `Para.HorzAlign` on the instance; User `InstLeft=1`), so a long name grows leftwards instead of wrapping, and the tag hangs below it. Putting the name above the box instead was tried and dropped: in a tight column it collides with the clr tag of the flip-flop above.
- **Lint S020** (warn): a net-label tag covers text: an instance name, a region / container / black-box title, or a port body. Text extents are estimated from the masters' text blocks.
- **Net-label names are unique per top-level module.** On a comparison page with two IPs stacked (two top modules), `clk_push @fifo_a` and `clk_push @fifo_b` used to be refused as the same name. Now:
  - two label nets with the same tag text are refused only when they share a top module (the outermost `modules:` entry holding their pins);
  - a single label net whose pins span two top modules is refused;
  - the lint keeps them as separate nets.
- **Per-branch bends** (`branch_via: {<sink>: [[x, y], ...]}` on a schem net): the connector from that sink's junction goes through invisible bends (the `via` waypoints), every piece horizontal or vertical, the first bend aligned with the junction. Example: a branch that goes back around a black box to a gate on its left, which Visio used to route through the box.
  - **Lint:** S003 reads the branch leg from its first bend, and S019 checks the fixed pieces.
  - **Refused:** the main sink, a sink the net does not have, `style: label`, and `spine_x`.
  - `--offset` moves the bends.
- **Net labels in schematics** (`style: label` on a schem net), for dense pages where clocks and resets are drawn as labels, not wires.
  - **Drawing:** every endpoint (driver and each sink) gets a straight 0.3 in stub out of its pin, in the pin's direction: left / right for side pins, up for a top pin, down for a bottom pin, into the module for a module port, out of a black box for a box port. The stub ends in a tag with the net name in the role colour (Text shape, Shape Data `Role=NetLabel`, `Net`). No wire joins the endpoints.
  - **Lint:** the net is still connected. S006 / sync chains follow it from the driver's tag to every tag of the same net, and S009 checks its name. S019 checks each stub as a fixed segment and reports a tag sitting on a part. There is no trunk for S001-S003, and S010 skips label nets.
  - **One name is one net:** two label nets whose tags would read the same are refused, and a label net takes no `lane` / `taps` / `via` / `jog_x` / `spine_x`.
  - **Preview:** draws the stubs and tags. It also now puts a flip-flop's instance name below the box and a sync cell's above it, as Visio shows them.
- **Qualified-data CDC crossings** (`qualified: true` on a schem net): the net's connectors carry Shape Data `Qualified=1` and S006 accepts them without a sync cell (a source register held stable until a synchronized event loads the destination); every other crossing still errors. New **Lint S018** (warn): a net marked qualified that does not cross domains (stale flag). The line colour stays the role colour.
- **VCD import of vectors**: a multi-bit VCD variable is drawn as a bus (`=` cells labelled with its zero-padded hex value; `x` when any bit is x, `z` when all bits are z). It used to be refused ("only 1-bit scalar signals"). Real variables are still refused. Also fixed: the id token after a vector value was read as a scalar change when the id started with `0`/`1`/`x`/`z`.
- **Group-qualified span lanes in waveforms**: a `spans[].lanes` entry may be `"<group>/<lane>"` (nested groups joined by `/`), resolved within that group, so a span can cover the lanes of a second group that reuses lane names (e.g. `event_d` in both `pulse_a` and `pulse_b`). A plain name keeps its meaning; one that matches several lanes is now an error listing the candidates (it used to resolve silently to the first lane). `wave readback` writes the qualified form exactly where the plain name would be ambiguous, so a readback round-trips.
- **Waveform house-style defaults** (issue #26, items 3-5). `wave import` (WaveDrom and VCD) now draws the reference look when the source leaves it open. `--plain` turns this off, and the inferred groups and roles are printed as `note: default style: ...`. New `visiowork/wave/style.py`, theme `wave.roles` / `group_palette` / `reset_span`.
  - **Lane colours by role**, only when the source colours no lane: the trigger input orange and bold, the register that crosses domains blue and bold, its synchronized copies blue, the output red and bold. Domains come from the clock name tokens (`clk_a` → `pulse_a`) or a unique clock period. An explicit lane role always wins: new WaveDrom lane key `role` (clock reset input output cdc sync data, round-trips through the codec) or `--roles NAME=ROLE`.
  - **Default clock-domain groups**: when no lane is grouped and there are two or more domains, each domain becomes a group with the dashed separator, ordered clock, reset, then the rest. Two domains are `source` / `destination`, or the RTL scope holding each domain's lanes (`master` / `slave`); more are named after their clocks. Label colours are blue, green, and so on.
  - **Reset spans cover their domain group**: a span that names only reset lanes is widened to the whole domain group of those resets. New span key `exact: true` keeps it as written. A VCD import adds such a span (pink, label `reset`) for every window in which a reset lane is asserted.
- **Vertical trunk ("spine") for schematic nets** (`spine_x: X`). A clock or reset feeding a column of side pins (stacked flip-flops whose clk pins share one x) used to put every side-pin junction at pin.x - 0.25 on one row, so the junctions coincided.
  - **Shape:** the trunk now runs vertically at X, with one junction per sink row at (X, pin row) and a straight stub into each pin. The driver run arrives on its own row or on `lane`, through `jog_x` / `via` when given.
  - **No dangling dots:** a spine end that only turns into its stub is a bend, so every dot joins at least three wires.
  - **Spec errors:** a top / bottom pin sink, two sinks on one row, or an arrival on a middle sink row (a four-way junction).
  - **Lint:** connectors carry Shape Data `Spine`. S002 and S010 skip spine nets, since the main line is the spine itself. S003 / S019 judge the fixed spine pieces and stubs like any fixed segment, and the preview draws them.
- **Fixed bends on schematic nets** (`jog_x: X` or `via: [[x, y], ...]` on a schem net): the run from the driver to the first junction (or a one-sink wire) climbs at a column you choose instead of wherever Visio's router puts the Z. In a real drawing, a reset climb landed on a clock branch, so reset and clock looked connected.
  - **Drawing:** each bend is an invisible waypoint shape (Text master, empty text, Shape Data `Role=Bend`, one connection point `c`) that the net's connectors are glued through. Every piece is then a straight connector between two aligned points, so Visio keeps it, whatever the router does.
  - **Lint:** bends are not junctions (no dot, no branch). Rules that follow a net (S006 crossings, sync chains, S010, S019) pass through them. S002 / S003 now see the junction's leg pointing at its neighbouring bend, i.e. the direction of the last segment, so a jog arriving horizontally no longer makes the first lane dot a "corner".
  - **Offsets:** `--offset` moves `via` / `jog_x` too.
- **Lint S019** (error, issue from a real drawing): the geometry the schematic builder fixes must stay clear of part bodies (instances and black boxes). It reports:
  - (a) a junction inside a body;
  - (b) a fixed straight wire segment that crosses a body: the trunk between junctions, a straight run to or from a pin on the trunk row, or the drop from a junction into a top / bottom pin;
  - (c) a top pin (ff set) fed from a trunk below it, or a bottom pin (async clr, sync-cell rst) fed from above.
  Positions come from the shapes themselves, so the rule runs in `--dry-run`, on a generated file and on a Visio-saved one. It does not rely on glued-end positions, which `--dry-run` lacks and a generated file has not computed yet.
- **`--dry-run` parts take their masters' real sizes** (gates by their input count, flip-flops 1.1 x 1.4, sync cells 1.4 x 0.8). They used to be 0.5 x 0.4, which hid a junction or a trunk inside a flip-flop.
- **Preview draws wires over the parts**, as Visio does, so a wire run through a body is visible. A wire into a vertically entered pin (set / clr / rst) also drops into it vertically.
- **`visiowork preview --doc D --page N --out F.svg|F.png`** (issue #26 item 7): an approximate picture of a page drawn from the .vsdx itself, without Visio or LibreOffice. A file generated with `--via vsdx` carries the masters' cached geometry until Visio opens it, so LibreOffice renders it almost blank and an agent in a container could not see what it drew. The preview draws what the page means instead (`visiowork/preview.py`):
  - **Schematics**: module and region tints from DomainColor, ports and parts in their domain colour with their Inst, black boxes, text boxes, junction dots, and connectors routed orthogonally between the connection points they are glued to (a Visio-saved file's own route is used).
  - **Waveforms**: blocks laid out from each lane's Period / Phase and the diagram's Unit / NameCol, levels, clocks, data hexagons and `x`, the lead before a phase, lane names and colours, group labels with the separator, spans between their glued blocks, and edges.
  - **Fidelity**: the preview of a generated page equals the preview of the same page saved by Visio (`schem_sync2`, `wave_small`, `wave_two`, `wave_p2ph1` reference fixtures).
  - **Output**: every image is labelled as an approximation. SVG needs nothing; PNG needs Pillow (new optional extra `preview`).
- **Skill: look before drawing many pages** (issue #26 item 6): `using-visiowork` now says to preview every page generated without Visio. When the style is left open and the job spans several pages, the skill draws one sample page with the defaults, shows it and asks the user before drawing the rest.
- **Domain regions in schematics** (`regions: [{title, rect: [x, y, w, h], domain, parent?}]` in the schem spec): a dashed, tinted box titled in its domain colour (the look of a Module container of that domain), drawn inside its parent module behind the parent's ports and components, for a clock-domain half that is not an RTL instance (one RTL module with logic in two clocks, drawn as "source side (clk_s)" / "destination side (clk_d)" like an IP whose halves are sub-modules). A region is a plain `Text` shape (Shape Data `Role=Region`, `Title`, `Domain`, `DomainColor`, `Parent`), not a container and without `Inst`, so the RTL cross-check (S007-S009, S016) and module membership never see it; the parts drawn on it stay members of the real module, and the region itself is a member of its parent so it moves with it. `parent` defaults to the innermost module holding the rect. Works with `--via vsdx` / `--via com`, `--offset` and `--scope`. The example `example-blackbox-pulse_sync.yaml` now draws its two halves as regions.

### Changed
- **Neutral tint for multi-domain schematic modules**: a module without `domain:` whose own ports / components carry more than one distinct domain gets DomainColor `none` (the neutral fill) instead of the first domain's tint, so a single-domain sub-module drawn inside it (e.g. a `clk_s` `u_master` inside a top spanning `clk_s` / `clk_d`) no longer blends into its parent. `domain: none` forces the neutral fill; `none` takes no colour slot. Single-domain modules are unchanged.
- **VCD import: async lanes step by their own transition spacing**: a lane on no clock grid (e.g. a reset asserted at an arbitrary time) used period 1 base unit, so a 250 ns window over clocks with a 0.1 ns phase offset needed 2500 cells and hit the 400-cell limit. Its period is now the gcd of the spacing between its own transitions (still 1 at worst); every transition stays on a cell boundary, nothing moves.

## [0.4.0] - 2026-12-11

### Added
- **Black-box sub-modules in schematics** (`submodules:` in the schem spec, #14): an RTL sub-module instance drawn as one box `inst : module` inside its parent module (solid outline, light fill, optional `params` text, nothing inside), with its own ports; nets reach them as `<inst>.<port>` and glue to the ports' outer ends. The box is a Visio container (`User.msvStructureType`) nested in its parent module and holding its ports, so dragging the box alone moves its ports and their wires. `link` puts a page hyperlink on the box (a page of the same document, or `<file>.vsdx#<page>`). Works with `--via vsdx` and `--via com`, `--offset` and `--scope`. Generic example `example-blackbox.yaml` (data_sync with a `u_event : pulse_sync` box) and its inside page `example-blackbox-pulse_sync.yaml`, RTL in `tests/fixtures/rtl/data_sync.sv`; each example names its page size in its header.
- **`schem tree --rtl-files ... --top T`**: prints the RTL instance tree (yosys) as `inst : module (params)`, to choose the drawn hierarchy from.
- **Lint S016** (warn): a sub-module instance of a drawn module that is neither drawn as a black box, nor as its own module box or a component with its Inst, nor listed in the module's new `expand:` (drawn flattened).
- `hyperlink` op: optional `address` (another .vsdx) for a link into another file.
- **Lint S017** (error): every black-box port lies on its box's edge (left for an input, right for an output); a box dragged without its ports leaves wires ending inside the box or in the air.

### Changed
- **S007** also checks a black box: its ports (+ `Omit`) against the RTL sub-module's ports and directions, and its `Module` against the RTL module; the box's ports no longer count as ports of the parent module.
- **S009**: a wire that ends on a black-box port must carry the net the parent module connects to that instance port (yosys connection data, `ModInfo.cells`); it is never resolved inside the sub-module.
- The vsdx generator writes a container that is itself a member (a black box in a module) with both relationships, `SUM(DEPENDSON(4, container), DEPENDSON(1, members))` (Visio's order), and counts a nested container's members as inside when it decides whether a connector joins a container.
- `--dry-run`: the simulator sizes port shapes like the port master (label-dependent width, 0.2 in tall) instead of a generic default.
- `drawing-logic-schematic` skill: ask the hierarchy first. The agent prints the instance tree and asks the user which levels become module boxes and which sub-IPs black boxes or expanded; only RTL hierarchy may be drawn as a box.

### Migration
- None required: `submodules:` and `expand:` are optional (empty by default), so existing schem specs build as before. With RTL, `audit` may now report S016 warnings for sub-module instances that are not drawn; a warning does not change PASS / FAIL.

## [0.3.1] - 2026-12-11

### Fixed
- `schem build` on the generated path (`--via vsdx`, the default) no longer fails with `unsupported function LOOKUP` for a spec that holds a logic gate: the .vsdx evaluator now implements Visio's `LOOKUP(key, list[, delimiter])` (0-based index of `key` in the delimited list, -1 when it is missing, default delimiter `;`, case-insensitive), which the gate and sync-cell masters use for their size.
- Generated pages put a dropped `Module` container where Visio does: directly above the topmost container already on the page, not on top of the page. Before this, the second scope of `schem build --scope` (two schematics on one page) left its module box above the first scope's shapes (#12). Only the drop orders `schem build` produces are checked against a Visio-built reference.

## [0.3.0] - 2026-12-11

### Added
- **Generated pages (`--via vsdx`, the default for `page add|size`, `wave import`, `schem build`, `block build`)**: new pages are written as .vsdx XML straight into the file (`visiowork/vsdx`, stdlib only) from `stencil/template.vsdx`, instead of one COM round trip per shape. A 2 diagrams × 8 lanes × 150 cells waveform page generates in about 2 s (about an hour through COM). Earlier pages of the file are kept byte for byte.
- **Visio post-step** (`vw.ps1 finalize`, `com.finalize`): where Windows Visio is reachable the generated file is opened once in an own headless instance (RecalcDocument), the nested xform cells are healed, the file is saved and the page exported as PNG; the audit then reads the saved XML. Without Visio (Linux, CI, `VISIOWORK_NO_VISIO=1`) the generated file is the output.
- **XML audit reader** (`visiowork.vsdx.read`): the audit model read from a .vsdx in milliseconds; `audit` uses it for a closed local .vsdx (`--via auto|xml|com`).
- `python3 -m visiowork.vsdx.compare REF GEN`: effective-cell comparison of two .vsdx files; unit tests regenerate every reference fixture from its `ops.json` and compare it with the COM-built `ref.vsdx`.

### Changed
- The commands above default to `--via vsdx`; `--via com` keeps the old live-document path. A document open in Visio (lock file) and a target page that already has shapes are refused (exit 2) on the generated path: use `--via com` for those (e.g. a second scoped schematic / diagram on a page).
- `page size` (and every generated page) pins the size: `DrawingSizeType = 3`, `DrawingResizeType = 0`, so Visio's recalculation no longer resets the page to the printer paper or grows it.

### Fixed
- Visio instances the plugin or its tests start and that end abnormally (timeout, Stop-Process, leak-guard reap, crash) no longer leave Document Recovery entries behind: `com.scrub_recovery()` removes only the lines under `%TEMP%\\visiowork` from `AutoRecover11.ini` (everything else byte-identical) after every `vw.ps1` run (also on timeout), after the test helpers and `visio_ui/run.sh`, and at pytest session end, where the session fails if an own entry remains. `vw.ps1` closes all own documents `Saved = True` before `Quit()`.
- Generated shapes keep Visio's cell groups together (fill + shadow, line, xform, text block, …). Before this, a split fill group (e.g. `ShapeShdwShow` written after `LinePattern`) made Visio's recalculating open reset `FillPattern` / `FillForegndTrans` to the theme. The wave frame then turned opaque and hid the `WaveSpan` window.
- Generated waveform pages keep Visio's z-order. A lane insert puts the clicked lane's tail behind its lane, and a new block goes on top. Before this, a tail stayed above its lane, so after an insert and a delete in the Visio UI a click on a lane name could select the lane below.
- `finalize` re-assigns only local nested xform formulas, so a master instance's sub-shape (the spawner lane in a `WaveTail`) keeps inheriting from its master instead of getting a local copy of every formula.

### Migration
- Scripts that draw into a document **open in Visio** with these commands must add `--via com`, or close the document first.

### Known limitations
- In the real Visio UI, at small zoom (a lane row only a few pixels high), a click on a lane's name right after inserting a lane above can select the neighbouring lane (#11). It occurs for COM-built documents as well; zoom in before clicking a lane name.

## [0.2.0] - 2026-12-09

### Added
- **Block diagrams** (`drawing-block-diagram` skill): illustrative small (module-internal) and large (hierarchy / partition) architecture figures in a fixed role palette, with legend, layers (data / control / review) and page hyperlinks.
- **`block build`** draws the first version from a `block.yaml`; **`block add|rm|connect|disconnect|label|set|move|align|relayout|adopt`** edit the golden .vsdx in place (never regenerated), each followed by an audit and a PNG.
- **Lint B001–B016** (`audit --kind block`): roles / palette, label limits, edge labels, orthogonal routing, no edge through a block, legend, unique ids, page size limits, nesting depth, layers, overlap.
- Generic examples `example-small.yaml` / `example-large.yaml`; headless acceptance test `test_examples_build_audit_export`.

## [0.1.1] - 2026-12-07

### Added
- **Several schematics on one page**: `schem build --offset DX,DY --scope NAME` shifts a spec and tags every shape and connector with Shape Data `Scope`; an offset that leaves the page is an error (exit 2).
- **`audit --scope NAME`**: lints only that schematic (RTL cross-check flags apply to it); `schem build --scope` runs its post-audit on that scope.
- **`wave readback --diagram ID`**: reads one of several wave diagrams on a page; title / note are associated per diagram by vertical gap.
- **Per-scope lint**: schematic rules S-series run once per scope, so two schematics on one page no longer trip each other.
- Headless integration tests for two schematics and two wave diagrams on one page.

### Fixed
- `wave readback` no longer merges several diagrams of a page silently: without `--diagram` it stops with exit 2 and lists the diagram ids.

## [0.1.0] - 2026-12-04

### Added
- **Stencil**: framework with staleness guard; logic-gate masters (ANSI bubble placement), wave masters, Module container master.
- **Schematic**: spec/dots/builder, single Module title field, port domain tags; optional yosys RTL elaboration for cross-checking.
- **Waveform & VCD import**: WaveDrom codec (src roundtrip), VCD import with exact per-lane period/phase and `t_start` window; phase spacer width = Phase x Unit.
- **Lint**: common rules C001–C007, schematic rules S001–S009 (incl. CDC checks), waveform rules W003–W009; `--fix` never saves the document.
- **CLI**: `attach`, `read`, `page add|size`, `wave`, `schem`, `audit`, `export`, `masters`, with `--dry-run` and `--define`; skills docs for using-visiowork, drawing-logic-schematic, drawing-timing-waveform, auditing-visio-figure.
- **Reference look** (matched against a reference figure): role-coloured 1 pt nets and trunk wires with junction dots (reset red / clock grey / enable orange / cdc blue), tinted dashed module boxes with heading and notes, page title; discrete-FF synchronizer chains (`SyncStage`) accepted by the CDC and RTL cross-check lint; waveforms with coloured lanes and names, vertical edges, master / slave groups with a separator, page title and note box; lint S010 (crooked data line).
- **Acceptance example** (a textbook toggle pulse synchronizer, own RTL under `tests/fixtures/acceptance/rtl/`) drawn in the reference look and delivered as a new file `pulse_sync_example_proof.vsdx` (12 pages: schematic, state diagram, reset table, W1-W7, P1-P2), built in the tool's own headless instance and saved once (`tests/fixtures/acceptance/deliver.py`; it refuses to overwrite an existing file unless `--overwrite` is given; the lock-file check is repeated right before publishing, which copies both files to tmp names in the target folder and `os.replace`s them).
- **Visio instance safety**: a document that is already open is attached in place, in the user's instance, by design (it is the golden); the plugin stencil is opened there hidden / read-only for drops. A closed document is only opened in an instance the tool creates itself (headless `Visio.InvisibleApp`); that instance is never visible except for `apply` on a closed file (non-activating window, left open and unsaved). The tool never quits or kills a user instance and only reaps instances it provably owns. `VISIOWORK_SHOW=1` is an opt-in watch mode.

- **Live-wave editing (list-based wave structure)**: dropping `WaveDiagram` gives one control shape D plus a ready `clk` (p x8) and `rst_n` (00111111) lane and dissolves the group; every lane is a single List whose own text is the signal name (click to rename); D keeps no order / count (derived live from the lanes' `PubPos`, max 32 lanes). Name right-click `visiowork ▸`: 在下方新增訊號 / 在上方新增訊號 (new lane `Signal`, all 0, as long as the longest lane) / 刪除這條訊號 (soft delete, the tool sweeps it later; lint W010 info lists leftovers). Block right-click `visiowork ▸`: 設為 0 / 1 / x / z / data (keeps the previous cell's label when that is data), 設 data…, 插入下一格, 插入上一格. Edges are computed live (no stored `Entry`; W008 warn: lanes spanning different times, W009 error: slot / block mismatch or over 400 cells). Typing into a block sets level or data label (`=` prefix = data); spans are 1-D shapes glued to the first / last covered cells. Agent side: `wave import` builds D and all lanes directly (no drag-and-drop), `wave add-lane`, `wave delete-lane`, `wave sweep`, `wave insert-cycle --col k` and `set-unit|period|phase` per D. The real-UI harness lives in `tests/visio_ui/` (marker `visio_ui`, not run by default).
- **Schematic vertical alignment**: junctions of set / clr / rst drops sit at the pin's X (straight vertical drops); lint S011 (warn, not aligned) and S010 for small data-line jogs; the acceptance schematic is lint-clean (S012-S015 included).
- **Stencil auto-dock**: the delivered document docks `visiowork.vssx` by a relative path; keep both files in one folder and the stencil opens with the document.

- **Schematic nets**: every net wire is a Visio dynamic connector (glued pin <-> pin / pin <-> junction), so Visio re-routes it when a component is moved. A multi-sink net is a trunk driver -> junction -> ... -> main sink; the tool drops one junction master per other sink on aligned coordinates (the pin's X for set / clr / rst drops, a stub before a side pin, the trunk row otherwise). The rail master and the `kind: rail` nets are gone, `dots.py` is removed; nets gain `lane` / `taps` / `allow_jog`. Ports get a second connection point `x` (outer end) so wires between modules do not run back through the port body.
- **Lint**: S012 (orthogonal routes, no snake), S013 (net wires must be dynamic connectors), S014 (info: route data not read back), S015 (a junction whose wires all leave the same way, or wires of one net on top of each other); the junction master has a second connection point `r` (wires leave rightwards) for the trunk continuing out of the dot; S010 skips nets with `lane` / `allow_jog`, S011 ignores the trunk's own end; a 2-wire junction stays an error (stitching). The model reads connector `verts` and `dynamic`.

### Known limitations
- Live waveform relies on undocumented Visio formula behaviour (see the entries above); a future Visio build could change it.
- A new signal is always named `Signal`; rename it by clicking its name.
- At most 32 signals per diagram.
- Deleting a signal is a soft delete: the lane stays until the tool cleans it up later (`wave sweep`; lint W010 lists leftovers).
- Do not copy-paste a whole signal (lane).
- Right after dropping a diagram or after Ctrl+Z, left-click once before right-clicking.
- Unit / Period / Phase are changed by the tool only (`wave set-unit|set-period|set-phase`), not by editing Shape Data in Visio.
- Pending real-UI checks (headless cannot cover them; the `tests/visio_ui` harness runs them once, with the user's consent and `VISIOWORK_UI_GATE=1`; without it the harness fails immediately): 設為 x / z, 設 data…, 插入上一格, double-click on a signal name to rename, Delete-key on a middle cell (headless it ejects the lane), insert next / previous in a lane where a signal was inserted (hole lane), undo of an agent `wave add-lane`, and re-routing of dynamic connectors when a component is dragged.
- Live edges also rely on these undocumented Visio behaviours: `Application.DeferRecalc` keeps list members in place on a Shape Data edit, `DOCMD` 2499 / 2270 / 2271 are read from the ShapeSheet (list insert before / after), `SHAPETEXT` returns typed text (and the field-displayed label, which the block therefore ignores when it equals `User.FLab`), and the docked stencil is stored in the workspace by a relative path. Period / Phase are tool-only (no UI edit).
- Data labels may not contain `~` or `"` and are at most 78 characters (the lane's slot string is `~`-delimited, 80 chars per entry); `wave import` refuses such a label.
- Waveform characters: the P / N clock arrows are gone (a clock cell is a plain square wave), and data colours 2-9 collapse to the plain data hexagon `=` (the digit is not kept). `u d h l` (and their capitals) are drawn as high / low levels.
- Live edges depend on undocumented Visio behaviour (list containers + `LISTSHEETREF` / slot cross-writes, `Sheet.<id>!User.Sl<i>` from a formula): a future Visio build could change it; editing relies on the tool-built structure (do not flatten / ungroup a lane).
- A lane is added from the name right-click menu (a human) or by `wave add-lane` (the agent); "插整排" (insert a whole column across lanes) is agent-only (`wave insert-cycle`), not in the right-click menu. Direct UI edits of Unit / NameCol pop blocks out of the list; use `wave set-unit`.
- `wave import` into a page that already has a WaveDiagram stacks a second one (no re-import / replace); a span must cover contiguous lanes; each lane is capped at 400 cells.
- A multi-bit synchronizer is drawn as separate SYNC2 cells, a deviation from the one-combo-cell design: SYNC `Width` is only a label and there is no bus split.
- Lane right ends are ragged: each lane ends at phase + n·period.
- A stale `~$$<name>.~vsdx` lock left after a Visio crash makes read / apply refuse the document until it is deleted.
- A COM timeout (`VISIOWORK_COM_TIMEOUT`) may orphan the tool's own instance.
- List-build runtime is O(n²) in the number of items.
- Manual UI checks are pending (`tests/fixtures/acceptance/MANUAL-CHECK.md`).
- Differences from the reference figure in the example: Visio's own wire routing (some lines cross without hops); crossing labels and FF names are free labels (FF `Label` prop; the stage-1 FF keeps the RTL Inst `u_sync` for S008). Waveform pages P1–P2 have rst_a_n / rst_b_n lanes with power-on reset shading; the lead stub of a coloured lane follows the lane colour; the plugin stencil is opened from a sha256-verified copy in Windows Temp (fixes the transient "master not found: WaveLane" over \\wsl.localhost).
- A VCD import has no CLI switch for groups / title / note; the P pages are quantized from the VCD in the fixture, decorated and imported as WaveDrom.
- The full acceptance run takes about 40 minutes (Visio list build is O(n^2)); the full visio suite longer.
