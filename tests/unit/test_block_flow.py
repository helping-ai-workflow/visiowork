"""Small block diagrams in `layout: flow`: positions from the wiring, neighbours level with their peers, stored routes."""
import subprocess
import sys

import pytest
import yaml

from visiowork import audit as audit_mod
from visiowork import textw
from visiowork.block import build as B
from visiowork.block import edit as E
from visiowork.block import flow as F
from visiowork.block import layout as L
from visiowork.block import route as R
from visiowork.block import spec as S
from visiowork.lint import runner
from visiowork.sim import FakeVisio
from visiowork.vsdx.read import read

# two data inputs merge into one stage, a control block talks to it, three blocks report to a safety collector
FLOW = """
kind: small
title: pipe_core
show_id: blocks
blocks:
  - {id: HWP_3, name: alarm_hub, role: safety, gated: "SAFE_EN=1"}
  - {id: HWP_0, name: xfer_a, note: (first input), role: datapath}
  - {id: HWP_1, name: xfer_a, note: (second input), role: datapath}
  - {id: HWP_2, name: pulse_a, note: (merge stage), role: datapath}
  - {id: HWP_4, name: check_unit, note: (handshake), role: control}
  - {id: HWP_5, name: pulse_b, note: (output stage), role: datapath}
outside:
  - {id: src_a, name: xfer_b, role: neighbour, side: upstream}
  - {id: src_b, name: check_peer, role: neighbour, side: upstream}
  - {id: peer, name: line_in, role: neighbour, side: topleft}
  - {id: clk_rst, name: clk/rst, role: service, side: topleft}
  - {id: sink, name: line_io, role: neighbour, side: downstream}
  - {id: safety, name: SAFETY, role: service, side: service}
edges:
  - {from: src_a, to: HWP_0, label: data_a, bus: true}
  - {from: src_b, to: HWP_1, label: data_b, bus: true}
  - {from: HWP_0, to: HWP_2, label: data, bus: true}
  - {from: HWP_1, to: HWP_2, label: data, bus: true}
  - {from: HWP_2, to: HWP_5, label: data, bus: true}
  - {from: HWP_5, to: sink, label: line, bus: true}
  - {from: peer, to: HWP_4, label: req, kind: control}
  - {from: HWP_4, to: HWP_2, label: grant, kind: control}
  - {from: HWP_0, to: HWP_3, label: fault, kind: control}
  - {from: HWP_2, to: HWP_3, label: fault, kind: control}
  - {from: HWP_5, to: HWP_3, label: fault, kind: control}
  - {from: clk_rst, to: frame, label: clk, kind: control}
  - {from: frame, to: safety, label: fault_status, bus: true}
"""


def sp(text=FLOW, **upd):
    d = yaml.safe_load(text)
    d.update(upd)
    s = S.from_dict(d)
    S.validate(s)
    return s


def drawn(s):
    v = FakeVisio()
    v.apply(B.block_ops(s, link_pages=set()), 1)
    return v


def errors(v):
    rep = runner.run(v.doc, audit_mod.default_rules("block"), runner.LintCtx(kind="block", page_names={p.name for p in v.doc.pages}))
    return [(x.rule, x.message) for x in rep.violations if x.severity == "error"]


def by_id(pg, bid):
    return next(s for s in pg.shapes.values() if not s.one_d and s.data.get("BkId") == bid)


def cli(*args):
    return subprocess.run([sys.executable, "-m", "visiowork", *args], capture_output=True, text=True)


def test_no_cell_means_flow():
    assert sp().layout == "flow"
    d = yaml.safe_load(FLOW)
    d["blocks"][0]["cell"] = [0, 0]
    with pytest.raises(S.SpecError, match="missing 'cell'"):           # some with, some without: neither layout
        S.validate(S.from_dict(d))
    with pytest.raises(S.SpecError, match="leave 'cell' out"):
        S.validate(S.from_dict({**d, "layout": "flow"}))
    with pytest.raises(S.SpecError, match="'layout: flow' is small only"):
        S.validate(S.from_dict({"kind": "large", "layout": "flow", "containers": [{"id": "core"}],
                                "blocks": [{"id": "a", "role": "datapath", "parent": "core"}]}))


def test_cells_come_from_the_wiring():
    c = F.auto_cells(sp())
    main = c["HWP_0"][0]
    assert c["HWP_0"][0] == c["HWP_2"][0] == c["HWP_5"][0] == main                 # the longest data chain: one row
    assert c["HWP_0"][1] < c["HWP_2"][1] < c["HWP_5"][1]                            # in the order of the data edges
    assert c["HWP_1"] == (main + 1, c["HWP_0"][1])                                  # the parallel input: right under, same column
    assert c["HWP_4"][0] < main and c["HWP_4"][1] == c["HWP_2"][1]                  # control: above the block it talks to
    assert c["HWP_3"][0] == max(r for r, _ in c.values()) and c["HWP_3"][0] > c["HWP_1"][0]       # the collector: alone on the bottom row
    assert len(set(c.values())) == len(c)


def test_a_data_cycle_does_not_break_the_layering():
    d = yaml.safe_load(FLOW)
    d["edges"].append({"from": "HWP_5", "to": "HWP_0", "label": "feedback", "bus": True})
    c = F.auto_cells(S.from_dict(d))
    assert c["HWP_0"][1] < c["HWP_2"][1] < c["HWP_5"][1]


def test_an_outside_box_stands_level_with_its_peer():
    s = sp()
    lay = L.place(s)
    cy = lambda i: round(lay.rect[i][1] + lay.rect[i][3] / 2, 4)        # noqa: E731
    assert cy("src_a") == cy("HWP_0") and cy("src_b") == cy("HWP_1") and cy("sink") == cy("HWP_5") and cy("peer") == cy("HWP_4")
    fx, fy, fw, fh = lay.rect["frame"]
    assert all(lay.rect[i][0] + lay.rect[i][2] < fx for i in ("src_a", "src_b", "peer", "clk_rst"))
    assert all(lay.rect[i][0] > fx + fw for i in ("sink", "safety"))
    boxes = [lay.rect[o.id] for o in s.outside]
    assert not any(a is not b and a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]
                   for a in boxes for b in boxes)
    for blk in s.blocks:                                                 # no text wraps
        assert lay.rect[blk.id][2] >= textw.text_w("\n".join([blk.id, blk.name, blk.note]), 8)


def test_flow_build_audits_clean_with_straight_main_path():
    s = sp()
    v = drawn(s)
    assert errors(v) == []
    pg = v.doc.pages[0]
    assert by_id(pg, "frame").data["BkLayout"] == "flow" and "BkGrid" not in by_id(pg, "frame").data
    assert by_id(pg, "src_a").text == "xfer_b" and by_id(pg, "HWP_0").text.split("\n")[0] == "HWP_0"       # show_id: blocks
    ops = B.block_ops(s, link_pages=set()).ops
    routes = [o for o in ops if o["kind"] == "route"]
    assert len(routes) == len(s.edges)                                   # every edge, the frame's own included
    lay = L.place(s)
    rects = [lay.rect[x.id] for x in list(s.blocks) + list(s.outside)]
    for e, r in zip(s.edges, routes):
        pts = [tuple(p) for p in r["points"]]
        assert all(a[0] == b[0] or a[1] == b[1] for a, b in zip(pts, pts[1:])), e.label
        assert not any(R._seg_hits(a, b, (x + 0.02, y + 0.02, w - 0.04, h - 0.04)) for a, b in zip(pts, pts[1:]) for x, y, w, h in rects), e.label
    by = {(e.src, e.dst): r["points"] for e, r in zip(s.edges, routes)}
    for k in (("src_a", "HWP_0"), ("HWP_0", "HWP_2"), ("HWP_2", "HWP_5"), ("HWP_5", "sink"), ("src_b", "HWP_1"), ("peer", "HWP_4")):
        assert len(by[k]) == 2 and by[k][0][1] == by[k][1][1], k          # one straight horizontal piece
    assert len(by[("clk_rst", "frame")]) == 2 and by[("clk_rst", "frame")][1][0] == lay.rect["frame"][0]      # ends on the frame's edge
    with pytest.raises(S.SpecError, match="layout: lanes"):               # the edit commands know the grid only
        E.Edit(pg)


def test_a_gate_tag_sits_on_top_of_a_text_fit_block():
    s = sp()
    lay = L.place(s)
    blk = next(b for b in s.blocks if b.gated)
    x, y, w, h = lay.rect[blk.id]
    gx, gy, gw, gh = B.gate_rect(s, blk, lay.rect[blk.id])
    assert gy >= y + h and gx + gw == pytest.approx(x + w)                # above the box: never over its text


def test_flow_file_passes_check_and_keeps_its_routes(tmp_path):
    spec, doc = tmp_path / "flow.yaml", tmp_path / "flow.vsdx"
    spec.write_text(FLOW)
    r = cli("block", "build", "--doc", str(doc), "--spec", str(spec), "--page", "1")
    assert r.returncode == 0, r.stdout[-800:] + r.stderr[-800:]
    assert "check: PASS" in r.stdout and "B005" not in r.stdout and "B014" not in r.stdout and "D004" not in r.stdout
    wires = [s for s in read(str(doc)).pages[0].shapes.values() if s.one_d and s.data.get("BkEdge")]
    assert len(wires) == 13 and all(s.verts and len(s.verts) >= 2 for s in wires)


def test_a_spec_with_cells_still_builds_on_the_grid():
    d = yaml.safe_load(FLOW)
    for i, b in enumerate(d["blocks"]):
        b["cell"] = [1 if i else 0, i]
    s = S.from_dict(d)
    S.validate(s)
    assert s.layout == "grid" and not B.fixed_routes(s)
    assert "BkGrid" in by_id(drawn(s).doc.pages[0], "frame").data
