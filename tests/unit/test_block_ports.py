"""0.11.0: ports (a signal end without a box on the page), boundaries (a labelled line between two regions), line jumps for
stored routes, and the preview's line patterns. Every name here is made up."""
import hashlib
import json
import os
import pathlib
import subprocess
import sys
import zipfile
import xml.etree.ElementTree as ET

import pytest
import yaml

from visiowork import audit as audit_mod
from visiowork import preview as pv
from visiowork.block import build as B
from visiowork.block import extra as X
from visiowork.block import judge as J
from visiowork.block import layout as L
from visiowork.block import route as R
from visiowork.block import spec as S
from visiowork.lint import runner
from visiowork.sim import FakeVisio

import test_block_flow as TF
import test_block_lanes as TL
import test_block_router as TR

ROOT = pathlib.Path(__file__).resolve().parents[2]
V = "{http://schemas.microsoft.com/office/visio/2012/main}"

# a lanes page: in / out / inout ports on blocks and on a container edge (with and without `to`), a far control signal drawn as a
# port with its peer at each end (hold_req: alarm_hub -> check_unit), a clock-domain boundary through pipe_core
PORT_LANES = """
kind: large
title: chip_top
layout: lanes
show_id: false
show_control: true
lanes:
  - {id: ctl}
  - {id: main}
containers:
  - {id: core, name: pipe_core, cell: [0, 0]}
  - {id: link, name: link_core, cell: [0, 1]}
blocks:
  - {id: s0, name: xfer_a, role: datapath, parent: core, lane: main, cell: [0, 0]}
  - {id: s1, name: pulse_a, role: datapath, parent: core, lane: main, cell: [0, 1]}
  - {id: s2, name: check_unit, role: datapath, parent: core, lane: main, cell: [0, 2]}
  - {id: c0, name: regs_core, role: control, parent: core, lane: ctl, cell: [0, 1]}
  - {id: t0, name: pulse_b, role: datapath, parent: link, lane: main, cell: [0, 0]}
  - {id: t1, name: alarm_hub, role: safety, parent: link, lane: ctl, cell: [0, 0]}
edges:
  - {from: s0, to: s1, label: data, bus: true}
  - {from: s1, to: s2, label: data, bus: true}
  - {from: s2, to: t0, label: line, bus: true}
  - {from: c0, to: s1, label: cfg, kind: control}
  - {from: t0, to: t1, label: fault, kind: control}
ports:
  - {id: p_in, name: data_in, dir: in, at: core, to: s0, bus: true}
  - {id: p_clk, name: clk_a, dir: in, at: core, side: left, kind: control}
  - {id: p_cfg, name: "cfg_bus\\n[31:0]", dir: inout, at: c0, side: left}
  - {id: p_hold, name: hold_req, dir: in, at: s2, side: top, peer: from alarm_hub, kind: control}
  - {id: p_hold_o, name: hold_req, dir: out, at: t1, side: right, peer: to check_unit, kind: control}
  - {id: p_out, name: line_out, dir: out, at: t0, side: right, bus: true}
  - {id: p_irq, name: irq, dir: out, at: link, side: bottom, to: t0, kind: control}
boundaries:
  - {id: cdc, in: core, between: [s1, s2], left: "clk_a (400MHz)", right: clk_b}
"""

# the same on a flow page (the frame is the container), beside an outside box
PORT_FLOW = """
kind: small
title: pipe_core
show_id: false
blocks:
  - {id: b0, name: xfer_a, role: datapath}
  - {id: b1, name: pulse_a, role: datapath}
  - {id: b2, name: check_unit, role: datapath}
  - {id: b3, name: pulse_b, role: datapath}
  - {id: b4, name: regs_core, role: control}
  - {id: b5, name: alarm_hub, role: safety}
outside:
  - {id: sink, name: line_io, role: neighbour, side: downstream}
edges:
  - {from: b0, to: b1, label: data, bus: true}
  - {from: b1, to: b2, label: data, bus: true}
  - {from: b2, to: b3, label: data, bus: true}
  - {from: b3, to: sink, label: line, bus: true}
  - {from: b4, to: b1, label: cfg, kind: control}
  - {from: b1, to: b5, label: fault, kind: control}
  - {from: b3, to: b5, label: fault, kind: control}
ports:
  - {id: p_in, name: data_in, dir: in, at: frame, to: b0, bus: true}
  - {id: p_clk, name: clk_a, dir: in, at: frame, side: left, kind: control}
  - {id: p_bus, name: "cfg_bus\\n[31:0]", dir: inout, at: b4, side: left}
  - {id: p_stop, name: stop_req, dir: in, at: b3, side: top, peer: from alarm_hub, kind: control}
  - {id: p_stop_o, name: stop_req, dir: out, at: b5, side: right, peer: to pulse_b, kind: control}
  - {id: p_irq, name: irq, dir: out, at: frame, side: bottom, to: b5, kind: control}
  - {id: p_st, name: status, dir: out, at: frame, side: top}
boundaries:
  - {id: cdc, in: frame, between: [b1, b2], left: clk_a, right: "clk_b (100MHz)"}
"""

SPECS = {"lanes": PORT_LANES, "flow": PORT_FLOW}
ROUTERS = ["ports", "maze"]
CASES = [(n, r) for n in SPECS for r in ROUTERS]


def sp(text, **upd):
    d = yaml.safe_load(text)
    d.update(upd)
    s = S.from_dict(d)
    S.validate(s)
    return s


class Built:
    """One fixture drawn by one router: the spec, its layout, and what the ops say."""

    def __init__(self, name, router):
        self.s = sp(SPECS[name])
        self.lay = L.place(self.s)
        self.ops = B.block_ops(self.s, link_pages=set(), router=router).ops
        ref = {o["ref"]: o for o in self.ops}
        self.wires = {}                 # port id -> route points
        self.edges = []                 # (label, route points, label box)
        for o in self.ops:
            if o["kind"] != "route":
                continue
            c = ref[o["shape"]]
            pts = [tuple(p) for p in o["points"]]
            if c["data"].get("BkPort"):
                self.wires[c["data"]["BkPort"]] = pts
            else:
                at, w = o["label_at"], o["label_w"]
                self.edges.append((c["data"]["BkLabel"], pts, (at[0] - w / 2, at[1] - 0.07, w, 0.14)))
        self.drops = {o["data"]["BkId"]: o for o in self.ops if o["kind"] == "drop" and o.get("data", {}).get("BkId")}
        self.cps = {}                   # drop ref -> [cp_add]
        for o in self.ops:
            if o["kind"] == "cp_add":
                self.cps.setdefault(o["shape"], []).append(o)

    def rect(self, bid):
        return self.lay.rect[bid]

    def boxes(self):
        return {x.id: self.lay.rect[x.id] for x in list(self.s.blocks) + list(self.s.outside)}

    def cp_xy(self, bid):
        """Page points of the connection points added to the shape of `bid`."""
        d = self.drops[bid]
        x, y, w, h = d["x"] - d["w"] / 2, d["y"] - d["h"] / 2, d["w"], d["h"]
        return [(round(x + c["fx"] * w, 4), round(y + c["fy"] * h, 4)) for c in self.cps.get(d["ref"], [])]


_BUILT: dict = {}


def built(name, router) -> Built:
    if (name, router) not in _BUILT:
        _BUILT[(name, router)] = Built(name, router)
    return _BUILT[(name, router)]


def over(a, b, tol=1e-6) -> bool:
    return a[0] < b[0] + b[2] - tol and b[0] < a[0] + a[2] - tol and a[1] < b[1] + b[3] - tol and b[1] < a[1] + a[3] - tol


def hits(pts, r) -> bool:
    return any(R._seg_hits(a, b, r) for a, b in zip(pts, pts[1:]))


def cli(*args):
    return subprocess.run([sys.executable, "-m", "visiowork", *args], capture_output=True, text=True, env={**os.environ, "PYTHONPATH": str(ROOT)})


# ---------------------------------------------------------------- A. ports: the spec
def test_port_spec_is_read_and_checked():
    s = sp(PORT_LANES)
    assert [p.id for p in s.ports][:2] == ["p_in", "p_clk"] and s.ports[0].to == "s0" and s.ports[2].name == "cfg_bus\n[31:0]"
    assert S.port_side(s.ports[0]) == "left" and S.port_side(s.ports[5]) == "right"        # in: left, out: right by default
    d = yaml.safe_load(PORT_LANES)
    for upd, msg in (({"dir": "sideways"}, "dir must be in"), ({"side": "front"}, "side must be"), ({"at": "nowhere"}, "is not a block"),
                     ({"kind": "clock"}, "kind must be"), ({"name": "a\nb\nc\nd"}, "1..3 lines"), ({"peer": "x" * 30}, "peer is one line")):
        dd = json.loads(json.dumps(d))
        dd["ports"][2].update(upd)
        with pytest.raises(S.SpecError, match=msg):
            S.validate(S.from_dict(dd))
    dd = json.loads(json.dumps(d))
    dd["ports"][2]["to"] = "s1"                                     # `to` belongs to a container port
    with pytest.raises(S.SpecError, match="needs `at` a container"):
        S.validate(S.from_dict(dd))
    dd = json.loads(json.dumps(d))
    dd["ports"][0]["to"] = "t0"                                     # t0 is not inside core
    with pytest.raises(S.SpecError, match="not a block inside"):
        S.validate(S.from_dict(dd))
    dd = json.loads(json.dumps(d))
    dd["ports"].append({"id": "s0", "dir": "in", "at": "s1"})       # ids are unique over blocks, containers, ports, boundaries
    with pytest.raises(S.SpecError, match="duplicate id"):
        S.validate(S.from_dict(dd))


def test_no_free_edge_to_a_port():
    d = yaml.safe_load(PORT_LANES)
    d["edges"].append({"from": "p_clk", "to": "s0", "label": "clk"})
    with pytest.raises(S.SpecError, match="is a port: a port is wired by its own"):
        S.validate(S.from_dict(d))


def test_ports_and_boundaries_need_flow_or_lanes():
    d = yaml.safe_load(TL.GRID)
    d["ports"] = [{"id": "p", "dir": "in", "at": "a"}]
    with pytest.raises(S.SpecError, match="need layout: flow"):
        S.validate(S.from_dict(d))


# ---------------------------------------------------------------- A. ports: what is drawn
@pytest.mark.parametrize("name,router", CASES)
def test_a_port_is_the_stencil_master_turned_to_its_side(name, router):
    bt = built(name, router)
    for p in bt.s.ports:
        d, g = bt.drops[p.id], bt.lay.ports[p.id]
        assert d["master"].endswith("!" + {"in": "PortIn", "out": "PortOut", "inout": "PortInOut"}[p.dir])
        assert d["data"]["BkKind"] == "port" and d["data"]["BkDir"] == p.dir and d["data"]["BkPeer"] == p.peer and d["data"]["BkAt"] == p.at
        assert (d["w"], d["h"]) == ((X.SYM_L, X.SYM_H) if g.side in "WE" else (X.SYM_H, X.SYM_L))
        toward = {"W": (1, 0), "E": (-1, 0), "N": (0, -1), "S": (0, 1)}[g.side]                 # from the symbol to `at`
        assert g.point == (toward if p.dir != "out" else (-toward[0], -toward[1])), p.id        # in points at the box, out away from it
        geo = next(o for o in bt.ops if o["kind"] == "geometry" and o["shape"] == d["ref"])
        tip = [r for r in geo["rows"] if (r[1], r[2]) in (("Width*1", "Height*0.5"), ("Width*0", "Height*0.5"), ("Width*0.5", "Height*1"), ("Width*0.5", "Height*0"))]
        want = {(1, 0): ("Width*1", "Height*0.5"), (-1, 0): ("Width*0", "Height*0.5"), (0, 1): ("Width*0.5", "Height*1"), (0, -1): ("Width*0.5", "Height*0")}[g.point]
        assert [r[1:] for r in tip if tuple(r[1:]) == want], (p.id, geo["rows"])                # the arrow's tip is on that side of its box
        texts = [o for o in bt.ops if o["kind"] == "set_text" and o["shape"] in (bt.drops[p.id + ".name"]["ref"],)]
        assert texts[0]["text"] == p.name
        if p.peer:                                                                              # the peer: a second, smaller line
            pe, na = bt.drops[p.id + ".peer"], bt.drops[p.id + ".name"]
            assert float(pe["cells"]["Char.Size"].split()[0]) < float(na["cells"]["Char.Size"].split()[0])
            assert pe["y"] < na["y"]


@pytest.mark.parametrize("name,router", CASES)
def test_every_port_symbol_is_outside_every_block_and_outside_its_container(name, router):
    bt = built(name, router)
    holders = {c.id for c in bt.s.containers} | ({bt.s.frame["id"]} if bt.s.frame else set())
    for p in bt.s.ports:
        g = bt.lay.ports[p.id]
        for bid, r in bt.boxes().items():
            for part in (g.sym, g.name, g.peer):
                assert part is None or not over(part, r), (p.id, bid)
        if p.at in holders:
            for part in (g.sym, g.name, g.peer):
                assert part is None or not over(part, bt.rect(p.at)), p.id
        assert all(v >= 0 for v in g.solid[:2]) and g.solid[0] + g.solid[2] <= bt.lay.page[0] and g.solid[1] + g.solid[3] <= bt.lay.page[1]


@pytest.mark.parametrize("name,router", CASES)
def test_the_stub_ends_on_a_connection_point_of_its_at(name, router):
    bt = built(name, router)
    for p in bt.s.ports:
        g, pts = bt.lay.ports[p.id], bt.wires[p.id]
        assert all((a[0] == b[0]) != (a[1] == b[1]) for a, b in zip(pts, pts[1:])), p.id         # orthogonal
        sym_end, far_end = (pts[-1], pts[0]) if p.dir == "out" else (pts[0], pts[-1])
        assert sym_end == g.start and sym_end in bt.cp_xy(p.id)                                   # on the symbol's own point `s`
        assert g.tip in bt.cp_xy(p.at), p.id                                                      # a connection point of `at`, on its edge
        x, y, w, h = bt.rect(p.at)
        assert (g.tip[0] in (x, x + w) and y <= g.tip[1] <= y + h) or (g.tip[1] in (y, y + h) and x <= g.tip[0] <= x + w)
        stub = abs(g.tip[0] - g.start[0]) + abs(g.tip[1] - g.start[1])
        assert 0.4 <= stub <= 0.6 + 1e-9, (p.id, stub)
        if p.to is None:
            assert far_end == g.tip and len(pts) == 2
        else:                                                                                     # the wire goes on to the block
            assert far_end in bt.cp_xy(p.to), p.id
            TR.side_of(bt.rect(p.to), far_end)
            assert any(R._seg_hits(a, b, (g.tip[0] - 0.01, g.tip[1] - 0.01, 0.02, 0.02)) for a, b in zip(pts, pts[1:])), p.id   # through the edge point


@pytest.mark.parametrize("name,router", CASES)
def test_a_to_port_stands_level_with_its_block(name, router):
    bt = built(name, router)
    for p in bt.s.ports:
        if p.to is None:
            continue
        g = bt.lay.ports[p.id]
        x, y, w, h = bt.rect(p.to)
        if g.side in "WE":
            assert y <= g.tip[1] <= y + h, p.id
        else:
            assert x <= g.tip[0] <= x + w, p.id
    if name == "lanes" and router == "ports":
        assert len(built(name, router).wires["p_in"]) == 2                    # level with its block: one straight piece


@pytest.mark.parametrize("name,router", CASES)
def test_a_port_text_overlaps_nothing(name, router):
    bt = built(name, router)
    texts = [(p.id, r) for p in bt.s.ports for r in (bt.lay.ports[p.id].name, bt.lay.ports[p.id].peer) if r]
    page_texts = B.text_rects(bt.s, bt.lay.rect, bt.lay.strips) + [r for x in bt.s.boundaries for _, r, _ in X.boundary_texts(x, bt.rect(x.id)[0], bt.lay.bounds[x.id])]
    for i, (pid, r) in enumerate(texts):
        for qid, q in texts[i + 1:]:
            assert not over(r, q), (pid, qid)
        for p in bt.s.ports:
            assert not over(r, bt.lay.ports[p.id].sym), (pid, p.id)
        for t in page_texts:
            assert not over(r, t), (pid, t)
        for label, pts, box in bt.edges:
            assert not over(r, box), (pid, label)
            assert not hits(pts, r), (pid, label)
        for qid, pts in bt.wires.items():
            assert not hits(pts, r), (pid, qid)
        assert not over(r, bt.lay.legend_rect)


@pytest.mark.parametrize("name,router", CASES)
def test_no_route_or_label_crosses_a_port_symbol(name, router):
    bt = built(name, router)
    for p in bt.s.ports:
        sym = bt.lay.ports[p.id].sym
        for label, pts, box in bt.edges:
            assert not hits(pts, sym), (p.id, label)
            assert not over(box, sym), (p.id, label)
        for qid, pts in bt.wires.items():
            if qid != p.id:
                assert not hits(pts, sym), (p.id, qid)
        for bid, r in bt.boxes().items():                                      # and a port's wire enters no block
            assert not hits(bt.wires[p.id], (r[0] + 0.02, r[1] + 0.02, r[2] - 0.04, r[3] - 0.04)), (p.id, bid)


def test_several_ports_of_one_side_are_spread_in_declaration_order():
    d = yaml.safe_load(PORT_LANES)
    d["ports"] = [{"id": f"q{i}", "name": f"sig_{i}", "dir": "in", "at": "s0", "side": "left"} for i in range(3)] \
        + [{"id": f"u{i}", "name": f"up_{i}", "dir": "in", "at": "s1", "side": "top", "kind": "control"} for i in range(3)]
    s = S.from_dict(d)
    S.validate(s)
    lay = L.place(s)
    ys = [lay.ports[f"q{i}"].tip[1] for i in range(3)]
    assert ys == sorted(ys, reverse=True) and all(a - b >= X.SYM_H + 0.1 - 1e-9 for a, b in zip(ys, ys[1:]))      # top to bottom
    x, y, w, h = lay.rect["s0"]
    assert all(y + 0.1 - 1e-9 <= v <= y + h - 0.1 + 1e-9 for v in ys)
    xs = [lay.ports[f"u{i}"].tip[0] for i in range(3)]
    assert xs == sorted(xs) and all(b - a >= X.SYM_H + 0.1 - 1e-9 for a, b in zip(xs, xs[1:]))                    # left to right
    texts = [lay.ports[f"u{i}"].name for i in range(3)]
    assert not any(over(a, b) for i, a in enumerate(texts) for b in texts[i + 1:])
    v = FakeVisio()
    v.apply(B.block_ops(s, link_pages=set()), 1)
    assert errors(v) == []


@pytest.mark.parametrize("name,router", CASES)
def test_a_wire_end_keeps_off_a_port_of_its_side(name, router):
    """Ports take part in the port assignment: an edge end on a side that carries a port keeps the symbol's height + 0.1 in ... half
    of it on either side of the stub."""
    bt = built(name, router)
    boxes = bt.boxes()
    for p in bt.s.ports:
        if p.at not in boxes:
            continue
        g = bt.lay.ports[p.id]
        for label, pts, _ in bt.edges:
            for q in (pts[0], pts[-1]):
                if g.side in "WE" and q[0] == g.tip[0]:
                    assert abs(q[1] - g.tip[1]) >= X.SYM_H / 2 + 0.1 - 1e-9, (p.id, label)
                if g.side in "NS" and q[1] == g.tip[1]:
                    assert abs(q[0] - g.tip[0]) >= X.SYM_H / 2 + 0.1 - 1e-9, (p.id, label)


def errors(v):
    rep = runner.run(v.doc, audit_mod.default_rules("block"), runner.LintCtx(kind="block", page_names={p.name for p in v.doc.pages}))
    return [(x.rule, x.message) for x in rep.violations if x.severity in ("error", "warn")]


@pytest.mark.parametrize("name,router", CASES)
def test_the_page_audits_clean_and_carries_the_new_kinds(name, router):
    s = sp(SPECS[name])
    v = FakeVisio()
    v.apply(B.block_ops(s, link_pages=set(), router=router), 1)
    assert errors(v) == []
    pg = v.doc.pages[0]
    kinds = {x.data.get("BkKind") for x in pg.shapes.values()}
    assert {"port", "boundary"} <= kinds
    stubs = [x for x in pg.shapes.values() if x.one_d and x.data.get("BkPort")]
    assert len(stubs) == len(s.ports) and all(x.data["BkEdge"] == "1" and not x.text for x in stubs)
    ctl = next(x for x in stubs if x.data["BkPort"] == "p_clk")
    sym = TL.by_id(pg, "p_clk")
    assert "control" in ctl.layers and "control" in sym.layers                # a control port lives on the control layer, symbol and wire


def test_a_duplicate_port_id_and_a_port_on_a_block_are_reported():
    s = sp(PORT_LANES)
    v = FakeVisio()
    v.apply(B.block_ops(s, link_pages=set()), 1)
    pg = v.doc.pages[0]
    TL.by_id(pg, "p_out").data["BkId"] = "p_in"
    assert any(r == "B007" for r, _ in errors(v))
    TL.by_id(pg, "p_in").data["BkId"] = "p_out"
    sym, blk = TL.by_id(pg, "p_clk"), TL.by_id(pg, "s1")
    sym.pin = blk.pin
    got = errors(v)
    assert any(r == "B016" and "port 'p_clk'" in m and "overlaps" in m for r, m in got), got


@pytest.mark.parametrize("name,router", CASES)
def test_the_written_file_passes_check_with_no_warning(tmp_path, name, router):
    spec, doc = tmp_path / "d.yaml", tmp_path / "d.vsdx"
    spec.write_text(SPECS[name])
    r = cli("block", "build", "--doc", str(doc), "--spec", str(spec), "--page", "1", "--router", router)
    assert r.returncode == 0, r.stdout[-800:] + r.stderr[-800:]
    assert "check: PASS" in r.stdout and f"router: {router}" in r.stdout and "warnings: 0" in r.stdout
    out = cli("check", "--doc", str(doc)).stdout
    assert "check: PASS" in out and "warnings: 0" in out and "infos: 0" in out
    a = cli("audit", "--doc", str(doc), "--kind", "block")
    assert "severity: error" not in a.stdout and "unknown BkKind" not in a.stdout, a.stdout[-600:]


# ---------------------------------------------------------------- B. boundaries
@pytest.mark.parametrize("name,router", CASES)
def test_the_boundary_line_sits_in_the_gap_with_its_names_on_their_own_sides(name, router):
    bt = built(name, router)
    x = bt.s.boundaries[0]
    lx, y, w, h = bt.rect(x.id)
    a, b = (bt.rect(i) for i in x.between)
    left, right = (a, b) if a[0] < b[0] else (b, a)
    assert w == 0.0 and left[0] + left[2] < lx < right[0]
    assert abs((lx - left[0] - left[2]) - (right[0] - lx)) <= 0.05 + 1e-9                        # the middle of the gap
    host = bt.rect(x.host)
    assert host[1] <= y and y + h <= host[1] + host[3] and h > 1.0
    d = bt.drops[x.id]
    assert d["data"]["BkKind"] == "boundary" and d["cells"]["LinePattern"] == "2" and d["cells"]["LineWeight"] == f"{B.THIN_PT} pt"
    assert d["cells"]["LineColor"] == B._rgb(B.OUTLINE)
    geo = next(o for o in bt.ops if o["kind"] == "geometry" and o["shape"] == d["ref"])
    assert geo["rows"] == [["M", "Width*0.5", "Height*0"], ["L", "Width*0.5", "Height*1"]]       # one vertical line
    texts = X.boundary_texts(x, lx, bt.lay.bounds[x.id])
    assert len(texts) == 2 * len(bt.lay.bounds[x.id])
    for side, r, txt in texts:
        assert txt == (x.left if side == "left" else x.right)
        assert (r[0] + r[2] < lx) if side == "left" else (r[0] > lx)
        assert left[0] + left[2] <= r[0] and r[0] + r[2] <= right[0]                             # inside the gap the layout widened
        for bid, q in bt.boxes().items():
            assert not over(r, q), (side, bid)
    mine = {d["ref"] for k, d in bt.drops.items() if k.startswith(x.id + ".")}
    drawn = sorted(o["text"] for o in bt.ops if o["kind"] == "set_text" and o["shape"] in mine)
    assert drawn == sorted([x.left, x.right] * len(bt.lay.bounds[x.id]))


def test_a_boundary_over_several_lanes_shows_both_names_in_each():
    bt = built("lanes", "ports")
    assert len(bt.lay.bounds["cdc"]) == 2                                                        # ctl and main: both lanes of pipe_core
    one = L.place(sp(PORT_LANES, boundaries=[{"id": "cdc", "in": "core", "after": 1, "lanes": ["main"], "left": "clk_a", "right": "clk_b"}]))
    assert len(one.bounds["cdc"]) == 1 and one.rect["cdc"][3] < bt.rect("cdc")[3]                # `after: 1` = the same gap; one lane only


@pytest.mark.parametrize("name,router", CASES)
def test_no_block_or_label_touches_the_line_and_no_route_runs_along_it(name, router):
    bt = built(name, router)
    x = bt.s.boundaries[0]
    lx, y, _, h = bt.rect(x.id)
    strip = (lx - 0.05, y, 0.1, h)
    for bid, r in bt.boxes().items():
        assert not over(strip, r), bid
    for p in bt.s.ports:
        assert not over(strip, bt.lay.ports[p.id].solid), p.id
    crossed = 0
    for label, pts, box in bt.edges + [("port " + k, v, (0, 0, 0, 0)) for k, v in bt.wires.items()]:
        assert not over(strip, box), label
        for a, b in zip(pts, pts[1:]):
            if a[0] == b[0]:                                                                     # a vertical piece near the line
                assert abs(a[0] - lx) >= 0.1 - 1e-9 or max(a[1], b[1]) <= y or min(a[1], b[1]) >= y + h, label
            elif min(a[0], b[0]) < lx < max(a[0], b[0]) and y < a[1] < y + h:
                crossed += 1
    assert crossed >= 1                                                                          # the data path does cross it: that is the crossing


def test_the_router_goes_round_a_boundary_rather_than_along_it():
    blocks = {"a": (1.0, 4.0, 1.0, 0.6), "z": (1.0, 1.0, 1.0, 0.6)}
    free = R.route_all((6.0, 6.0), blocks, [(0, "a", "z", True)])[0]
    assert len(free) == 2 and free[0][0] == free[1][0]                                           # one straight drop ...
    wall = (free[0][0], 0.5, 5.5)
    pts = R.route_all((6.0, 6.0), blocks, [(0, "a", "z", True)], walls=[wall])
    assert 0 not in pts or all(a[0] != b[0] or abs(a[0] - wall[0]) >= 0.1 for a, b in zip(pts[0], pts[0][1:]))   # ... never on the line


def test_a_block_across_a_boundary_is_a_lint_error():
    s = sp(PORT_LANES)
    v = FakeVisio()
    v.apply(B.block_ops(s, link_pages=set()), 1)
    assert errors(v) == []
    pg = v.doc.pages[0]
    line, blk = TL.by_id(pg, "cdc"), TL.by_id(pg, "s1")
    blk.pin = (line.pin[0], blk.pin[1])                                                          # the block is moved onto the line
    got = errors(v)
    assert any(r == "B016" and "lies across boundary 'cdc'" in m for r, m in got), got
    v = FakeVisio()
    v.apply(B.block_ops(s, link_pages=set()), 1)
    pg = v.doc.pages[0]
    line = TL.by_id(pg, "cdc")
    wire = next(x for x in pg.shapes.values() if x.one_d and x.data.get("BkLabel") == "cfg")
    wire.verts = [(line.pin[0], line.pin[1] - 0.5), (line.pin[0], line.pin[1] + 0.5)]
    assert any(r == "B016" and "runs along boundary" in m for r, m in errors(v))


def test_boundary_spec_is_checked():
    d = yaml.safe_load(PORT_LANES)
    for upd, msg in (({"in": "s0"}, "is not a container"), ({"after": 0}, "one of them"), ({"left": ""}, "needs `left` and `right`"),
                     ({"between": ["s1", "t0"]}, "not a block inside"), ({"lanes": ["nope"]}, "unknown lane")):
        dd = json.loads(json.dumps(d))
        dd["boundaries"][0].update(upd)
        with pytest.raises(S.SpecError, match=msg):
            S.validate(S.from_dict(dd))
    dd = json.loads(json.dumps(d))
    dd["boundaries"][0]["between"] = ["s0", "s2"]                                                # not neighbours: there is a column between
    with pytest.raises(S.SpecError, match="not in neighbouring slots"):
        L.place(S.from_dict(dd))
    f = yaml.safe_load(PORT_FLOW)
    f["boundaries"][0]["between"] = ["b0", "b2"]
    with pytest.raises(S.SpecError, match="not in neighbouring columns"):
        L.place(S.from_dict(f))


# ---------------------------------------------------------------- C. line jumps
def page_xml(doc):
    with zipfile.ZipFile(doc) as z:
        return ET.fromstring(z.read("visio/pages/pages.xml")), ET.fromstring(z.read("visio/pages/page1.xml"))


def cells(el) -> dict:
    return {c.get("N"): c.get("V") for c in el.findall(V + "Cell")}


@pytest.mark.parametrize("mode,page_code,style,con_code", [("", "1", "1", "0"), ("arc", "1", "1", "0"), ("gap", "1", "2", "0"), ("none", "0", None, "1")])
def test_line_jump_cells_on_the_page_and_on_every_routed_connector(tmp_path, mode, page_code, style, con_code):
    """Microsoft's ShapeSheet reference: page LineJumpCode 1 = horizontal lines jump (0 none), LineJumpStyle 1 arc / 2 gap;
    connector ConLineJumpCode 0 = as the page specifies (1 never), ConLineJumpStyle 1 arc / 2 gap."""
    d = yaml.safe_load(TR.LONG)
    if mode:
        d["jumps"] = mode
    spec, doc = tmp_path / "d.yaml", tmp_path / "d.vsdx"
    spec.write_text(yaml.safe_dump(d))
    r = cli("block", "build", "--doc", str(doc), "--spec", str(spec), "--page", "1")
    assert r.returncode == 0 and "check: PASS" in r.stdout, r.stdout[-600:]
    pages, page = page_xml(doc)
    sheet = cells(pages.find(V + "Page").find(V + "PageSheet"))
    assert sheet["LineJumpCode"] == page_code
    if style:
        assert sheet["LineJumpStyle"] == style and sheet["PageLineJumpDirX"] == "0" and sheet["PageLineJumpDirY"] == "0"
        assert 0 < float(sheet["LineJumpFactorX"]) <= 1 and 0 < float(sheet["LineJumpFactorY"]) <= 1
    wires = [s for s in page.iter(V + "Shape") if "ConFixedCode" in cells(s)]
    assert len(wires) == len(d["edges"])
    for s in wires:
        c = cells(s)
        assert c["ConFixedCode"] == "2" and c["ConLineJumpCode"] == con_code
        if style:
            assert c["ConLineJumpStyle"] == style and c["ConLineJumpDirX"] == "0" and c["ConLineJumpDirY"] == "0"
        geo = [x for x in s.findall(V + "Section") if x.get("N") == "Geometry" and x.get("Del") != "1"]
        rows = [r.get("T") for x in geo for r in x.findall(V + "Row") if r.get("Del") != "1"]
        assert rows and set(rows) <= {"MoveTo", "LineTo"}                       # no arc is baked into the route: Visio draws its own jumps


def test_jumps_key_is_checked_and_only_stored_routes_get_the_cells():
    with pytest.raises(S.SpecError, match="jumps must be arc"):
        sp(TR.LONG, jumps="loop")
    with pytest.raises(S.SpecError, match="jumps needs routes: fixed"):
        sp(TL.GRID, jumps="arc")
    with pytest.raises(S.SpecError, match="jumps needs routes: fixed"):
        sp(TR.LONG, routes="visio", jumps="arc")
    for ops in (B.block_ops(sp(TL.GRID), link_pages=set()).ops, B.block_ops(sp(TR.LONG), link_pages=set(), routed=False).ops):
        assert "set_page_cells" not in [o["kind"] for o in ops] and "LineJump" not in json.dumps(ops)      # Visio routes: its setting stays
    ops = B.block_ops(sp(TR.LONG), link_pages=set(), scope="one").ops
    assert "set_page_cells" not in [o["kind"] for o in ops] and "ConLineJumpCode" in json.dumps(ops)       # a shared page keeps its sheet
    ops = B.block_ops(sp(PORT_LANES), link_pages=set()).ops
    stubs = [o for o in ops if o["kind"] == "connect" and o["data"].get("BkPort")]
    assert stubs and all(o["cells"]["ConFixedCode"] == "2" and o["cells"]["ConLineJumpCode"] == "0" for o in stubs)


# ---------------------------------------------------------------- D. the preview draws the stored line pattern
def test_preview_draws_a_dashed_edge_dashed(tmp_path):
    spec, doc = tmp_path / "d.yaml", tmp_path / "d.vsdx"
    spec.write_text(PORT_LANES)
    assert cli("block", "build", "--doc", str(doc), "--spec", str(spec), "--page", "1").returncode == 0
    sc = pv.scene(str(doc), 1)
    wires = [p for p in sc.items if p.get("tag") == "wire"]
    s = sp(PORT_LANES)
    assert len(wires) == len(s.edges) + len(s.ports)
    dashed = [p for p in wires if p.get("dash")]
    want = sum(1 for e in s.edges if e.flow == "control") + sum(1 for p in s.ports if p.flow == "control")
    assert len(dashed) == want and all(p["pattern"] == 2 for p in dashed)       # control: stored pattern 2
    assert all(p["pattern"] == 1 for p in wires if not p.get("dash"))
    assert "stroke-dasharray" in sc.to_svg()
    line = [p for p in sc.items if p.get("tag") == "boundary"]
    assert len(line) == 1 and line[0]["dash"] and len(line[0]["pts"]) == 2 and line[0]["pts"][0][0] == line[0]["pts"][1][0]
    syms = [p for p in sc.items if p.get("tag") == "blockport"]
    assert len(syms) == len(s.ports) and all(p["closed"] for p in syms)
    lay = L.place(s)
    for p in syms:                                                              # each symbol where the layout put it, in its own box
        g = lay.ports[p["label"]]
        xs, ys = [q[0] for q in p["pts"]], [q[1] for q in p["pts"]]
        assert min(xs) == pytest.approx(g.sym[0], abs=1e-3) and max(xs) == pytest.approx(g.sym[0] + g.sym[2], abs=1e-3)
        assert min(ys) == pytest.approx(g.sym[1], abs=1e-3) and max(ys) == pytest.approx(g.sym[1] + g.sym[3], abs=1e-3)
    sample = [p for p in sc.items if p.get("tag") == "sample"]
    assert any(p["dash"] for p in sample) and any(not p["dash"] for p in sample)      # the legend's line samples, too


def test_a_style_that_draws_control_solid_previews_solid(tmp_path):
    spec, doc = tmp_path / "d.yaml", tmp_path / "d.vsdx"
    spec.write_text(TL.LANES)                                                   # control_pattern: 1
    assert cli("block", "build", "--doc", str(doc), "--spec", str(spec), "--page", "1").returncode == 0
    assert not [p for p in pv.scene(str(doc), 1).items if p.get("tag") == "wire" and p.get("dash")]


def test_render_copy_hides_a_geometry_section_an_instance_deletes():
    from visiowork import render as RD
    xml = (f'<PageContents xmlns="{V[1:-1]}"><Shapes><Shape ID="1" Master="2"><Text>x</Text>'
           '<Section N="Geometry" IX="0"><Row T="MoveTo" IX="1"/></Section><Section N="Geometry" IX="1" Del="1"/></Shape></Shapes></PageContents>').encode()
    root = ET.fromstring(RD.normalise_page(xml))
    sec = [s for s in root.iter(V + "Section") if s.get("IX") == "1"][0]
    assert sec.get("Del") is None and cells(sec) == {"NoShow": "1"}


# ---------------------------------------------------------------- old specs build as before
JUMP = ("ConLineJumpCode", "ConLineJumpStyle", "ConLineJumpDirX", "ConLineJumpDirY")


def norm(ops) -> str:
    """The ops without the line-jump additions of 0.11.0, refs renumbered over what is left."""
    kept = [o for o in ops if o["kind"] != "set_page_cells"]
    ref = {o["ref"]: f"r{n + 1}" for n, o in enumerate(kept)}
    out = []
    for o in kept:
        o = json.loads(json.dumps(o))
        for k, v in o.items():
            if isinstance(v, str) and v in ref:
                o[k] = ref[v]
        if "cells" in o:
            for k in JUMP:
                o["cells"].pop(k, None)
        out.append(o)
    return json.dumps(out, sort_keys=True)


OLD = {"flow": TF.FLOW, "lanes": TL.LANES, "long": TR.LONG, "big": TR.big(), "grid": TL.GRID, "small": TL.SMALL}
GOLDEN = json.loads((ROOT / "tests" / "fixtures" / "block_ops_0_10" / "hashes.json").read_text())


@pytest.mark.parametrize("key", sorted(GOLDEN))
def test_a_spec_without_the_new_keys_builds_as_0_10_did(key):
    """hashes.json: the ops 0.10.0 wrote for the existing fixtures (count, sha256 of `norm`). 0.11.0 adds the line-jump cells to
    stored routes and nothing else: the same shapes, places, routes, labels and connection points, op for op.
    One entry is NOT 0.10.0's (owner's ruling, 2026-12-20): long/maze. In 0.10.0 that page had the label "bypass_data" under the
    wire of edge "hold_req"; the crossing edge now gives way (its route runs 0.4 in higher, y 3.55 -> 3.95, its label with it).
    Everything else of that page is as 0.10.0 wrote it; `test_long_maze_differs_from_0_10_in_one_edge_only` pins that."""
    name, router = key.split("/")
    ops = B.block_ops(sp(OLD[name]), link_pages=set(), router="" if router == "visio" else router).ops
    count, sha = GOLDEN[key]
    kept = [o for o in ops if o["kind"] != "set_page_cells"]
    assert len(kept) == count and hashlib.sha256(norm(ops).encode()).hexdigest() == sha
    assert len(ops) - len(kept) == (1 if name not in ("grid", "small") else 0)
    plain = B.block_ops(sp(OLD[name], **({"jumps": "none"} if name not in ("grid", "small") else {})), link_pages=set(),
                        router="" if router == "visio" else router).ops
    assert hashlib.sha256(norm(plain).encode()).hexdigest() == sha


# ---------------------------------------------------------------- tight places
@pytest.mark.parametrize("router", ROUTERS)
def test_a_to_port_behind_a_block_still_gets_an_orthogonal_wire_through_its_edge_point(router):
    """The block that uses the signal is not the one next to the edge: the wire turns right behind the edge (0.3 in of room) and
    goes round the block in the way."""
    d = yaml.safe_load(TL.LANES)
    d["ports"] = [{"id": "px", "name": "sig_x", "dir": "out", "at": "stage_a", "side": "right", "peer": "to pulse_b", "to": "t1"}]
    s = S.from_dict(d)
    S.validate(s)
    ops = B.block_ops(s, link_pages=set(), router=router)
    lay = L.place(s)
    g = lay.ports["px"]
    pts = [tuple(p) for p in [o for o in ops.ops if o["kind"] == "route"][-1]["points"]]
    assert pts[-1] == g.start and g.tip in pts or any(R._seg_hits(a, b, (g.tip[0] - 0.01, g.tip[1] - 0.01, 0.02, 0.02)) for a, b in zip(pts, pts[1:]))
    assert all((a[0] == b[0]) != (a[1] == b[1]) for a, b in zip(pts, pts[1:]))
    x, y, w, h = lay.rect["t2"]
    assert not hits(pts, (x + 0.02, y + 0.02, w - 0.04, h - 0.04))
    v = FakeVisio()
    v.apply(ops, 1)
    assert errors(v) == []


@pytest.mark.parametrize("side", ["left", "right", "top", "bottom"])
@pytest.mark.parametrize("dir_", ["in", "out", "inout"])
def test_every_side_and_direction_builds_clean_on_both_layouts(side, dir_):
    for text, at_block, holder, to in ((TL.LANES, "t2", "stage_a", "t1"), (TF.FLOW, "HWP_2", "frame", "HWP_4")):
        for at, tgt in ((at_block, None), (holder, None), (holder, to)):
            d = yaml.safe_load(text)
            d["ports"] = [{"id": "px", "name": "sig_x", "dir": dir_, "at": at, "side": side, "kind": "control", **({"to": tgt} if tgt else {})}]
            s = S.from_dict(d)
            S.validate(s)
            ops = B.block_ops(s, link_pages=set())
            assert sum(1 for o in ops.ops if o["kind"] == "route") == len(s.edges) + 1, (at, tgt)
            v = FakeVisio()
            v.apply(ops, 1)
            assert errors(v) == [], (at, tgt)


def test_the_new_op_validates_against_the_schema():
    import jsonschema
    from visiowork.ops import Ops
    schema = json.loads((ROOT / "schemas" / "ops.schema.json").read_text())
    o = Ops()
    o.add("set_page_cells", page=1, cells=B.page_jump_cells("arc"))
    jsonschema.validate(json.loads(o.to_json()), schema)
    with pytest.raises(ValueError):
        o.add("set_page_cells", page=1)


# ---------------------------------------------------------------- a port on the top / bottom of a block reuses the room already there
def _tick(pid, at, side="top", **kw):
    return {"id": pid, "name": "tick", "dir": "in", "at": at, "side": side, "kind": "control", **kw}


def _placed(text, ports):
    d = yaml.safe_load(text)
    d["ports"] = ports
    s = S.from_dict(d)
    S.validate(s)
    return s, L.place(s)


def test_the_room_a_top_port_asks_for():
    """stub 0.5 + symbol 0.3 + gap 0.05 + name (8 pt x 1.3 / 72 = 0.144) + peer (7 pt x 1.3 / 72 = 0.126) + 0.1 clear, rounded up to
    0.1 in: 1.1 in with a name, 1.3 in with a peer."""
    s, _ = _placed(TR.LONG, [_tick("a", "s2"), _tick("b", "s3", peer="from regs_core")])
    assert X.rooms(s) == {("s2", "top"): 1.1, ("s3", "top"): 1.3}


@pytest.mark.parametrize("ports,grow,why", [
    ([_tick("a", "s2")], 0.8, "1.1 - the 0.3 in lane pad above the first row"),
    ([_tick("a", "s2", peer="from regs_core")], 1.0, "1.3 - 0.3"),
    ([_tick("a", "s2", "bottom", peer="from regs_core")], 1.0, "1.3 - the 0.3 in lane pad under the last row"),
    ([_tick("a", "s1", peer="from regs_core"), _tick("b", "s2", peer="from regs_core"), _tick("c", "s3")], 1.0, "one row: the tallest port, once"),
    ([_tick("a", "s2", peer="from regs_core"), _tick("b", "c0", peer="from regs_core")], 2.0, "one top port in each of the two lanes"),
    ([_tick("a", "s2", peer="x"), _tick("b", "s2", "bottom", peer="x")], 2.0, "top and bottom: 1.0 each"),
])
def test_a_lane_grows_only_by_what_its_pad_lacks(ports, grow, why):
    base = L.place(sp(TR.LONG)).page[1]
    assert base == 6.6
    _, lay = _placed(TR.LONG, ports)
    assert lay.page[1] == pytest.approx(base + grow), why


def test_a_port_between_two_rows_uses_the_row_gap():
    """LANES: t1 (row 0) and t1b (row 1) of lane tx; its room here is 1.3 in (10 pt name, 9 pt peer), the row gap is 0.5 in."""
    from visiowork.block import lanes as LN
    base = L.place(sp(TL.LANES)).page[1]
    s, lay = _placed(TL.LANES, [_tick("a", "t1b", peer="x")])
    assert X.rooms(s)[("t1b", "top")] == 1.3
    assert lay.page[1] == pytest.approx(base + 1.3 - LN.ROW_GAP)                       # + 0.8
    assert lay.rect["t1"][1] - (lay.rect["t1b"][1] + lay.rect["t1b"][3]) == pytest.approx(1.3)       # the gap is the port's room
    _, lay = _placed(TL.LANES, [_tick("a", "t1", "bottom", peer="x")])
    assert lay.page[1] == pytest.approx(base + 1.3 - LN.ROW_GAP)
    _, lay = _placed(TL.LANES, [_tick("a", "t1", "bottom", peer="x"), _tick("b", "t1b", peer="x")])
    assert lay.page[1] == pytest.approx(base + 2 * 1.3 - LN.ROW_GAP)                   # one from above, one from below: both rooms, less the gap


def test_under_a_strip_label_a_port_reuses_the_pad_but_not_the_label_band():
    """Lane tx of LANES has strip labels (a 0.3 in band at its top). The port takes the 0.3 in pad under the band, never the band:
    its text could lie on a label there. So + 1.3 - 0.3 = 1.0."""
    from visiowork.block import lanes as LN
    base = L.place(sp(TL.LANES)).page[1]
    s, lay = _placed(TL.LANES, [_tick("a", "t1", peer="x")])
    assert lay.page[1] == pytest.approx(base + 1.3 - LN.LANE_PAD)
    g = lay.ports["a"]
    sx, sy, sw, sh = lay.rect["stage_a.tx"]
    assert g.name[1] + g.name[3] <= sy + sh - LN.STRIP_T - 0.05 + 1e-9                 # under the label band


def test_a_flow_row_grows_only_by_what_the_frame_margin_and_row_gap_lack():
    from visiowork.block import flow as FL
    from visiowork.block.layout import MARGIN
    base = L.place(sp(TF.FLOW))
    assert base.cells["HWP_4"][0] == 0 and base.cells["HWP_2"][0] == 1
    s, lay = _placed(TF.FLOW, [_tick("a", "HWP_4", peer="x")])
    room = X.rooms(s)[("HWP_4", "top")]
    assert room == 1.3 and lay.page[1] == pytest.approx(base.page[1] + room - MARGIN)          # first row: the 0.4 in margin under the title
    s, lay = _placed(TF.FLOW, [_tick("a", "HWP_0", peer="x")])
    assert lay.page[1] == pytest.approx(base.page[1] + 1.3 - FL.ROW_GAP)                       # between two rows: the 0.6 in row gap


@pytest.mark.parametrize("text,ports", [
    (TL.LANES, [_tick("a", "t1", peer="from regs_core"), _tick("b", "t1b", peer="from regs_core"), _tick("c", "r2", "bottom", peer="to regs_core"),
                _tick("d", "cfg_a", name="a_rather_long_name", peer="from somewhere_far_away")]),
    (TR.LONG, [_tick("a", "s2", peer="from regs_core"), _tick("b", "c0", peer="from regs_core"), _tick("c", "s0", "bottom")]),
    (TF.FLOW, [_tick("a", "HWP_4", peer="from regs_core"), _tick("b", "HWP_0", peer="x"), _tick("c", "HWP_3", "bottom", peer="x")]),
])
def test_a_port_text_keeps_clear_of_labels_titles_lane_edges_and_blocks(text, ports):
    s, lay = _placed(text, ports)
    CLEAR = 0.05

    def grown(r):
        return (r[0] - CLEAR + 1e-6, r[1] - CLEAR + 1e-6, r[2] + 2 * CLEAR - 2e-6, r[3] + 2 * CLEAR - 2e-6)
    keep_off = B.text_rects(s, lay.rect, lay.strips) + [lay.rect[x.id] for x in list(s.blocks) + list(s.outside)]
    lanes_y = sorted({round(lay.rect[sid][1] + e, 4) for sid, *_ in lay.strips for e in (0.0, lay.rect[sid][3])})
    for p in s.ports:
        g = lay.ports[p.id]
        for r in (g.name, g.peer):
            if r is None:
                continue
            for q in keep_off:
                assert not over(grown(r), q), (p.id, r, q)
            for y in lanes_y:                                                           # a lane's top / bottom edge
                assert not (r[1] - CLEAR < y < r[1] + r[3] + CLEAR), (p.id, y)
            if s.frame:
                fx, fy, fw, fh = lay.rect[s.frame["id"]]
                assert fy + CLEAR <= r[1] and r[1] + r[3] <= fy + fh - CLEAR
    v = FakeVisio()
    v.apply(B.block_ops(s, link_pages=set()), 1)
    assert errors(v) == []


def test_a_block_is_as_wide_as_the_text_of_the_port_on_top_of_it():
    s, lay = _placed(TR.LONG, [_tick("a", "c0", name="a_rather_long_name", peer="from somewhere_far_away")])
    g, (x, y, w, h) = lay.ports["a"], lay.rect["c0"]
    assert x <= g.name[0] and g.name[0] + g.name[2] <= x + w                            # so it never reaches into the gap beside the block


CONTAINER_ONLY = {("lanes", "ports"): (148, "1720426a716890b07c286682b88a267634a5ad963393e748b75e2026a03c3e5b"),
                  ("lanes", "maze"): (146, "ce87c69655bd2e12532354de970b252d8690d99fdbc0f96713104590e7a19971"),
                  ("flow", "ports"): (177, "5591ffd43b4e5afe14a615ff0e28a8a5b820fdffd729886f045fbc31808a72cd"),
                  ("flow", "maze"): (176, "cc33f52f8043aeab46ca689cb69283c721e13b4a74249d76bdbb837102921fdb")}


@pytest.mark.parametrize("name,router", CASES)
def test_a_page_whose_ports_all_stand_on_container_edges_is_unchanged(name, router):
    """Recorded before the room of a block's top / bottom port was changed (sha256 of the ops as JSON, sorted keys): PORT_LANES /
    PORT_FLOW without their ports `at:` a block."""
    d = yaml.safe_load(SPECS[name])
    blocks = {b["id"] for b in d["blocks"]}
    d["ports"] = [p for p in d["ports"] if p["at"] not in blocks]
    s = S.from_dict(d)
    S.validate(s)
    ops = json.loads(json.dumps(B.block_ops(s, link_pages=set(), router=router).ops))
    for o in ops:                                   # the review round added Shape Data BkSide to a port symbol: nothing else moved
        if o["kind"] == "drop" and o["data"].get("BkKind") == "port":
            assert o["data"].pop("BkSide") in ("left", "right", "top", "bottom")
    assert (len(ops), hashlib.sha256(json.dumps(ops, sort_keys=True).encode()).hexdigest()) == CONTAINER_ONLY[(name, router)]


# ---------------------------------------------------------------- review round: the spec refuses what it would silently change
@pytest.mark.parametrize("value", [False, True, 0, 3])
def test_jumps_that_is_no_mode_is_refused_not_turned_into_arc(value):
    """YAML reads `jumps: off` / `jumps: no` as false: it must not silently become the default arc."""
    with pytest.raises(S.SpecError, match="jumps must be arc|gap|none.*use none|use `jumps: none`"):
        sp(TR.LONG, jumps=value)
    assert yaml.safe_load("jumps: off")["jumps"] is False and yaml.safe_load("jumps: no")["jumps"] is False


def test_unknown_keys_of_a_port_or_a_boundary_are_refused():
    d = yaml.safe_load(PORT_FLOW)
    d["ports"] = [{"id": "p", "dir": "in", "at": "b0", "direction": "out", "label": "x"}]
    with pytest.raises(S.SpecError, match=r"port p: unknown key\(s\) direction, label \(known: id, name, dir, at, side, peer, kind, bus, to\)"):
        S.from_dict(d)
    d = yaml.safe_load(PORT_FLOW)
    d["boundaries"][0]["label"] = "cdc"
    with pytest.raises(S.SpecError, match=r"boundary cdc: unknown key\(s\) label \(known: id, in, between, after, lanes, left, right\)"):
        S.from_dict(d)


def test_a_port_must_say_its_direction():
    d = yaml.safe_load(PORT_FLOW)
    d["ports"] = [{"id": "p", "at": "b0"}]
    with pytest.raises(S.SpecError, match="port p: missing 'dir'"):
        S.from_dict(d)


# ---------------------------------------------------------------- review round: raw line-jump cells, to try a setting in Visio
def test_jumps_takes_raw_cells_for_the_page_and_the_connectors():
    raw = {"page": {"LineJumpCode": 4, "LineJumpStyle": 1}, "connector": {"ConLineJumpCode": 2, "ConLineJumpStyle": 1, "ConFixedCode": 1}}
    s = sp(TR.LONG, jumps=raw)
    ops = B.block_ops(s, link_pages=set()).ops
    page = [o for o in ops if o["kind"] == "set_page_cells"]
    assert len(page) == 1 and page[0]["cells"] == {"LineJumpCode": 4, "LineJumpStyle": 1}                # exactly what was written, nothing added
    wires = [o for o in ops if o["kind"] == "connect"]
    assert len(wires) == len(s.edges)
    for o in wires:
        c = o["cells"]
        assert c["ConLineJumpCode"] == "2" and c["ConLineJumpStyle"] == "1" and c["ConFixedCode"] == "1"
        assert "ConLineJumpDirX" not in c
    only = B.block_ops(sp(TR.LONG, jumps={"connector": {"ConLineJumpCode": 2}}), link_pages=set()).ops
    assert not [o for o in only if o["kind"] == "set_page_cells"]                                        # no page group: the sheet is not touched
    assert all(o["cells"]["ConFixedCode"] == "2" for o in only if o["kind"] == "connect")
    for bad, msg in (({"pages": {}}, "unknown group"), ({"page": {"LineJump": 1}}, "unknown page cell"),
                     ({"connector": {"LineJumpCode": 1}}, "unknown connector cell"), ({"page": {"LineJumpCode": "1"}}, "must be a number"),
                     ({"page": {"LineJumpCode": True}}, "must be a number"), ({}, "give `page` and / or `connector`")):
        with pytest.raises(S.SpecError, match=msg):
            sp(TR.LONG, jumps=bad)
    with pytest.raises(S.SpecError, match="jumps needs routes: fixed"):
        sp(TL.GRID, jumps=raw)


# ---------------------------------------------------------------- review round: the reviewer's two pages
REV_LANES = """
kind: large
layout: lanes
show_id: false
show_control: true
lanes: [{id: ctl}, {id: main}]
containers:
  - {id: core, name: core, cell: [0, 0]}
  - {id: link, name: link, cell: [0, 1]}
blocks:
  - {id: s0, name: xfer_a, role: datapath, parent: core, lane: main, cell: [0, 0]}
  - {id: s1, name: pulse_a, role: datapath, parent: core, lane: main, cell: [0, 1]}
  - {id: s2, name: check_unit, role: datapath, parent: core, lane: main, cell: [0, 2]}
  - {id: c0, name: regs_core, role: control, parent: core, lane: ctl, cell: [0, 1]}
  - {id: t0, name: pulse_b, role: datapath, parent: link, lane: main, cell: [0, 0]}
  - {id: t1, name: alarm_hub, role: safety, parent: link, lane: ctl, cell: [0, 0]}
edges:
  - {from: s0, to: s1, label: data, bus: true}
  - {from: s1, to: s2, label: data, bus: true}
  - {from: s2, to: t0, label: line, bus: true}
  - {from: c0, to: s1, label: cfg, kind: control}
  - {from: t0, to: t1, label: fault, kind: control}
"""
REV_FLOW = """
kind: small
layout: flow
frame: {id: frame}
blocks:
  - {id: b0, name: xfer_a, role: datapath}
  - {id: b1, name: pulse_a, role: datapath}
  - {id: b2, name: check_unit, role: datapath}
  - {id: b3, name: regs_core, role: control}
edges:
  - {from: b0, to: b1, label: data, bus: true}
  - {from: b1, to: b2, label: data, bus: true}
  - {from: b3, to: b1, label: cfg, kind: control}
"""


def _routes_of(text, ports, router):
    """spec, layout, {edge index: points}, {port id: points}, [(edge index, label box)] of a page."""
    d = yaml.safe_load(text)
    if ports:
        d["ports"] = ports
    s = S.from_dict(d)
    S.validate(s)
    ops = B.block_ops(s, link_pages=set(), router=router).ops
    ref = {o["ref"]: o for o in ops}
    conns = [o for o in ops if o["kind"] == "connect"]
    idx = {o["ref"]: n for n, o in enumerate(conns)}
    edges, wires, labels = {}, {}, []
    for o in ops:
        if o["kind"] != "route":
            continue
        c = ref[o["shape"]]
        pts = [tuple(p) for p in o["points"]]
        if c["data"].get("BkPort"):
            wires[c["data"]["BkPort"]] = pts
        else:
            edges[idx[c["ref"]]] = pts
            at, w = o["label_at"], o["label_w"]
            labels.append((idx[c["ref"]], (at[0] - w / 2 + 0.05, at[1] - 0.06, w - 0.1, 0.12)))        # the text itself (label_w has 0.1 spare)
    return s, L.place(s), edges, wires, labels


A2_PORTS = [
    [{"id": "p3", "name": "err", "dir": "out", "at": "core", "side": "right", "to": "s0", "kind": "control"}],
    [{"id": "p3", "name": "err", "dir": "out", "at": "core", "side": "right", "to": "s2", "kind": "control"}],
    [{"id": "p3", "name": "req", "dir": "in", "at": "core", "side": "left", "to": "s2", "kind": "control"}],
    [{"id": "p3", "name": "req", "dir": "in", "at": "link", "side": "left", "to": "t0"}],
    [{"id": "p3", "name": "obs", "dir": "out", "at": "core", "side": "bottom", "to": "c0"}],
    [{"id": "p3", "name": "tick", "dir": "in", "at": "core", "side": "top", "to": "s1", "kind": "control"}],
    [{"id": "p3", "name": "aux", "dir": "in", "at": "s1", "side": "left"}, {"id": "p4", "name": "aux_o", "dir": "out", "at": "s1", "side": "right"}],
    [{"id": "p3", "name": "clk_a", "dir": "in", "at": "core", "side": "left", "kind": "control"}],
]


@pytest.mark.parametrize("router", ROUTERS)
@pytest.mark.parametrize("ports", A2_PORTS, ids=lambda p: "+".join(f"{x['at']}.{x.get('side')}.{x.get('to', '-')}" for x in p))
def test_a_port_never_bends_or_shifts_a_straight_data_edge(ports, router):
    """A data edge that is one straight horizontal piece through the middle of its blocks without the port is the same piece
    with it: two points, at its source block's centre height."""
    s0, lay0, base, _, _ = _routes_of(REV_LANES, [], router)
    s, lay, got, wires, _ = _routes_of(REV_LANES, ports, router)
    assert len(wires) == len(ports)
    straight = [i for i, pts in base.items() if s0.edges[i].flow == "data" and len(pts) == 2 and pts[0][1] == pts[1][1]]
    assert len(straight) == 3
    for i in straight:
        e = s.edges[i]
        mid0 = lay0.rect[e.src][1] + lay0.rect[e.src][3] / 2
        mid = lay.rect[e.src][1] + lay.rect[e.src][3] / 2
        assert base[i][0][1] == pytest.approx(mid0)
        assert len(got[i]) == 2 and got[i][0][1] == got[i][1][1] == pytest.approx(mid), (e.label, got[i])


def _tips(text, ports):
    d = yaml.safe_load(text)
    d["ports"] = ports
    s = S.from_dict(d)
    S.validate(s)
    lay = L.place(s)
    return lay, [lay.ports[p["id"]].tip for p in ports]


@pytest.mark.parametrize("text,at", [(REV_LANES, "core"), (REV_FLOW, "frame")], ids=["lanes", "flow"])
def test_free_ports_of_an_edge_stand_in_declaration_order(text, at):
    from visiowork.block import lanes as LN
    for side in ("left", "right"):
        lay, tips = _tips(text, [{"id": f"p{n}", "name": f"sig_{n}", "dir": "in", "at": at, "side": side} for n in range(4)])
        ys = [t[1] for t in tips]
        x, y, w, h = lay.rect[at]
        assert ys == sorted(ys, reverse=True), (side, ys)                                  # from the top, as declared
        assert all(a - b >= X.SYM_H + 0.1 - 1e-9 for a, b in zip(ys, ys[1:]))
        assert ys[0] + X.SYM_H / 2 <= y + h - LN.TITLE_H + 1e-9 and ys[-1] - X.SYM_H / 2 >= y   # under the title strip, on the edge
    for side in ("top", "bottom"):
        lay, tips = _tips(text, [{"id": f"p{n}", "name": f"sig_{n}", "dir": "in", "at": at, "side": side} for n in range(4)])
        xs = [t[0] for t in tips]
        assert xs == sorted(xs) and len(set(xs)) == 4, (side, xs)                           # from the left, as declared
        texts = [lay.ports[f"p{n}"].name for n in range(4)]
        assert not any(over(a, b) for i, a in enumerate(texts) for b in texts[i + 1:])


def test_ports_with_to_stand_level_with_their_block_and_the_free_ones_keep_their_order():
    ports = [{"id": f"p{n}", "name": f"sig_{n}", "dir": "in", "at": "core", "side": "left", **({"to": "s0"} if n % 2 else {})} for n in range(8)]
    lay, tips = _tips(REV_LANES, ports)
    x, y, w, h = lay.rect["s0"]
    level = [tips[n][1] for n in range(8) if n % 2]
    free = [tips[n][1] for n in range(8) if not n % 2]
    assert all(y <= v <= y + h for v in level) and level == sorted(level, reverse=True)
    assert free == sorted(free, reverse=True)                                              # sig_0, sig_2, sig_4, sig_6 from the top
    allv = sorted(level + free)
    assert all(b - a >= X.SYM_H + 0.1 - 1e-9 for a, b in zip(allv, allv[1:]))
    cx, cy, cw, ch = lay.rect["core"]
    assert max(free) + X.SYM_H / 2 <= cy + ch - 0.4 + 1e-9                                 # none level with the container's title


# ---------------------------------------------------------------- review round: what the lint must see on a port / boundary
def _page_of(text=PORT_LANES):
    v = FakeVisio()
    v.apply(B.block_ops(sp(text), link_pages=set()), 1)
    assert errors(v) == []
    return v, v.doc.pages[0]


def _b016(v):
    return [m for r, m in errors(v) if r == "B016"]


def test_lint_a_port_without_its_wire():
    v, pg = _page_of()
    wire = next(x for x in pg.shapes.values() if x.one_d and x.data.get("BkPort") == "p_clk")
    del pg.shapes[wire.id]
    pg.connects = [c for c in pg.connects if c.connector_id != wire.id]
    assert any("port 'p_clk'" in m and "has no wire" in m for m in _b016(v)), _b016(v)


def test_lint_a_port_symbol_moved_off_the_end_of_its_wire():
    v, pg = _page_of()
    sym = TL.by_id(pg, "p_clk")
    sym.pin = (sym.pin[0] - 0.6, sym.pin[1])
    assert any("port 'p_clk'" in m and "does not end on the symbol" in m for m in _b016(v)), _b016(v)


def test_lint_a_container_port_moved_inside_its_container():
    v, pg = _page_of()
    sym = TL.by_id(pg, "p_clk")
    sym.pin = (sym.pin[0] + 1.2, sym.pin[1])
    got = _b016(v)
    assert any("port 'p_clk'" in m and "outside" in m and "left" in m for m in got), got
    v, pg = _page_of()
    sym, host = TL.by_id(pg, "p_clk"), TL.by_id(pg, "core")
    sym.pin = (host.bbox()[2] + 0.6, sym.pin[1])                                   # outside, but on the wrong side
    assert any("port 'p_clk'" in m and "left" in m for m in _b016(v))


def test_lint_a_direction_that_is_not_the_master():
    v, pg = _page_of()
    sym = TL.by_id(pg, "p_out")
    assert sym.master == "PortOut"
    sym.data["BkDir"] = "in"
    assert any("port 'p_out'" in m and "BkDir 'in'" in m and "PortOut" in m for m in _b016(v)), _b016(v)


def test_lint_a_boundary_without_its_two_names():
    v, pg = _page_of()
    for x in pg.shapes.values():
        if x.data.get("BkId", "").startswith("cdc.left"):
            x.text = ""
    got = _b016(v)
    assert any("boundary 'cdc'" in m and "left" in m and "name" in m for m in got), got
    v, pg = _page_of()
    for x in [x for x in pg.shapes.values() if x.data.get("BkId", "").startswith("cdc.right")]:
        del pg.shapes[x.id]
    assert any("boundary 'cdc'" in m and "right" in m for m in _b016(v))


@pytest.mark.parametrize("name,router", CASES)
def test_the_new_lint_rules_pass_on_every_built_page_and_on_the_written_file(tmp_path, name, router):
    spec, doc = tmp_path / "d.yaml", tmp_path / "d.vsdx"
    spec.write_text(SPECS[name])
    assert cli("block", "build", "--doc", str(doc), "--spec", str(spec), "--page", "1", "--router", router).returncode == 0
    a = cli("audit", "--doc", str(doc), "--kind", "block")
    assert "B016" not in a.stdout, a.stdout[-800:]


# ---------------------------------------------------------------- review round: no wire through an edge label
def _full_boxes(text, ports, router):
    """[(edge index, the label's whole text block)] as the file stores it (label_w wide, one line high)."""
    d = yaml.safe_load(text)
    if ports:
        d["ports"] = ports
    s = S.from_dict(d)
    S.validate(s)
    ops = B.block_ops(s, link_pages=set(), router=router).ops
    conns = {o["ref"]: n for n, o in enumerate([o for o in ops if o["kind"] == "connect"])}
    return [(conns[o["shape"]], (o["label_at"][0] - o["label_w"] / 2, o["label_at"][1] - 0.07, o["label_w"], 0.14))
            for o in ops if o["kind"] == "route" and o.get("label_at")]


A1_PAGES = [("PORT_LANES", PORT_LANES, None), ("PORT_FLOW", PORT_FLOW, None),
            ("rev bottom to c0", REV_LANES, [{"id": "p2", "name": "obs", "dir": "out", "at": "core", "side": "bottom", "to": "c0"}]),
            ("rev top to s1", REV_LANES, [{"id": "p2", "name": "tick", "dir": "in", "at": "core", "side": "top", "to": "s1", "kind": "control"}]),
            ("rev right to s0", REV_LANES, [{"id": "p2", "name": "err", "dir": "out", "at": "core", "side": "right", "to": "s0", "kind": "control"}]),
            ("rev flow bottom to b3", REV_FLOW, [{"id": "p2", "name": "obs", "dir": "out", "at": "frame", "side": "bottom", "to": "b3"}])]


@pytest.mark.parametrize("router", ROUTERS)
@pytest.mark.parametrize("name,text,ports", A1_PAGES, ids=[a[0] for a in A1_PAGES])
def test_no_wire_runs_through_an_edge_label_on_a_page_with_ports(name, text, ports, router):
    """The reviewer's page: a port wire from regs_core down to the bottom edge passes the gap between two blocks, where the
    label of their data edge stands. The label keeps its whole text block clear of every port wire (it moves along its own
    wire), and no edge runs through another edge's label."""
    s, lay, edges, wires, _ = _routes_of(text, ports, router)
    boxes = _full_boxes(text, ports, router)
    assert wires and boxes
    for i, box in boxes:
        for pid, pts in wires.items():
            assert not hits(pts, box), (s.edges[i].label, "under the wire of port", pid, box, pts)
        for j, pts in edges.items():
            if j != i:
                assert not hits(pts, box), (s.edges[i].label, "under edge", s.edges[j].label)
        assert TR.box_to_route(box, edges[i]) <= 0.3                                   # still beside its own wire


def test_check_warns_when_a_wire_runs_through_an_edge_label(tmp_path, monkeypatch):
    """What cannot be avoided is reported: the builder is made to put every label on the port's wire."""
    from visiowork import check as C
    from visiowork.vsdx import deliver
    from visiowork.vsdx.interp import Backend
    ports = [{"id": "p2", "name": "obs", "dir": "out", "at": "core", "side": "bottom", "to": "c0"}]
    clean = tmp_path / "clean.vsdx"
    spec = tmp_path / "d.yaml"
    spec.write_text(yaml.safe_dump({**yaml.safe_load(REV_LANES), "ports": ports}))
    assert "D011" not in cli("block", "build", "--doc", str(clean), "--spec", str(spec), "--page", "1").stdout
    monkeypatch.setattr(B, "GIVE_WAY", False)                                      # the port's wire does not give way ...
    s, lay, edges, wires, _ = _routes_of(REV_LANES, ports, "ports")
    a, b = max(zip(wires["p2"], wires["p2"][1:]), key=lambda q: abs(q[0][1] - q[1][1]))    # its longest vertical piece
    spot = (a[0], round((a[1] + b[1]) / 2, 4))
    monkeypatch.setattr(R, "place_labels", lambda items, blocks, wires=(), **kw: [spot] + [(0.5 + 0.6 * k, 0.3) for k in range(len(items) - 1)])
    doc = tmp_path / "d.vsdx"
    d = deliver.open_doc(str(doc))
    deliver.target_page(d, 1)
    be = Backend(d)
    be.apply(B.block_ops(sp(REV_LANES, ports=ports), link_pages=set()).ops, 1)
    be.finish()
    deliver.write(d, str(doc), 1, None)
    got = [v for v in C.check(str(doc)).violations if v.rule == "D011" and "under the wire" in v.message]
    assert len(got) == 1 and got[0].severity == "warn" and "obs" in got[0].message, [v.message for v in C.check(str(doc)).violations]


# ---------------------------------------------------------------- review round (A5): a label's whole block clear of a boundary line and of a port
A5_PAGES = [("lanes between", REV_LANES, {"boundaries": [{"id": "x0", "in": "core", "between": ["s0", "s1"], "left": "clk_a", "right": "clk_b"}]}),
            ("flow after 0", REV_FLOW, {"boundaries": [{"id": "x0", "in": "frame", "after": 0, "left": "clk_a", "right": "clk_b"}]}),
            ("flow 7 ports", REV_FLOW, {"ports": [{"id": f"p{n}", "name": f"sig_{n}", "dir": "in", "at": "b1", "side": "left"} for n in range(7)]}),
            ("PORT_LANES", PORT_LANES, {}), ("PORT_FLOW", PORT_FLOW, {})]


@pytest.mark.parametrize("router", ROUTERS)
@pytest.mark.parametrize("name,text,upd", A5_PAGES, ids=[a[0] for a in A5_PAGES])
def test_a_label_block_keeps_clear_of_a_boundary_line_and_of_every_port(name, text, upd, router):
    """A straight hop that crosses a boundary has the line in the middle of its gap: a centred label would straddle it. The label
    stands on one side, its whole text block (label_w wide) at least 0.03 in off the dashed line, and off every port symbol / text."""
    s = sp(text, **upd)
    lay = L.place(s)
    ops = B.block_ops(s, link_pages=set(), router=router).ops
    boxes = [(o["label_at"][0] - o["label_w"] / 2, o["label_at"][1] - 0.07, o["label_w"], 0.14) for o in ops if o["kind"] == "route" and o.get("label_at")]
    assert len(boxes) == len(s.edges)
    for x in s.boundaries:
        lx, y, _, h = lay.rect[x.id]
        for bx in boxes:
            assert not over(bx, (lx - 0.03, y, 0.06, h)), (x.id, bx, lx)
    for g in lay.ports.values():
        for r in (g.sym, g.name, g.peer):
            for bx in boxes:
                assert r is None or not over(bx, r), (g.port.id, bx, r)


# ---------------------------------------------------------------- acceptance round: a label under the wire of its antiparallel partner
ANTI = """
kind: large
layout: lanes
show_id: false
show_control: true
lanes: [{id: ctl}, {id: main}]
containers:
  - {id: core, name: pipe_core, cell: [0, 0]}
blocks:
  - {id: s0, name: xfer_a, role: datapath, parent: core, lane: main, cell: [0, 0]}
  - {id: s1, name: pulse_a, role: datapath, parent: core, lane: main, cell: [0, 1]}
  - {id: c0, name: regs_core, role: control, parent: core, lane: ctl, cell: [0, 0]}
  - {id: c1, name: check_unit, role: control, parent: core, lane: ctl, cell: [0, 1]}
edges:
  - {from: s0, to: s1, label: data, bus: true}
"""


def _pin(n, name, dir_, side, to):
    return {"id": f"p{n}", "name": name, "dir": dir_, "at": "core", "side": side, "to": to, "kind": "control"}


ANTI_PAGES = [
    ("ports", ('c0', 'c1'), ('pause_request_tx', 'done_ack'), True,
     [_pin(0, "irq_event", "in", "right", "s1"), _pin(1, "irq_event", "out", "bottom", "c1"), _pin(2, "irq_event", "out", "bottom", "c1"), _pin(3, "ts", "out", "right", "c0")]),
    ("ports", ('s0', 's1'), ('pause_request_tx', 'ack'), True,
     [_pin(0, "ts", "out", "top", "s0"), _pin(1, "tick", "out", "left", "c1"), _pin(2, "irq_event", "in", "left", "s1")]),
    ("ports", ('s0', 's1'), ('req', 'done_ack'), True,
     [_pin(0, "tick", "out", "top", "c0"), _pin(1, "tick", "out", "right", "s0"), _pin(2, "ts", "in", "top", "c1"), _pin(3, "irq_event", "in", "bottom", "s1")]),
    ("ports", ('s0', 's1'), ('a', 'pause_grant_status'), True,
     [_pin(0, "tick", "in", "right", "s0"), _pin(1, "tick", "out", "left", "c0"), _pin(2, "irq_event", "in", "right", "c1")]),
    ("ports", ('s0', 's1'), ('req', 'done_ack'), True,
     [_pin(0, "tick", "in", "left", "s1"), _pin(1, "irq_event", "in", "bottom", "s0"), _pin(2, "irq_event", "out", "bottom", "c1"), _pin(3, "ts", "in", "right", "c0")]),
]


def _wire_name(pic, k):
    return k[len("port:"):] if isinstance(k, str) else pic.labels[k][0]


def _under(text, upd, router):
    """[(label, the wire it lies under)]: an edge label's text (its block less the 0.05 in margins, as high as its font makes it:
    judge.Picture.rect) crossed by another wire."""
    pic = J.from_ops(B.block_ops(sp(text, **upd), link_pages=set(), router=router).ops)
    return [(pic.labels[i][0], _wire_name(pic, k)) for i, k in J.measure(pic, wires=False)["under"]]


@pytest.mark.parametrize("router,pair,labels,data,ports", ANTI_PAGES, ids=[f"{a[1][0]}{a[1][1]}-{a[2][1]}-{len(a[4])}pins" for a in ANTI_PAGES])
def test_a_label_is_not_put_on_the_wire_of_its_antiparallel_partner(router, pair, labels, data, ports):
    """Two control edges run a -> b and b -> a between two neighbouring blocks of one lane; boundary pins stand on the container
    edge and their wires pass close by. On each of these pages one edge's label lay on its partner's wire before (it was kept
    off the pin's wire only). A label counts every other wire like a block, and a pin's wire that would then run through a label
    is routed again, round it."""
    d = yaml.safe_load(ANTI)
    edges = (d["edges"] if data else []) + [{"from": pair[0], "to": pair[1], "label": labels[0], "kind": "control"},
                                            {"from": pair[1], "to": pair[0], "label": labels[1], "kind": "control"}]
    s = sp(ANTI, edges=edges, ports=ports)
    # Review 2 (R4): on the first page the pin p2's only way round the labels has a 0.05 in jog and ends 0.05 in from pin p1's
    # end on regs_core, and the edge's own ways round cross one more wire: none is taken. The label then touches its partner's
    # wire with the 0.03 in margin of its text (no glyph: `check` reports nothing); on the other four nothing lies under a wire.
    left = [("pause_request_tx", "done_ack")] if (pair, len(ports)) == (("c0", "c1"), 4) else []
    assert _under(ANTI, {"edges": edges, "ports": ports}, router) == left
    assert J.measure(J.from_ops(B.block_ops(s, link_pages=set(), router=router).ops), wires=False)["check_under"] == []
    ops = B.block_ops(s, link_pages=set(), router=router)
    assert sum(1 for o in ops.ops if o["kind"] == "route") == len(edges) + len(ports)
    for o in ops.ops:                                                    # a wire routed again is still orthogonal
        if o["kind"] == "route":
            pts = o["points"]
            assert all((a[0] == b[0]) != (a[1] == b[1]) for a, b in zip(pts, pts[1:]))
    v = FakeVisio()
    v.apply(ops, 1)
    assert errors(v) == []


@pytest.mark.parametrize("router", ROUTERS)
def test_every_pin_of_a_big_page_gets_its_stored_wire(router):
    """44 blocks, a pin on the top edge of every stage (to its first block, under the stage's title) and one on the bottom edge: a
    title in front of the pin's edge point must not move the wire's start off the point (it was left without a stored route)."""
    d = yaml.safe_load(TR.big())
    d["ports"] = [{"id": f"p{k}", "name": f"sig_{k}", "dir": "in", "at": f"stage_{k}", "side": "top", "to": f"t{k}_0", "kind": "control", "peer": "from regs_core"}
                  for k in range(7)] + [{"id": f"q{k}", "name": f"out_{k}", "dir": "out", "at": f"stage_{k}", "side": "bottom", "to": f"r{k}_1"} for k in range(7)]
    d["boundaries"] = [{"id": "cut", "in": "pipe_core", "after": 1, "left": "clk_a", "right": "clk_b"}]
    s = S.from_dict(d)
    S.validate(s)
    ops = B.block_ops(s, link_pages=set(), router=router)
    ref = {o["ref"]: o for o in ops.ops}
    stored = {ref[o["shape"]]["data"].get("BkPort") for o in ops.ops if o["kind"] == "route"} - {None}
    assert stored == {p.id for p in s.ports}
    assert _under(TR.big(), {"ports": d["ports"], "boundaries": d["boundaries"]}, router) == []
    v = FakeVisio()
    v.apply(ops, 1)
    assert errors(v) == []


# ---------------------------------------------------------------- acceptance round 2: a vertical antiparallel pair over a busy block
# check_unit stands directly above pipe_mux; select_path_mode runs down, path_is_idle runs up (a short vertical hop, the two wires
# 0.1 .. 0.25 in apart). pipe_mux is busy: three buses from the left, one out, a control edge and a bus from below.
VERT = """
kind: large
layout: lanes
show_id: false
show_control: true
lanes: [{id: svc}, {id: main}]
containers:
  - {id: core, name: pipe_core, cell: [0, 0]}
  - {id: aux, name: link_core, cell: [0, 1]}
blocks:
  - {id: a0, name: xfer_a, role: datapath, parent: core, lane: main, cell: [0, 0]}
  - {id: a1, name: xfer_b, role: datapath, parent: core, lane: main, cell: [1, 0]}
  - {id: a2, name: pulse_a, role: datapath, parent: core, lane: main, cell: [0, 1]}
  - {id: idle, name: idle_src, role: datapath, parent: core, lane: main, cell: [2, 1]}
  - {id: x, name: check_unit, role: control, parent: core, lane: main, cell: [0, 2]}
  - {id: y, name: pipe_mux, role: datapath, parent: core, lane: main, cell: [1, 2]}
  - {id: z, name: pulse_b, role: datapath, parent: core, lane: main, cell: [1, 3]}
  - {id: far, name: regs_core, role: control, parent: core, lane: main, cell: [2, 3]}
  - {id: svc0, name: alarm_hub, role: control, parent: aux, lane: svc, cell: [0, 0]}
edges:
  - {from: x, to: y, label: select_path_mode, kind: control}
  - {from: y, to: x, label: path_is_idle, kind: control}
  - {from: a0, to: y, label: data_a, bus: true}
  - {from: a1, to: y, label: data_b, bus: true}
  - {from: a2, to: y, label: data_c, bus: true}
  - {from: y, to: z, label: data, bus: true}
  - {from: far, to: y, label: force_idle_request, kind: control}
  - {from: idle, to: y, label: idle_code, bus: true}
  - {from: svc0, to: x, label: enable, kind: control}
"""


def _label_faults(text, upd, router):
    """[(label, "under", wire) | (label, "overlaps", label)] of a page: a label's text crossed by another wire, two texts
    overlapping; and {label: (its text's box, its route)}. The text as high as its font makes it (judge.Picture.rect)."""
    pic = J.from_ops(B.block_ops(sp(text, **upd), link_pages=set(), router=router).ops)
    bad = [(pic.labels[i][0], "under", _wire_name(pic, k)) for i, k in J.measure(pic, wires=False)["under"]]
    keys = list(pic.labels)
    bad += [(pic.labels[i][0], "overlaps", pic.labels[j][0]) for n, i in enumerate(keys) for j in keys[n + 1:] if over(pic.rect(i, "text"), pic.rect(j, "text"))]
    return bad, {pic.labels[i][0]: (pic.rect(i, "text"), pic.wires[i]) for i in keys}


VERT_PINS = [_pin(n, f"sig_{n}", "in" if n % 2 else "out", ["top", "bottom", "left", "right"][n % 4], ["a0", "a1", "a2", "idle", "z", "far"][n % 6]) for n in range(8)]
VERT_CUT = [{"id": "cut", "in": "core", "after": 0, "left": "clk_a", "right": "clk_b"}]


@pytest.mark.parametrize("router", ROUTERS)
@pytest.mark.parametrize("upd", [{}, {"ports": VERT_PINS}, {"ports": VERT_PINS, "boundaries": VERT_CUT}], ids=["plain", "pins", "pins+boundary"])
def test_the_labels_of_a_vertical_antiparallel_pair_stand_clear_of_both_wires_and_of_each_other(upd, router):
    """Right beside its own wire each label would lie on its partner's wire (or on a bus that runs left of the pair). A label of a
    straight vertical hop may stand up to 0.3 in from its own wire, beyond the wire next to it: the two stand one above the
    other on the free side."""
    bad, boxes = _label_faults(VERT, upd, router)
    assert bad == []
    (ra, wa), (rb, wb) = boxes["select_path_mode"], boxes["path_is_idle"]
    # the two do not overlap. (Measured at the real text height since review 2, R7: a 7 pt label is 0.14 in high, not 0.10, and
    # on the plain page with router maze the two line boxes stand 0.009 in apart, the glyph boxes `check` judges 0.03 in.)
    assert not over(ra, rb)
    for r, own, other in ((ra, wa, wb), (rb, wb, wa)):
        assert TR.box_to_route(r, own) <= R.FAR + 0.05 + 1e-9                               # still its own wire's label
        assert TR.box_to_route(r, other) >= 0.04                                            # and off the partner's wire
        assert min(own[0][1], own[1][1]) <= r[1] and r[1] + r[3] <= max(own[0][1], own[1][1])   # level with its hop
    s = sp(VERT, **upd)
    v = FakeVisio()
    v.apply(B.block_ops(s, link_pages=set(), router=router), 1)
    assert errors(v) == []


def test_the_vertical_pair_page_passes_check_without_a_label_warning(tmp_path):
    spec, doc = tmp_path / "d.yaml", tmp_path / "d.vsdx"
    spec.write_text(yaml.safe_dump({**yaml.safe_load(VERT), "ports": VERT_PINS, "boundaries": VERT_CUT}))
    for router in ROUTERS:
        doc.unlink(missing_ok=True)
        r = cli("block", "build", "--doc", str(doc), "--spec", str(spec), "--page", "1", "--router", router)
        assert r.returncode == 0 and "check: PASS" in r.stdout and "D011" not in r.stdout, r.stdout[-600:]


# ---------------------------------------------------------------- acceptance round 3: the pair 0.3 in apart, the left side taken
def _pair_case(strict):
    """Numbers of a reported page, moved to the origin: check_unit over pipe_mux with a 0.5 in gap, the two wires of the pair 0.3 in
    apart, a 16-char and a 12-char label; everything left of the left wire is taken (another edge's label and what stands there)."""
    upper, lower = (6.1, 5.0, 1.2, 0.7), (5.75, 3.8, 1.9, 0.7)
    down, up_ = [(6.4, 5.0), (6.4, 4.5)], [(6.7, 4.5), (6.7, 5.0)]
    side = [(7.65, 4.15), (8.5, 4.15)]
    taken_left = (5.2, 4.5, 1.15, 0.5)                       # reaches the left wire's own spot (x 6.35)
    wires = [seg for pts in (down, up_, side) for seg in zip(pts, pts[1:])]
    h = 7 * 1.45 / 72
    at = R.place_labels([(down, 1.0, h), (up_, 0.725, h)], [upper, lower, taken_left, (7.938, 4.196, 0.275, 0.15)], wires, strict=strict)
    return at, [(at[0][0] - 0.5, at[0][1] - h / 2, 1.0, h), (at[1][0] - 0.3625, at[1][1] - h / 2, 0.725, h)], (down, up_), (upper, lower)


@pytest.mark.parametrize("strict", [True, False], ids=["page with pins", "plain page"])
def test_both_labels_of_a_pair_fit_on_the_free_side_one_above_the_other(strict):
    """The only free room is right of the right wire, 0.5 in high: both labels stand there, the left wire's label beyond its
    partner's wire (0.4 in from its own), the two at different heights with a gap between them."""
    at, (ra, rb), (down, up_), (upper, lower) = _pair_case(strict)
    for r in (ra, rb):
        block = (r[0] - 0.05, r[1], r[2] + 0.1, r[3])                                     # the whole text block
        assert block[0] >= 6.7 and not hits(down, block) and not hits(up_, block), r      # right of both wires, on neither
        assert 4.5 <= r[1] and r[1] + r[3] <= 5.0                                         # inside the gap between the two blocks
        assert not over(r, upper) and not over(r, lower)
    assert not over((ra[0], ra[1] - 0.03, ra[2], ra[3] + 0.06), rb), (ra, rb)             # 0.03 in between the two at least
    assert ra[0] - 6.4 <= R.FAR + 1e-9                                                    # the far one: no further than FAR from its own wire


# ---------------------------------------------------------------- acceptance round 4: small (flow) pages without ports
SMALL_PAGES = ROOT / "tests" / "fixtures" / "block_small_pages"


@pytest.mark.parametrize("page,router", [("stacked_column", "maze"), ("stacked_column", "ports"), ("nine_blocks", "ports"), ("nine_blocks", "maze")])
def test_no_label_under_a_wire_on_an_ordinary_small_page(page, router):
    """Two made-up small pages (flow layout, outside boxes, edges to / from the frame, no ports): `stacked_column` had labels
    under a wire with router maze, `nine_blocks` with router ports. Where no spot beside a label's own wire is clear, the edge
    whose wire runs through the label gives way: it is routed again round the labels.
    Review 2 (R2): `nine_blocks` with router ports keeps its one label under a wire. The crossing edge is 11.0 in long; its
    ways round the label are 16.2 in (its two ends kept) and 12.85 in (an end moved), more than the 1.5 in a way round may
    add, and the one way within that length has 0.05 in jogs. It is left as the router drew it; `check` warns (D011)."""
    text = yaml.safe_dump(json.loads((SMALL_PAGES / f"{page}.json").read_text()))
    bad, _ = _label_faults(text, {}, router)
    left = [("sxxxxxxxxxxxxxx", "under", "sxxxxxxxxxxxxxxxxx")] if (page, router) == ("nine_blocks", "ports") else []
    assert [x for x in bad if x[1] == "under"] == left
    s = sp(text)
    ops = B.block_ops(s, link_pages=set(), router=router)
    routes = [o["points"] for o in ops.ops if o["kind"] == "route"]
    assert len(routes) == len(s.edges)
    rects = [L.place(s).rect[x.id] for x in list(s.blocks) + list(s.outside)]
    for pts in routes:                                                   # a wire routed again is orthogonal and enters no block
        pts = [tuple(q) for q in pts]
        assert all((a[0] == b[0]) != (a[1] == b[1]) for a, b in zip(pts, pts[1:]))
        assert not any(hits(pts, (x + 0.02, y + 0.02, w - 0.04, h - 0.04)) for x, y, w, h in rects)
    v = FakeVisio()
    v.apply(ops, 1)
    assert errors(v) == []


def test_router_ports_keeps_every_end_on_its_own_port_when_an_edge_gives_way():
    for page in ("stacked_column", "nine_blocks"):
        s = sp(yaml.safe_dump(json.loads((SMALL_PAGES / f"{page}.json").read_text())))
        ops = B.block_ops(s, link_pages=set(), router="ports").ops
        lay = L.place(s)
        rows = [(e, [tuple(p) for p in o["points"]], None, None) for e, o in zip(s.edges, [o for o in ops if o["kind"] == "route"])]
        inner = {x.id for x in s.blocks}                    # (two edges of one outside box to the frame share its point, as in 0.10)
        for key, ends in TR.by_side(s, lay, rows).items():
            at = sorted(a for a, _ in ends)
            assert key[0] not in inner or all(b - a >= 0.1 - 1e-6 for a, b in zip(at, at[1:])), (page, key, at)


def test_long_maze_differs_from_0_10_in_one_edge_only():
    """The one recorded page that changed (see hashes.json / the test above): edge hold_req and its label, nothing else."""
    ops = B.block_ops(sp(TR.LONG), link_pages=set(), router="maze").ops
    ref = {o["ref"]: o for o in ops}
    routes = {ref[o["shape"]]["data"]["BkLabel"]: o for o in ops if o["kind"] == "route"}
    assert routes["hold_req"]["points"] == [[9.2, 3.3], [9.2, 3.95], [1.3, 3.95], [1.3, 3.3]]        # 0.10.0: y 3.55
    assert routes["hold_req"]["label_at"] == [1.6475, 4.0505]                                        # 0.10.0: 3.6505
    assert _label_faults(TR.LONG, {}, "maze")[0] == []                                               # 0.10.0: bypass_data under hold_req
    assert _label_faults(TR.LONG, {}, "ports")[0] == [("data", "under", "tap")]                      # as 0.10.0: no way round with own ports


# ---------------------------------------------------------------- acceptance round 5: giving way never trades a warning for an error
@pytest.mark.parametrize("router", ROUTERS)
def test_giving_way_never_puts_a_label_on_a_block(tmp_path, router):
    """`seven_gated` (7 blocks, 7 outside boxes, 18 edges): it passed `check` with three labels under a wire before the give-way
    step, and failed after it with a label ON a block (D011 error) and two labels overlapping. A route is only replaced when no
    label ends on a block or on another label because of it."""
    text = yaml.safe_dump(json.loads((SMALL_PAGES / "seven_gated.json").read_text()))
    spec, doc = tmp_path / "d.yaml", tmp_path / "d.vsdx"
    spec.write_text(text)
    r = cli("block", "build", "--doc", str(doc), "--spec", str(spec), "--page", "1", "--router", router)
    assert r.returncode == 0 and "check: FAIL" not in r.stdout and " error x" not in r.stdout, r.stdout[-700:]
    assert "lies on block" not in r.stdout and "overlap" not in r.stdout
    bad, _ = _label_faults(text, {}, router)
    assert [x for x in bad if x[1] == "overlaps"] == []
