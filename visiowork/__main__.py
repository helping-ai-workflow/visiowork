"""visiowork CLI: attach | read | wave import/readback/add-lane/delete-lane/sweep/insert-cycle/set-unit/set-period/set-phase | schem build|tree | block build | audit | export.

Every command that writes to the document applies ops WITHOUT saving, then re-reads the document,
runs the audit and exports a PNG into OUT_DIR (paths are printed). `--dry-run` (schem build / wave import)
applies the ops to an in-memory simulated document instead: no COM at all.

`page add|size`, `wave import`, `schem build` and `block build` GENERATE new pages straight into the .vsdx file by default
(`--via vsdx`, visiowork.vsdx): the file is written (never while it is open in Visio), then, where Windows Visio is reachable,
opened once headless to recalculate, heal and save it, and audited from its XML. `--via com` keeps the live-document path above
(the only one for a document open in Visio and for every edit command).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import uuid

from visiowork import audit as audit_mod
from visiowork import com
from visiowork.lint import runner

OUT_DIR = None     # override (tests); default: the lazily resolved scratch dir


def _outdir() -> str:
    d = OUT_DIR or com.to_wsl(com.win_tmp())
    os.makedirs(d, exist_ok=True)
    return d


def _stencil(a) -> str:
    """Stencil reference for drop ops: the plugin's own committed .vssx by absolute path, so a bare `visiowork.vssx` need not
    be open in Visio or sit next to the document (dry-run keeps the bare name: the simulator resolves it by name)."""
    from visiowork.stencil import build as sbuild
    if getattr(a, "dry_run", False) or not sbuild.OUT_VSSX.exists():
        return sbuild.OUT_VSSX.name
    return sbuild.local_vssx()


def _tag() -> str:
    return uuid.uuid4().hex[:8]


def _print_report(rep) -> None:
    print(rep.to_yaml().rstrip())


def _finish(a, kind: str, page: int, rtl=None) -> int:
    """Post-write: audit the live document, export a PNG, print both. Never saves."""
    ctx = runner.LintCtx(rtl=rtl, kind=kind, scope=getattr(a, "scope", None) or None)
    doc = com.read(a.doc, page)          # only the page just written: a whole-document read grows with every page
    if kind == "block":                  # B010 needs every page name (a link target is another page): a names-only read
        ctx.page_names = set(com.page_names(a.doc))
    rep = runner.run(doc, audit_mod.default_rules(kind), ctx)
    png = com.export_png(a.doc, page, os.path.join(_outdir(), f"visiowork-{kind}-{_tag()}.png"))
    _print_report(rep)
    print(f"png: {png}")
    print("(not saved: review in Visio, save yourself)")
    return 0 if rep.status == "PASS" else 1


def _dry(a, kind: str, ops, rtl=None) -> int:
    from visiowork.sim import FakeVisio
    d = _outdir()
    p = os.path.join(d, f"visiowork-dry-{kind}-{_tag()}.ops.json")
    with open(p, "w", encoding="utf-8") as f:
        f.write(ops.to_json())
    sim = FakeVisio()
    while len(sim.doc.pages) < a.page:     # the real page is the user's: a dry run simply has as many pages as needed
        sim.apply(_page_ops("", 11, 8.5), 1)
    sim.apply(ops, a.page)
    pg = sim.doc.pages[a.page - 1]       # the real page is the user's; size the simulated one to fit the drawing
    if pg.shapes:
        pg.width = max(pg.width, max(s.bbox()[2] for s in pg.shapes.values()) + 0.5)
        pg.height = max(pg.height, max(s.bbox()[3] for s in pg.shapes.values()) + 0.5)
    rep = runner.run(sim.doc, audit_mod.default_rules(kind), runner.LintCtx(rtl=rtl, kind=kind, scope=getattr(a, "scope", None) or None))
    print(f"ops: {p}")
    _print_report(rep)
    return 0 if rep.status == "PASS" else 1


def _page_ops(name: str, w: float, h: float):
    from visiowork.ops import Ops
    o = Ops()
    o.add("add_page", name=name, width=w, height=h)
    return o


def _emit(a, kind: str, ops, rtl=None) -> int:
    if a.dry_run:
        return _dry(a, kind, ops, rtl)
    if _via_vsdx(a):
        return _emit_vsdx(a, kind, ops, rtl)
    if not a.doc:
        a._ap.error("--doc is required (unless --dry-run)")
    com.apply(a.doc, ops, a.page)
    return _finish(a, kind, a.page, rtl)


def _via_vsdx(a) -> bool:
    return getattr(a, "via", "com") == "vsdx" and not getattr(a, "dry_run", False)


def _vsdx_report(a, kind: str, res, page: int, rtl=None) -> int:
    """After a generated write: the audit reads the saved XML (Visio-recalculated) and the PNG is Visio's; without Visio both wait."""
    from visiowork.vsdx import read as vread
    print(f"doc: {res.path}")
    if not res.finalized:
        print("generated without Visio: open it in Visio once (it recalculates on open) for the audit and the PNG, "
              "or rerun where Windows Visio is reachable")
    chk = _check_report(res.path, pages=[page])
    if getattr(a, "check", "fail") == "warn":
        chk = 0
    if not res.finalized:
        return chk
    doc = vread.read(res.path, page)
    ctx = runner.LintCtx(rtl=rtl, kind=kind, scope=getattr(a, "scope", None) or None)
    if kind == "block":
        ctx.page_names = {p.name for p in vread.read(res.path).pages}
    rep = runner.run(doc, audit_mod.default_rules(kind), ctx)
    _print_report(rep)
    if res.png:
        print(f"png: {res.png}")
    return 0 if rep.status == "PASS" and chk == 0 else 1


def _vcd_args(a) -> list:
    from visiowork import check as chk_mod
    return [chk_mod.parse_vcd_arg(x) for x in (getattr(a, "vcd_window", None) or [])]


def _check_report(path, vcd_root=None, pages=None) -> int:
    """`visiowork check` on the finished file: the page(s) a build just wrote (`pages`; None = every page) and the document-level
    rules, printed under `check:`; 1 when it reports an error. A build adding page N does not re-judge pages 1..N-1."""
    from visiowork import check as chk_mod
    rep = chk_mod.check(path, vcd_root, pages=pages)
    print("check:")
    print("\n".join("  " + ln for ln in rep.to_yaml().rstrip().split("\n")))
    _check_summary(rep, path)
    return 0 if rep.status == "PASS" else 1


def _check_summary(rep, path) -> None:
    """One line per rule at the very end (grep-able across many builds): `check: FAIL <file> D001 error x3: <first message>`."""
    by: dict = {}
    for v in rep.violations:
        if v.severity in ("error", "warn"):
            by.setdefault((v.rule, v.severity), []).append(v)
    name = os.path.basename(str(path))
    if rep.hand_drawn:
        print(f"check: {name}: {rep.hand_drawn_line()}")
    if not by:
        print(f"check: PASS {name}")
        return
    for (rule, sev), vs in sorted(by.items(), key=lambda x: (x[0][1] != "error", x[0][0])):
        msg = " ".join(vs[0].message.split())
        print(f"check: {rep.status} {name} p{vs[0].page} {rule} {sev} x{len(vs)}: {msg[:160]}")


def cmd_check(a) -> int:
    from visiowork import check as chk_mod
    try:
        vcds = _vcd_args(a)
    except ValueError as e:
        print(str(e), file=sys.stderr)
        return 2
    rep = chk_mod.check(a.doc, a.vcd_root, vcds)
    text = rep.to_yaml()
    if a.report:
        with open(a.report, "w", encoding="utf-8") as f:
            f.write(text)
        print(f"report: {a.report}")
    print(text.rstrip())
    _check_summary(rep, a.doc)
    return 0 if rep.status == "PASS" else 1


def _emit_vsdx(a, kind: str, ops, rtl=None) -> int:
    from visiowork.vsdx import deliver
    from visiowork.vsdx.interp import Backend
    if not a.doc:
        a._ap.error("--doc is required (unless --dry-run)")
    doc = deliver.open_doc(a.doc)
    deliver.target_page(doc, a.page)
    be = Backend(doc)
    be.apply(ops.ops, a.page)
    be.finish()
    png = os.path.join(_outdir(), f"visiowork-{kind}-{_tag()}.png") if deliver.visio_available() else None
    return _vsdx_report(a, kind, deliver.write(doc, a.doc, a.page, png), a.page, rtl)


# ---- commands
def cmd_attach(a) -> int:
    com.attach(a.doc)
    return 0


def cmd_page_add(a) -> int:
    if _via_vsdx(a):
        from visiowork.vsdx import deliver
        new = not os.path.exists(a.doc)
        doc = deliver.open_doc(a.doc)
        if new:             # a new document: its (empty) first page is the one added
            pg = doc.page(1)
            if a.name:
                for k, v in (("NameU", a.name), ("IsCustomNameU", "1"), ("Name", a.name), ("IsCustomName", "1")):
                    pg.el.set(k, v)
            pg.set_size(a.width, a.height)
        else:
            doc.add_page(a.name or "", a.width, a.height)
        n = len(doc.pages)
        res = deliver.write(doc, a.doc, n)
        print(f"doc: {res.path}")
        print(f"page: {n}")
        return 0
    com.apply(a.doc, _page_ops(a.name or "", a.width, a.height), 1)
    n = len(com.read(a.doc).pages)
    print(f"page: {n}")
    print("(not saved: review in Visio, save yourself)")
    return 0


def cmd_page_size(a) -> int:
    from visiowork.ops import Ops
    o = Ops()
    o.add("set_page_size", page=a.page, width=a.width, height=a.height)
    if _via_vsdx(a):
        from visiowork.vsdx import deliver
        if not os.path.exists(a.doc):
            raise FileNotFoundError(f"document not found: {a.doc} (create it with `page add`)")
        doc = deliver.open_doc(a.doc)
        doc.page(a.page).set_size(a.width, a.height)
        res = deliver.write(doc, a.doc, a.page)
        print(f"doc: {res.path}")
        print(f"page {a.page}: {a.width} x {a.height} in (pinned)")
        return 0
    com.apply(a.doc, o, a.page)
    print(f"page {a.page}: {a.width} x {a.height} in")
    print("(not saved: review in Visio, save yourself)")
    return 0


def cmd_read(a) -> int:
    doc = com.read(a.doc)
    with open(a.out, "w", encoding="utf-8") as f:
        f.write(doc.to_json())
    print(f"model: {a.out}")
    return 0


def cmd_wave_import(a) -> int:
    from visiowork.wave import build, codec, style, vcd
    if a.wavedrom:
        with open(a.wavedrom, encoding="utf-8") as f:
            wd = codec.parse_wavedrom(f.read())
    else:
        if not a.signals:
            a._ap.error("--vcd needs --signals")
        sigs = list(dict.fromkeys(list(a.signals) + list(a.clocks or [])))
        try:
            tr = vcd.read_vcd(a.vcd, sigs)
            t_end = a.t_end if a.t_end is not None else max((t for v in tr.values() for t, _ in v), default=0)
            notes: list = []
            wd = vcd.quantize(tr, t_end, list(a.clocks or []), timescale_ns=vcd.vcd_timescale_ns(a.vcd),
                              report=notes, t_start=a.t_start)
        except vcd.LaneTooLong as e:
            print(f"{e}: stop and ask the user (narrow --t-start/--t-end?); lanes are limited to 400 cells",
                  file=sys.stderr)
            return 2
        for n in notes:
            print(f"note: {n}")
    if a.colors:
        try:
            vcd.apply_colors(wd, a.colors)
        except ValueError as e:
            print(str(e), file=sys.stderr)
            return 2
    if a.roles:
        try:
            style.apply_roles(wd, a.roles)
        except ValueError as e:
            print(str(e), file=sys.stderr)
            return 2
    if not a.plain:             # house style where the source leaves the look open (lane roles, domain groups, reset spans)
        for line in style.apply_defaults(wd, reset_spans=bool(a.vcd)):
            print(f"note: {line}")
    grow = None
    if a.origin:
        ox, oy = (float(x) for x in a.origin.split(","))
    elif _via_vsdx(a):
        # the page sized to the content (the new page's default Letter size left half of it empty): the page title just below its
        # top edge, the figure from there down, a margin all round
        scale, _, ox, nc = build.layout(wd, a.unit_in)
        above, below = build.content_height(wd, ruler=build.ruler_on(wd, a.ruler), scale=scale, unit_in=a.unit_in)
        ph = round(above + below + 0.8, 3)
        grow = (round(ox + build.content_width(wd, a.unit_in, nc) + 0.5, 3), ph)
        oy = ph - 0.4 - above
    else:       # lanes are stacked downward from the origin: start high enough to keep them on a tall page
        ox, oy = 1.0, 1.5 + (build.LANE_PITCH + build.HEADER_H) * len(wd.lanes) + build.BLOCK_EXTRA * (lambda k: k if k > 1 else 0)(len(build.blocks(wd)))
    notes = []
    if a.vcd:               # the VCD window, so `visiowork check` can compare every drawn lane with the trace it came from
        ts = vcd.vcd_timescale_ns(a.vcd)
        wd.vcd, wd.window_ns = os.path.abspath(a.vcd), (a.t_start * ts, t_end * ts)
    if any(ln.runs for ln in wd.lanes) and getattr(a, "via", "vsdx") == "com" and not a.dry_run:
        print("run lanes (exact times) are generated with --via vsdx only (the COM builder has no per-cell durations): "
              "drop --via com", file=sys.stderr)
        return 2
    ops = build.page_ops(wd, a.page, (ox, oy), a.unit_in, stencil=_stencil(a), notes=notes, edge_route=a.edge_route, ruler=a.ruler)
    if grow:
        ops.add("set_page_size", page=a.page, width=grow[0], height=grow[1])
    for n in notes:
        print(f"note: {n}")
    return _emit(a, "waveform", ops)


def cmd_wave_readback(a) -> int:
    from visiowork.wave import codec, readback
    doc = com.read(a.doc)
    text = codec.emit_wavedrom(readback.to_wavedoc(doc.pages[a.page - 1], a.diagram))
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            f.write(text)
        print(f"wavedrom: {a.out}")
    else:
        print(text)
    return 0


def _wave_edit(a, make) -> int:
    doc = com.read(a.doc, a.page)
    ops = make(doc.pages[0])
    com.apply(a.doc, ops, a.page)
    return _finish(a, "waveform", a.page)


def _target(a) -> tuple:
    """(lane id, diagram id) from --lane / --diagram: exactly one may be given (neither = the page's only diagram)."""
    if a.lane is not None and a.diagram is not None:
        a._ap.error("give --lane or --diagram, not both")
    if a.lane is None and a.diagram is None and not a.all:
        a._ap.error("name the target: --lane ID, --diagram ID, or --all (every lane of the page's only diagram)")
    return a.lane, a.diagram


def cmd_wave_set_period(a) -> int:
    from visiowork.wave import build
    lane, dg = _target(a)
    return _wave_edit(a, lambda pg: build.set_period(pg, lane, a.period, dg))


def cmd_wave_set_phase(a) -> int:
    from visiowork.wave import build
    lane, dg = _target(a)
    return _wave_edit(a, lambda pg: build.set_phase(pg, lane, a.phase, a.lead, dg))


def cmd_wave_set_unit(a) -> int:
    from visiowork.wave import build
    if a.unit_in is None and a.name_col is None:
        a._ap.error("give --unit-in and / or --name-col")
    return _wave_edit(a, lambda pg: build.set_unit(pg, a.diagram, a.unit_in, a.name_col))


def cmd_wave_insert_cycle(a) -> int:
    from visiowork.wave import build
    return _wave_edit(a, lambda pg: build.insert_cycle(pg, a.col, a.lanes, a.diagram, a.count))


def cmd_wave_add_lane(a) -> int:
    from visiowork.wave import build
    return _wave_edit(a, lambda pg: build.add_lane(pg, a.after, a.name, a.cycles, a.value, a.diagram, _stencil(a)))


def cmd_wave_delete_lane(a) -> int:
    from visiowork.wave import build
    return _wave_edit(a, lambda pg: build.delete_lane(pg, a.lane, a.diagram))


def cmd_wave_sweep(a) -> int:
    from visiowork.wave import build
    return _wave_edit(a, lambda pg: build.sweep(pg, a.diagram))


def _offset(ap, text: str) -> tuple:
    try:
        dx, dy = (float(v) for v in text.split(","))
    except ValueError:
        ap.error(f"--offset must be DX,DY in inches, got {text!r}")
    return dx, dy


def cmd_schem_build(a) -> int:
    from visiowork.schem import build, spec
    sp = spec.load_spec(a.spec)
    rtl = audit_mod.rtl_from_args(a._ap, a)
    dx, dy = _offset(a._ap, a.offset)
    if dx or dy:
        sp = spec.translate(sp, dx, dy)
    pages = None
    if sp.submodules:               # a black-box link needs its target page in the document (a dry run has none)
        pages = set()
        if _via_vsdx(a):
            if a.doc and os.path.exists(a.doc):
                from visiowork.vsdx import read as vread
                pages = {p.name for p in vread.read(a.doc).pages}
        elif not a.dry_run and a.doc:
            pages = set(com.page_names(a.doc))
    for b in build.missing_links(sp, pages):
        print(f"note: black box {b.inst} links to page {b.link!r}, which is not in the document: no hyperlink drawn "
              f"(build that page first, then rebuild this one)")
    ops = build.schem_ops(sp, a.page, _stencil(a), a.scope, pages)
    return _emit(a, "schematic", ops, rtl)


def cmd_schem_tree(a) -> int:
    """Print the RTL instance tree (yosys) the drawn hierarchy is chosen from: which levels become module boxes, which sub-IPs black boxes."""
    from visiowork.rtl import tree
    if not a.rtl_files:
        a._ap.error("--rtl-files and --top are required")
    rtl = audit_mod.rtl_from_args(a._ap, a)
    for line in tree.lines(rtl, a.top):
        print(line)
    return 0


def cmd_block_build(a) -> int:
    from visiowork.block import build, spec
    sp = spec.load(a.spec)          # SpecError (a ValueError): bad input / label limits R2, R3 -> rc 2, before any COM
    dx, dy = _offset(a._ap, a.offset)
    pages, layers = set(), set()    # a dry run has no document: no page exists to link to
    if _via_vsdx(a):
        if not a.doc:
            a._ap.error("--doc is required (unless --dry-run)")
        if os.path.exists(a.doc):     # a new page has no layers yet; links may point at any page of the file
            from visiowork.vsdx import read as vread
            pages = {p.name for p in vread.read(a.doc).pages}
    elif not a.dry_run:
        if not a.doc:
            a._ap.error("--doc is required (unless --dry-run)")
        doc = com.read(a.doc, a.page)                       # only the target page's shapes; the page names come cheap
        build.check_page_empty(doc, a.page, a.scope)        # first version only: never draw over an existing diagram
        pages = set(com.page_names(a.doc))
        layers = set(next(p for p in doc.pages if p.index == a.page).layers)       # a second diagram (other --scope) on the page shares them
    # a stored route is written into the file (--via vsdx); a live Visio routes its own connectors
    ops = build.block_ops(sp, a.page, _stencil(a), a.scope, (dx, dy), pages, layers, routed=getattr(a, "via", "vsdx") == "vsdx",
                          router=getattr(a, "router", None) or "")
    if ops.router:
        print(f"router: {ops.router}")
    # post-audit: audit.default_rules("block") = the common rules + the B-rules once skills/drawing-block-diagram/rules.yaml exists (Task A4)
    return _emit(a, "block", ops)


def cmd_block_style(a) -> int:
    """The look of a reference drawing as a `style:` block for a block.yaml (the user's own page is the standard, not the plugin's)."""
    from visiowork.block import style
    from visiowork.vsdx import read as vread
    doc = vread.read(a.doc)
    pg = next((p for p in doc.pages if p.index == a.page), None)
    if pg is None:
        raise ValueError(f"page {a.page} does not exist")
    print(style.to_yaml(style.extract(a.doc, pg)), end="")
    return 0


def _xy(ap, text: str, what: str, ints: bool = False) -> tuple:
    try:
        v = tuple((int if ints else float)(x) for x in text.split(","))
        if len(v) != 2:
            raise ValueError
    except ValueError:
        ap.error(f"{what} must be two comma-separated {'integers' if ints else 'numbers'}, got {text!r}")
    return v


def _block_edit(a, make) -> int:
    """Block edit commands: read the page model, emit ops against it, apply, then audit (never saves)."""
    from visiowork.block import edit
    if not a.doc:
        a._ap.error("--doc is required")
    doc = com.read(a.doc, a.page)
    pg = next((p for p in doc.pages if p.index == a.page), None)
    if pg is None:
        raise ValueError(f"page {a.page} does not exist")
    ed = edit.Edit(pg, a.scope, _stencil(a), set(com.page_names(a.doc)))
    ops = make(ed)
    for n in ed.notes:
        print(f"note: {n}")
    if ops.ops:
        com.apply(a.doc, ops, a.page)
    return _finish(a, "block", a.page)


def cmd_block_add(a) -> int:
    cell = _xy(a._ap, a.cell, "--cell", True) if a.cell else None
    at = _xy(a._ap, a.at, "--at") if a.at else None
    return _block_edit(a, lambda e: e.add(a.id, a.name, a.note, a.role, cell, at, a.shared, a.gated, a.link, a.parent, a.side))


def cmd_block_rm(a) -> int:
    return _block_edit(a, lambda e: e.rm(a.id))


def cmd_block_connect(a) -> int:
    return _block_edit(a, lambda e: e.connect(a.src, a.dst, a.label, a.flow, a.bus, a.layer))


def cmd_block_disconnect(a) -> int:
    return _block_edit(a, lambda e: e.disconnect(a.src, a.dst, a.label))


def cmd_block_label(a) -> int:
    if a.edge:
        parts = a.edge.split(",")
        if len(parts) != 2:
            a._ap.error("--edge must be FROM,TO")
        return _block_edit(a, lambda e: e.label(edge=tuple(parts), text=a.text))
    return _block_edit(a, lambda e: e.label(a.id, a.name, a.note))


def cmd_block_set(a) -> int:
    return _block_edit(a, lambda e: e.set(a.id, a.role, a.gated, a.link, a.shared, e.b.link_pages))


def cmd_block_move(a) -> int:
    cell = _xy(a._ap, a.cell, "--cell", True) if a.cell else None
    at = _xy(a._ap, a.at, "--at") if a.at else None
    return _block_edit(a, lambda e: e.move(a.id, cell, at, a.parent))


def cmd_block_align(a) -> int:
    return _block_edit(a, lambda e: e.align(a.row, a.col, a.parent))


def cmd_block_relayout(a) -> int:
    return _block_edit(a, lambda e: e.relayout(a.row, a.parent))


def cmd_block_adopt(a) -> int:
    return _block_edit(a, lambda e: e.adopt(a.shape, a.role, a.id, a.flow, a.label, a.bus, a.layer))


def cmd_audit(a) -> int:
    return audit_mod.run_args(a._ap, a)


def cmd_masters(a) -> int:
    from visiowork import masters
    return masters.main()


def cmd_export(a) -> int:
    out = a.png if isinstance(a.png, str) else os.path.join(_outdir(), f"visiowork-p{a.page}-{_tag()}.png")
    print(f"png: {com.export_png(a.doc, a.page, out)}")
    return 0


def cmd_preview(a) -> int:
    from visiowork import preview
    out = a.out or os.path.join(_outdir(), f"visiowork-preview-p{a.page}-{_tag()}.svg")
    try:
        preview.write(a.doc, a.page, out, a.dpi)
    except ImportError:
        print("a .png preview needs Pillow (pip install Pillow); write .svg instead (--out x.svg)", file=sys.stderr)
        return 2
    except (ValueError, OSError) as e:
        print(f"preview: {e}", file=sys.stderr)
        return 2
    from visiowork.vsdx.effective import load
    for index, m in load(a.doc).lost:
        if index == a.page:
            print(f"preview: the master {m.name or 'ID ' + m.mid!r} is missing or empty: {len(m.ids)} shape(s) are drawn without it "
                  "(see `check`)", file=sys.stderr)
    print(f"preview: {out}")
    print("note: an approximation drawn from the document model (no Visio): check layout, colours and wiring, not exact looks")
    return 0


def cmd_render(a) -> int:
    from visiowork import render
    out = a.out or os.path.join(_outdir(), f"visiowork-render-p{a.page}-{_tag()}.png")
    try:
        render.render(a.doc, a.page, out, a.dpi, a.raw)
    except render.Unavailable as e:
        print(f"render: {e}", file=sys.stderr)
        return 3
    except (render.RenderError, ValueError, OSError) as e:
        print(f"render: {e}", file=sys.stderr)
        return 2
    print(f"render: {out}")
    print("note: drawn by LibreOffice from the stored XML (a second opinion beside `preview`, not what Visio shows): a route Visio "
          "picks itself may differ, line jumps and exact text metrics are not there")
    return 0


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="visiowork", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True, metavar="command")

    def add(parent, name, fn, help_, doc_required=True):
        p = parent.add_parser(name, help=help_, description=help_)
        p.add_argument("--doc", required=doc_required, help="Visio file (Windows or WSL path)")
        p.set_defaults(fn=fn, _ap=p)
        return p

    def via(p):
        p.add_argument("--check", choices=("fail", "warn"), default="fail",
                       help="--via vsdx runs `visiowork check` on the page written (and the document-level rules): fail (default) = exit 1 when it reports an error; "
                            "warn = print it (one `check:` summary line per rule at the end) and exit 0, e.g. to build every page first")
        p.add_argument("--via", choices=("vsdx", "com"), default="vsdx",
                       help="vsdx (default): generate the NEW page into the .vsdx file (refused while it is open in Visio); "
                            "com: draw through Visio into the live document")

    p = add(sub, "check", cmd_check, "check a FINISHED .vsdx before handing it to a user (waveforms against their VCD, glitches, "
                                     "unconnected pins, overlaps, stencil, IP-block layout, page names): exit 1 on any error. A page a person drew in Visio "
                                     "(nothing on it comes from visiowork) is recognised by itself and judged by rules for hand-drawn pages")
    p.add_argument("--vcd-root", help="folder holding the VCD files the waveforms were imported from (when not at their recorded path)")
    p.add_argument("--vcd", dest="vcd_window", action="append", metavar="PAGE=FILE:T0_NS:T1_NS",
                   help="the VCD and window (ns) the waveform on PAGE (number or name) was drawn from; overrides what the diagram records")
    p.add_argument("--report", help="also write the YAML report to this file")
    add(sub, "attach", cmd_attach, "open/attach the document (an open one is used in place)")
    p = add(sub, "read", cmd_read, "dump the document model as JSON")
    p.add_argument("--out", required=True)

    pgs = sub.add_parser("page", help="page commands").add_subparsers(dest="sub", required=True, metavar="page-command")
    p = add(pgs, "add", cmd_page_add, "append a page (--via vsdx: written to the file, created if missing; --via com: not saved)")
    via(p)
    p.add_argument("--name", help="page name (default: Visio's)")
    p.add_argument("--width", type=float, default=11.0, help="inches (default 11)")
    p.add_argument("--height", type=float, default=8.5, help="inches (default 8.5)")
    p = add(pgs, "size", cmd_page_size, "set and pin a page's size in inches (--via vsdx: written to the file; --via com: not saved)")
    via(p)
    p.add_argument("--page", type=int, required=True)
    p.add_argument("--width", type=float, required=True)
    p.add_argument("--height", type=float, required=True)

    w = sub.add_parser("wave", help="waveform commands").add_subparsers(dest="sub", required=True, metavar="wave-command")
    p = add(w, "import", cmd_wave_import, "draw lanes from WaveDrom or VCD onto a NEW page (audit + PNG follow)", False)
    via(p)
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--wavedrom", metavar="FILE")
    g.add_argument("--vcd", metavar="FILE")
    p.add_argument("--signals", nargs="+", help="VCD hierarchical paths to draw")
    p.add_argument("--clocks", nargs="+", help="VCD paths drawn as clocks")
    p.add_argument("--colors", nargs="+", metavar="NAME=#HEX", help="lane colours (lane name or VCD path = #rrggbb / blue green orange red grey)")
    p.add_argument("--roles", nargs="+", metavar="NAME=ROLE",
                   help="lane roles (lane name or VCD path = clock reset input output cdc sync data): pick the default colour / weight")
    p.add_argument("--plain", action="store_true",
                   help="no house-style defaults (role colours, clock-domain groups, reset spans): draw exactly what the source says")
    p.add_argument("--t-start", type=int, default=0, help="window start in VCD ticks (earlier samples fold into lead)")
    p.add_argument("--t-end", type=int, help="window end in VCD ticks (default: last change)")
    p.add_argument("--page", type=int, required=True, help="target page (1-based; create it first with `page add`)")
    p.add_argument("--origin", metavar="X,Y", help="top-left in inches (default: 1.0 and high enough for all lanes)")
    p.add_argument("--unit-in", type=float, default=0.3, help="inches per base time unit")
    p.add_argument("--edge-route", choices=("auto", "straight", "elbow"),
                   help="arrows: auto (an arrow over 3+ lane rows is an elbow), straight, elbow (default: the source's "
                        "visiowork.edge_route, else auto); WaveDrom -| / |- / -|- shapes are always orthogonal")
    p.add_argument("--ruler", choices=("auto", "on", "off"), default="auto",
                   help="a ns time axis under each diagram: auto = the source's visiowork.ruler, else on for a page with run lanes")
    p.add_argument("--dry-run", action="store_true", help="simulate in memory, no COM")
    p = add(w, "readback", cmd_wave_readback, "read the drawn lanes back as WaveDrom JSON")
    p.add_argument("--page", type=int, default=1)
    p.add_argument("--diagram", type=int, help="diagram shape id, D (needed when the page has more than one wave diagram)")
    p.add_argument("--out")
    def target(p):
        p.add_argument("--page", type=int, default=1)
        p.add_argument("--lane", type=int, help="lane shape id (one lane)")
        p.add_argument("--diagram", type=int, help="diagram shape id, D (every lane of it)")
        p.add_argument("--all", action="store_true", help="every lane of the page's only diagram")

    p = add(w, "set-period", cmd_wave_set_period, "change Period of a lane or of every lane of a diagram (not saved)")
    target(p)
    p.add_argument("--period", type=int, required=True)
    p = add(w, "set-phase", cmd_wave_set_phase, "change Phase of a lane or of every lane of a diagram (not saved)")
    target(p)
    p.add_argument("--phase", type=int, required=True)
    p.add_argument("--lead", help="level drawn over the phase spacer (0/1/x/z)")
    p = add(w, "set-unit", cmd_wave_set_unit, "change a diagram's Unit / NameCol: every lane re-flows (not saved)")
    p.add_argument("--page", type=int, default=1)
    p.add_argument("--diagram", type=int, help="diagram shape id, D (default: the page's only diagram)")
    p.add_argument("--unit-in", type=float, help="inches per base time unit")
    p.add_argument("--name-col", type=float, help="width of the name column in inches")
    p = add(w, "insert-cycle", cmd_wave_insert_cycle, "insert one cycle at column K in every lane (or the named ones); not saved")
    p.add_argument("--page", type=int, default=1)
    p.add_argument("--col", type=int, required=True, help="0-based column; the new cell copies the previous one (K = length appends)")
    p.add_argument("--lanes", nargs="+", metavar="NAME", help="lane names or shape ids (default / 'all': every lane of the diagram)")
    p.add_argument("--diagram", type=int, help="diagram shape id, D (default: the page's only diagram)")
    p.add_argument("--count", type=int, default=1, help="how many cycles to insert (default 1)")
    p = add(w, "add-lane", cmd_wave_add_lane, "add a lane below an existing one (not saved)")
    p.add_argument("--page", type=int, default=1)
    p.add_argument("--after", required=True, help="lane name or shape id the new lane goes below ('top' = first)")
    p.add_argument("--name", required=True, help="name of the new lane")
    p.add_argument("--cycles", type=int, default=8, help="cycles of the new lane (default 8)")
    p.add_argument("--value", default="0", help="level of every new cycle (0 1 x z p n |; default 0)")
    p.add_argument("--diagram", type=int, help="diagram shape id, D (default: the page's only diagram)")

    p = add(w, "delete-lane", cmd_wave_delete_lane, "delete a lane (soft delete + sweep every soft-deleted lane of the diagram; not saved)")
    p.add_argument("--page", type=int, default=1)
    p.add_argument("--lane", required=True, help="lane name or shape id")
    p.add_argument("--diagram", type=int, help="diagram shape id, D (default: the page's only diagram)")
    p = add(w, "sweep", cmd_wave_sweep, "remove the soft-deleted lanes a right-click delete left in a diagram (not saved)")
    p.add_argument("--page", type=int, default=1)
    p.add_argument("--diagram", type=int, help="diagram shape id, D (default: the page's only diagram)")

    s = sub.add_parser("schem", help="schematic commands").add_subparsers(dest="sub", required=True, metavar="schem-command")
    p = add(s, "build", cmd_schem_build, "draw a schematic from a spec onto a NEW page (audit + PNG follow)", False)
    via(p)
    p.add_argument("--spec", required=True)
    p.add_argument("--page", type=int, default=1)
    p.add_argument("--offset", default="0,0", metavar="DX,DY", help="shift every spec coordinate by DX,DY inches (default 0,0)")
    p.add_argument("--scope", default="", help="write Shape Data Scope=NAME on every shape of this schematic (default: none)")
    audit_mod.add_rtl_args(p)
    p.add_argument("--dry-run", action="store_true", help="simulate in memory, no COM")
    p = s.add_parser("tree", help="print the RTL instance tree (yosys) to choose the drawn hierarchy from",
                     description="print the RTL instance tree (yosys): inst : module (params), indented per level")
    audit_mod.add_rtl_args(p)
    p.set_defaults(fn=cmd_schem_tree, _ap=p)

    bl = sub.add_parser("block", help="block-diagram commands").add_subparsers(dest="sub", required=True, metavar="block-command")
    p = add(bl, "build", cmd_block_build, "draw the FIRST version of a block diagram from a block.yaml (empty page only; audit + PNG follow)", False)
    via(p)
    p.add_argument("--spec", required=True)
    p.add_argument("--page", type=int, default=1)
    p.add_argument("--offset", default="0,0", metavar="DX,DY", help="shift the whole diagram by DX,DY inches (default 0,0)")
    p.add_argument("--scope", default="", help="write Shape Data Scope=NAME on every shape of this diagram (default: none)")
    p.add_argument("--router", choices=("ports", "maze"), default=None,
                   help="who draws the stored routes of a lanes / flow page (default: the spec's `router`, else ports). ports: "
                        "every edge end on its own port, spread along the block side; maze: the edge-by-edge search of 0.9")
    p.add_argument("--dry-run", action="store_true", help="simulate in memory, no COM")

    p = bl.add_parser("style", help="read a reference page's look (rounding, outline, font size, fills by use count, edge look) and print it "
                                    "as a `style:` block for a block.yaml; the file is only read")
    p.add_argument("--doc", required=True)
    p.add_argument("--page", type=int, default=1)
    p.set_defaults(fn=cmd_block_style, _ap=p)

    def edit_cmd(name, fn, help_):
        q = add(bl, name, fn, help_ + " (golden .vsdx edited in place; not saved; audit + PNG follow)", True)
        q.add_argument("--page", type=int, default=1)
        q.add_argument("--scope", default="", help="only the shapes of this diagram scope (default: all)")
        return q

    p = edit_cmd("add", cmd_block_add, "add a block (or an outside box with a neighbour / service role)")
    p.add_argument("--id", required=True)
    p.add_argument("--name", required=True)
    p.add_argument("--note", default="")
    p.add_argument("--role", default="datapath", help="datapath|control|safety (block), neighbour|service (outside box)")
    p.add_argument("--cell", metavar="R,C", help="grid cell on the page's own frame (small) / parent container (large)")
    p.add_argument("--at", metavar="X,Y", help="centre in inches (instead of --cell)")
    p.add_argument("--side", help="outside box without --at: upstream|downstream|topleft|service")
    p.add_argument("--shared", action="store_true", help="shared / generic utility IP (thin dashed outline)")
    p.add_argument("--gated", default="", metavar="COND", help="parameter condition, e.g. EN=1 (dashed outline + tag)")
    p.add_argument("--link", default="", metavar="PAGE", help="page the block links to")
    p.add_argument("--parent", help="large diagram: the container the block sits in")
    p = edit_cmd("rm", cmd_block_rm, "remove a block / outside box with its edges")
    p.add_argument("--id", required=True)
    p = edit_cmd("connect", cmd_block_connect, "add an edge")
    p.add_argument("--from", dest="src", required=True)
    p.add_argument("--to", dest="dst", required=True)
    p.add_argument("--label", required=True, help="signal / bus name, <= 20 chars")
    p.add_argument("--flow", choices=("data", "control"), default="data")
    p.add_argument("--bus", action="store_true")
    p.add_argument("--layer", choices=("data", "control", "review"), help="default: the flow")
    p = edit_cmd("disconnect", cmd_block_disconnect, "remove an edge")
    p.add_argument("--from", dest="src", required=True)
    p.add_argument("--to", dest="dst", required=True)
    p.add_argument("--label", help="needed when several edges join the same pair")
    p = edit_cmd("label", cmd_block_label, "relabel a block (--name / --note) or an edge (--edge FROM,TO --text)")
    p.add_argument("--id")
    p.add_argument("--name")
    p.add_argument("--note", help='"" clears the note')
    p.add_argument("--edge", metavar="FROM,TO")
    p.add_argument("--text")
    p = edit_cmd("set", cmd_block_set, "change a block's role / gated / link / shared")
    p.add_argument("--id", required=True)
    p.add_argument("--role")
    p.add_argument("--gated", metavar="COND", help='"" clears')
    p.add_argument("--link", metavar="PAGE", help='"" clears')
    p.add_argument("--shared", action=argparse.BooleanOptionalAction, default=None)
    p = edit_cmd("move", cmd_block_move, "move a block to a grid cell or a position")
    p.add_argument("--id", required=True)
    p.add_argument("--cell", metavar="R,C")
    p.add_argument("--at", metavar="X,Y", help="new centre in inches")
    p.add_argument("--parent", help="large diagram: the container whose grid --cell refers to")
    p = edit_cmd("align", cmd_block_align, "snap the blocks of one grid row / column onto the grid line")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--row", type=int)
    g.add_argument("--col", type=int)
    p.add_argument("--parent")
    p = edit_cmd("relayout", cmd_block_relayout, "re-seat one row left to right on columns 0..n-1 (closes gaps, keeps the order)")
    p.add_argument("--row", type=int, required=True)
    p.add_argument("--parent")
    p = edit_cmd("adopt", cmd_block_adopt, "give a shape / connector the user drew by hand its Bk* data")
    p.add_argument("--shape", type=int, required=True, help="Visio shape id")
    p.add_argument("--role", help="shape: datapath|control|safety|neighbour|service|frame")
    p.add_argument("--id", help="BkId (default: the first text line)")
    p.add_argument("--flow", choices=("data", "control"), help="connector: data|control")
    p.add_argument("--label", help="connector: signal / bus name")
    p.add_argument("--bus", action="store_true")
    p.add_argument("--layer", choices=("data", "control", "review"))

    p = sub.add_parser("audit", help="lint the document (see visiowork.audit)")
    audit_mod.add_args(p)
    p.set_defaults(fn=cmd_audit, _ap=p)

    p = sub.add_parser("masters", help="list schematic masters / presets / props / pin offsets (from the stencil source)")
    p.set_defaults(fn=cmd_masters, _ap=p)

    p = add(sub, "preview", cmd_preview, "draw an approximate SVG / PNG of a page from the .vsdx itself (no Visio, no LibreOffice)")
    p.add_argument("--page", type=int, default=1)
    p.add_argument("--out", help="output .svg (default, no dependencies) or .png (needs Pillow); default: an .svg in the out dir")
    p.add_argument("--dpi", type=float, default=100.0, help="PNG pixels per inch")
    p = add(sub, "render", cmd_render, "draw a page with LibreOffice (a reader that is not Visio): a second opinion beside `preview`; "
                                       "exit 3 when LibreOffice / pdftoppm is not installed")
    p.add_argument("--page", type=int, default=1)
    p.add_argument("--out", help="output .png; default: a .png in the out dir")
    p.add_argument("--dpi", type=float, default=100.0, help="PNG pixels per inch")
    p.add_argument("--raw", action="store_true",
                   help="render the file as it is (by default a temporary copy is corrected for two cells libvisio 0.1.7 misreads in "
                        "Visio's own files: TextBkgnd 0 drawn black, an empty text showing the master's placeholder)")
    p = add(sub, "export", cmd_export, "export a page as PNG")
    p.add_argument("--page", type=int, default=1)
    p.add_argument("--png", nargs="?", const=True, default=True, metavar="OUT", help="output file (default: Temp dir)")
    return ap


def _errors() -> tuple:
    import yaml
    from visiowork.rtl.yosys import YosysError
    return (com.ComError, ValueError, KeyError, IndexError, FileNotFoundError, OSError, yaml.YAMLError, YosysError)


def main(argv=None) -> int:
    """rc 0 = PASS, 1 = audit FAIL, 2 = error (bad input / COM / yosys); the message goes to stderr."""
    a = parser().parse_args(argv)
    try:
        return a.fn(a)
    except _errors() as e:
        print(f"error: {type(e).__name__}: {e}" if not str(e) or isinstance(e, (KeyError, IndexError)) else f"error: {e}",
              file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
