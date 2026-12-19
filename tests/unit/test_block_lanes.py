"""Large block diagrams in `layout: lanes`, the `style` block, `show_id`, stored routes and `block style`."""
import subprocess
import sys

import pytest
import yaml

from visiowork import audit as audit_mod
from visiowork import textw
from visiowork.block import build as B
from visiowork.block import edit as E
from visiowork.block import layout as L
from visiowork.block import route as R
from visiowork.block import spec as S
from visiowork.block import style as ST
from visiowork.lint import runner
from visiowork.sim import FakeVisio
from visiowork.vsdx.read import read

LANES = """
kind: large
title: chip_top
layout: lanes
show_id: false
show_control: true
style:
  rounding: 0.1575
  line_color: "#000000"
  line_weight: 1.5
  font_size: 12
  label_size: 9
  edge_weight: 1
  bus_weight: 1.5
  arrow: 4
  control_color: "#000000"
  control_pattern: 1
  container_fills: ["#f2f2f2", "#f4cb9f", "#f9e5cf"]
  classes:
    tx: {fill: "#f9cec3", label: transmit}
    rx: {fill: "#e1eee8", label: receive}
    cfg: {fill: "#d8d8d8", label: registers}
    sync: {fill: "#dacdb7", label: synchroniser}
lanes:
  - {id: svc}
  - {id: tx, fill: "#f39e87"}
  - {id: mid}
  - {id: rx, fill: "#c3ddd1"}
containers:
  - {id: chip_top, name: chip_top, cell: [0, 0]}
  - {id: pipe_core, name: pipe_core, parent: chip_top, cell: [0, 0]}
  - {id: stage_a, name: stage_a, parent: pipe_core, cell: [0, 0], lanes: {tx: stage_a_tx, rx: stage_a_rx}}
  - {id: stage_b, name: stage_b, parent: pipe_core, cell: [0, 1], lanes: {tx: stage_b_tx, rx: stage_b_rx}}
  - {id: pad, name: pad, cell: [0, 1]}
blocks:
  - {id: cfg_a, name: regs_core, role: control, class: cfg, parent: pipe_core, lane: svc, cell: [0, 1]}
  - {id: t1, name: "xfer_a\\nWIDE_EN=1", role: datapath, class: tx, parent: stage_a, lane: tx, cell: [0, 0]}
  - {id: t2, name: check_unit, role: datapath, class: tx, parent: stage_a, lane: tx, cell: [0, 1]}
  - {id: t1b, name: xfer_a, note: second channel, role: datapath, class: tx, parent: stage_a, lane: tx, cell: [1, 0]}
  - {id: t3, name: pulse_a, role: datapath, class: tx, parent: stage_b, lane: tx, cell: [0, 0]}
  - {id: sy, name: sync_cell, role: control, class: sync, parent: stage_a, lane: mid, cell: [0, 1]}
  - {id: r1, name: xfer_b, role: datapath, class: rx, parent: stage_a, lane: rx, cell: [0, 0]}
  - {id: r2, name: alarm_hub, role: datapath, class: rx, parent: stage_a, lane: rx, cell: [0, 1]}
  - {id: r3, name: pulse_b, role: datapath, class: rx, parent: stage_b, lane: rx, cell: [0, 0]}
  - {id: io, name: line_io, role: datapath, class: tx, parent: pad, lane: tx, cell: [0, 0]}
  - {id: ii, name: line_in, role: datapath, class: rx, parent: pad, lane: rx, cell: [0, 0]}
edges:
  - {from: t1, to: t2, label: "64", bus: true}
  - {from: t2, to: t3, label: data, bus: true}
  - {from: t1b, to: t3, label: data_b, bus: true}
  - {from: t3, to: io, label: line, bus: true}
  - {from: ii, to: r3, label: line, bus: true}
  - {from: r3, to: r2, label: data, bus: true}
  - {from: r2, to: r1, label: data, bus: true}
  - {from: r2, to: sy, label: stop_req, kind: control}
  - {from: sy, to: t2, label: stop_req, kind: control}
  - {from: r3, to: t3, label: hold_req, kind: control}
  - {from: cfg_a, to: t3, label: cfg, kind: control}
"""

GRID = """
kind: large
title: chip_top
style:
  rounding: 0.1
  classes: {tx: {fill: "#f9cec3", label: transmit}}
containers:
  - {id: core, name: core, cell: [0, 0], class: tx}
blocks:
  - {id: a, name: xfer_a, role: datapath, class: tx, parent: core, cell: [0, 0]}
  - {id: b, name: check_unit, role: control, parent: core, cell: [0, 1]}
edges:
  - {from: a, to: b, label: data, bus: true}
"""

SMALL = """
kind: small
title: pipe_core
blocks:
  - {id: s0, name: xfer_a, role: datapath, cell: [1, 0]}
  - {id: s1, name: check_unit, role: datapath, cell: [1, 1]}
  - {id: s2, name: alarm_hub, role: control, cell: [0, 1]}
edges:
  - {from: s0, to: s1, label: data, bus: true}
  - {from: s1, to: s2, label: flag, kind: control}
  - {from: s2, to: s0, label: hold, kind: control}
"""


def sp(text, **upd):
    d = yaml.safe_load(text)
    d.update(upd)
    s = S.from_dict(d)
    S.validate(s)
    return s


def drawn(s, **kw):
    v = FakeVisio()
    v.apply(B.block_ops(s, link_pages=set(), **kw), 1)
    return v


def errors(v):
    rep = runner.run(v.doc, audit_mod.default_rules("block"), runner.LintCtx(kind="block", page_names={p.name for p in v.doc.pages}))
    return [(x.rule, x.message) for x in rep.violations if x.severity == "error"]


def by_id(pg, bid):
    return next(s for s in pg.shapes.values() if not s.one_d and s.data.get("BkId") == bid)


def cli(*args):
    return subprocess.run([sys.executable, "-m", "visiowork", *args], capture_output=True, text=True)


# ---------------------------------------------------------------- lanes: the layout
def test_a_lane_is_one_height_across_every_container():
    lay = L.place(sp(LANES))
    cy = lambda i: round(lay.rect[i][1] + lay.rect[i][3] / 2, 4)        # noqa: E731
    assert cy("t1") == cy("t2") == cy("t3") == cy("io")          # the transmit path: one horizontal line through three containers
    assert cy("r1") == cy("r2") == cy("r3") == cy("ii")
    assert cy("t1") > cy("sy") > cy("r1")                        # lanes top to bottom
    xs = [lay.rect[i][0] for i in ("t1", "t2", "t3", "io")]
    assert xs == sorted(xs)


def test_a_slot_stacks_its_blocks_on_one_vertical_axis():
    lay = L.place(sp(LANES))
    cx = lambda i: round(lay.rect[i][0] + lay.rect[i][2] / 2, 4)        # noqa: E731
    assert cx("t2") == cx("sy") == cx("r2")                      # slot 1 of stage_a: transmit, synchroniser, receive


def test_a_block_is_as_wide_as_its_text():
    s = sp(LANES)
    lay = L.place(s)
    for blk in s.blocks:
        need = textw.text_w("\n".join([*blk.name.split("\n"), *([blk.note] if blk.note else [])]), 12)
        assert lay.rect[blk.id][2] >= need, blk.id


def test_containers_span_the_lanes_they_use_and_nest():
    s = sp(LANES)
    lay = L.place(s)

    def inside(o, i):
        return o[0] <= i[0] and o[1] <= i[1] and i[0] + i[2] <= o[0] + o[2] and i[1] + i[3] <= o[1] + o[3]
    assert inside(lay.rect["chip_top"], lay.rect["pipe_core"]) and inside(lay.rect["pipe_core"], lay.rect["stage_a"])
    assert inside(lay.rect["pipe_core"], lay.rect["cfg_a"]) and not inside(lay.rect["stage_a"], lay.rect["cfg_a"])
    assert lay.rect["stage_a"][1] == lay.rect["stage_b"][1] and lay.rect["stage_a"][3] == lay.rect["stage_b"][3]
    for sid, cid, lane, label in lay.strips:                     # a strip lies in its container, its blocks in the strip
        assert inside(lay.rect[cid], lay.rect[sid])
        for blk in s.blocks:
            if blk.parent == cid and blk.lane == lane:
                assert inside(lay.rect[sid], lay.rect[blk.id])
    assert {x[3] for x in lay.strips} == {"stage_a_tx", "stage_a_rx", "stage_b_tx", "stage_b_rx"}


def test_two_things_in_one_slot_must_use_different_lanes():
    d = yaml.safe_load(LANES)
    d["blocks"].append({"id": "clash", "name": "pulse_b", "role": "control", "parent": "pipe_core", "lane": "tx", "cell": [0, 1]})
    with pytest.raises(S.SpecError, match="shares column 1"):
        L.place(S.from_dict(d))


# ---------------------------------------------------------------- lanes / style: what is drawn
def test_lanes_build_audits_clean_and_carries_the_style():
    v = drawn(sp(LANES))
    assert errors(v) == []
    pg = v.doc.pages[0]
    t1, top = by_id(pg, "t1"), by_id(pg, "chip_top")
    assert t1.text == "xfer_a\nWIDE_EN=1" and t1.data["BkShowId"] == "0"            # no id line; the id is in Shape Data
    assert t1.style["FillForegnd"] == B._rgb("#f9cec3") and t1.data["BkFill"] == "#f9cec3" and t1.data["BkClass"] == "tx"
    assert t1.style["Rounding"] == "0.1575 in" and t1.style["LineWeight"] == "1.5 pt" and t1.style["Char.Size"] == "12 pt"
    assert top.style["FillForegnd"] == B._rgb("#f2f2f2") and by_id(pg, "stage_a").style["FillForegnd"] == B._rgb("#f9e5cf")
    strip = by_id(pg, "stage_a.tx")
    assert strip.data["BkKind"] == "lane" and strip.style["FillForegnd"] == B._rgb("#f39e87")
    legend = {s.data["BkId"] for s in pg.shapes.values() if s.data.get("BkKind") == "legend"}
    assert {"legend.class.tx", "legend.class.rx", "legend.class.cfg", "legend.class.sync"} <= legend
    assert not any(k.startswith("legend.datapath") or k.startswith("legend.frame") for k in legend)


def test_style_on_a_grid_page_audits_clean():
    v = drawn(sp(GRID))
    assert errors(v) == []
    pg = v.doc.pages[0]
    assert by_id(pg, "a").style["FillForegnd"] == B._rgb("#f9cec3") and by_id(pg, "b").style["FillForegnd"] == B._rgb(B.FILL["control"])
    assert by_id(pg, "core").data["BkFill"] == "#f9cec3" and by_id(pg, "a").text.split("\n")[0] == "a"       # show_id default


def test_a_fill_that_is_not_the_declared_one_is_reported():
    v = drawn(sp(GRID))
    by_id(v.doc.pages[0], "a").style["FillForegnd"] = B._rgb("#123456")
    assert any(r == "B011" and "its style colour #f9cec3" in m for r, m in errors(v))


# ---------------------------------------------------------------- stored routes
def _routes(s):
    ops = B.block_ops(s, link_pages=set()).ops
    return ops, {i: o for i, o in enumerate(ops) if o["kind"] == "route"}


def test_every_edge_gets_an_orthogonal_route_through_no_block():
    s = sp(LANES)
    ops, routes = _routes(s)
    assert len(routes) == len(s.edges)
    lay = L.place(s)
    rects = {b.id: lay.rect[b.id] for b in s.blocks}
    for o in routes.values():
        pts = [tuple(p) for p in o["points"]]
        assert all(a[0] == b[0] or a[1] == b[1] for a, b in zip(pts, pts[1:]))
        for bid, (x, y, w, h) in rects.items():
            assert not any(R._seg_hits(a, b, (x + 0.02, y + 0.02, w - 0.04, h - 0.04)) for a, b in zip(pts, pts[1:])), bid
    conns = [o for o in ops if o["kind"] == "connect"]
    assert all(o["cells"]["ConFixedCode"] == "2" and o["from_cp"] and o["to_cp"] for o in conns)
    assert all("Rounding" not in o["cells"] for o in conns)          # rounding is for boxes: an edge keeps square corners


def test_a_data_path_in_one_lane_row_is_one_straight_line():
    s = sp(LANES)
    ops, routes = _routes(s)
    conns = [o for o in ops if o["kind"] == "connect"]
    by_label = {(c["data"]["BkLabel"], i): r for i, (c, r) in enumerate(zip(conns, routes.values()))}
    for (label, _), r in by_label.items():
        if label in ("64", "data", "line"):
            assert len(r["points"]) == 2 and r["points"][0][1] == r["points"][1][1], label
    stop = [r for (label, _), r in by_label.items() if label == "stop_req"]
    assert all(len(r["points"]) == 2 and r["points"][0][0] == r["points"][1][0] for r in stop)       # receive -> synchroniser -> transmit: vertical


def test_a_route_ends_on_its_blocks_and_a_label_sits_off_every_edge():
    s = sp(LANES)
    ops, routes = _routes(s)
    lay = L.place(s)
    conns = [o for o in ops if o["kind"] == "connect"]
    segs = [(tuple(a), tuple(b)) for r in routes.values() for a, b in zip(r["points"], r["points"][1:])]
    for e, r in zip(s.edges, routes.values()):
        for bid, p in ((e.src, r["points"][0]), (e.dst, r["points"][-1])):
            x, y, w, h = lay.rect[bid]
            on_edge = (abs(p[0] - x) < 1e-6 or abs(p[0] - x - w) < 1e-6) and y <= p[1] <= y + h or \
                      (abs(p[1] - y) < 1e-6 or abs(p[1] - y - h) < 1e-6) and x <= p[0] <= x + w
            assert on_edge, (bid, p)
        cx, cy = r["label_at"]
        box = (cx - r["label_w"] / 2 + 0.05, cy - 0.05, r["label_w"] - 0.1, 0.1)
        assert not any(R._seg_hits(a, b, box) for a, b in segs), e.label
    assert len(conns) == len(routes)


def test_the_com_path_leaves_routing_to_visio():
    ops = B.block_ops(sp(LANES), link_pages=set(), routed=False).ops
    assert not any(o["kind"] in ("route", "cp_add") for o in ops)
    assert all("ConFixedCode" not in o["cells"] for o in ops if o["kind"] == "connect")


def test_router_goes_round_a_block_in_the_way():
    blocks = {"a": (1, 2, 1.5, 0.7), "mid": (3.2, 2, 1.5, 0.7), "z": (5.4, 2, 1.5, 0.7)}
    pts = R.route_all((8, 4), blocks, [(0, "a", "z", True)])[0]
    assert len(pts) > 2 and not any(R._seg_hits(p, q, (3.22, 2.02, 1.46, 0.66)) for p, q in zip(pts, pts[1:]))


# ---------------------------------------------------------------- the written file
def test_generated_file_stores_the_routes_and_passes_check(tmp_path):
    spec, doc = tmp_path / "lanes.yaml", tmp_path / "lanes.vsdx"
    spec.write_text(LANES)
    r = cli("block", "build", "--doc", str(doc), "--spec", str(spec), "--page", "1")
    assert r.returncode == 0, r.stdout[-800:] + r.stderr[-800:]
    assert "check: PASS" in r.stdout and "B005" not in r.stdout and "B014" not in r.stdout and "D011" not in r.stdout
    pg = read(str(doc)).pages[0]
    wires = [s for s in pg.shapes.values() if s.one_d and s.data.get("BkEdge")]
    _, routes = _routes(sp(LANES))
    want = sorted(tuple(tuple(round(v, 3) for v in p) for p in o["points"]) for o in routes.values())
    got = sorted(tuple(tuple(round(v, 3) for v in p) for p in s.verts) for s in wires)
    assert got == want                                             # the builder's route is the connector's stored geometry
    st = ST.extract(str(doc), pg)                                  # and `block style` reads the look back
    assert st["rounding"] == 0.1575 and st["line_color"] == "#000000" and st["line_weight"] == 1.5 and st["font_size"] == 12
    assert "#f9cec3" in {c["fill"] for c in st["classes"].values()} and st["container_fills"][0] == "#f2f2f2"
    r = cli("block", "style", "--doc", str(doc), "--page", "1")
    assert r.returncode == 0 and r.stdout.startswith("style:\n  rounding: 0.1575\n")


def test_an_unrouted_edge_label_is_not_judged(tmp_path):
    """A small page leaves routing to Visio: its connectors have no route, so their labels have no place to overlap at."""
    spec, doc = tmp_path / "small.yaml", tmp_path / "small.vsdx"
    spec.write_text(SMALL)
    r = cli("block", "build", "--doc", str(doc), "--spec", str(spec), "--page", "1")
    assert r.returncode == 0 and "check: PASS" in r.stdout and "D011" not in r.stdout, r.stdout[-600:]


# ---------------------------------------------------------------- validation, edit
@pytest.mark.parametrize("upd, msg", [
    ({"lanes": []}, "needs 'lanes'"),
    ({"routes": "auto"}, "routes must be"),
    ({"show_id": "no"}, "show_id must be"),
    ({"style": {"corner": 1}}, "unknown key 'corner'"),
    ({"style": {"rounding": -1}}, "style.rounding"),
    ({"style": {"line_color": "black"}}, "style.line_color"),
    ({"style": {"classes": {"tx": {}}}}, "needs fill"),
    ({"bands": [{"id": "PART_A", "name": "PART_A"}]}, "has no bands"),
])
def test_lanes_and_style_validation(upd, msg):
    d = yaml.safe_load(LANES)
    d.update(upd)
    with pytest.raises(S.SpecError, match=msg):
        S.validate(S.from_dict(d))


def test_block_keys_are_checked():
    d = yaml.safe_load(LANES)
    d["blocks"][1]["lane"] = "nowhere"
    with pytest.raises(S.SpecError, match="lane must be one of"):
        S.validate(S.from_dict(d))
    d = yaml.safe_load(LANES)
    d["blocks"][1]["class"] = "other"
    with pytest.raises(S.SpecError, match="not in style.classes"):
        S.validate(S.from_dict(d))
    with pytest.raises(S.SpecError, match="routes: fixed needs layout: lanes"):
        sp(GRID, routes="fixed")
    with pytest.raises(S.SpecError, match="'layout: lanes' is large only"):
        sp(SMALL, layout="lanes")
    with pytest.raises(S.SpecError, match="lane / rowspan need layout: lanes"):
        d = yaml.safe_load(GRID)
        d["blocks"][0]["lane"] = "tx"
        S.validate(S.from_dict(d))


def test_edit_commands_refuse_a_styled_page():
    v = drawn(sp(LANES))
    with pytest.raises(S.SpecError, match="layout: lanes"):
        E.Edit(v.doc.pages[0])


# ---------------------------------------------------------------- frameless group, one edge singled out, legend samples
def test_a_frameless_container_arranges_blocks_without_a_box():
    d = yaml.safe_load(LANES)
    d["containers"].append({"id": "row", "name": "row", "parent": "pipe_core", "cell": [0, 0], "frameless": True})
    d["blocks"] += [{"id": "s1", "name": "alarm_hub", "role": "control", "parent": "row", "lane": "svc", "cell": [0, 0]},
                    {"id": "s2", "name": "check_unit", "role": "control", "parent": "row", "lane": "svc", "cell": [0, 1]}]
    s = S.from_dict(d)
    S.validate(s)
    v = drawn(s)
    pg = v.doc.pages[0]
    assert errors(v) == []
    assert not any(x.data.get("BkId") == "row" for x in pg.shapes.values())
    a, b = by_id(pg, "s1"), by_id(pg, "s2")
    assert a.pin[1] == b.pin[1] and a.pin[0] < b.pin[0]


def test_one_edge_in_its_own_colour_and_weight():
    d = yaml.safe_load(LANES)
    d["edges"][0].update({"color": "#ee0000", "weight": 3})
    s = S.from_dict(d)
    S.validate(s)
    c = [o for o in B.block_ops(s, link_pages=set()).ops if o["kind"] == "connect"][0]
    assert c["line_color"] == "#ee0000" and c["line_weight_pt"] == 3
    d["edges"][0]["color"] = "red"
    with pytest.raises(S.SpecError, match="color must be"):
        S.validate(S.from_dict(d))


def test_a_legend_line_sample_is_one_line_not_a_flat_box():
    """A flat box's top and bottom edges lie on each other: a dashed sample read as a solid line."""
    ops = B.block_ops(sp(SMALL), link_pages=set()).ops
    samples = {i: o for i, o in enumerate(ops) if o["kind"] == "drop" and str(o["data"].get("BkId", "")).endswith(".sample")}
    assert samples
    geo = [o for o in ops if o["kind"] == "geometry"]
    assert len(geo) == len(samples)
    assert all(g["rows"] == [["M", "Width*0", "Height*0.5"], ["L", "Width*1", "Height*0.5"]] for g in geo)
