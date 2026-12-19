"""The routers behind `routes: fixed`: `maze` (ports chosen edge by edge), `ports` (every edge its own port, spread along the
side, in an order that makes no crossing) and `elk` (the same, the order taken from elkjs when Node and elkjs are there)."""
import os
import subprocess
import sys

import pytest
import yaml

from visiowork.block import build as B
from visiowork.block import elk as K
from visiowork.block import layout as L
from visiowork.block import ports as P
from visiowork.block import route as R
from visiowork.block import spec as S

from test_block_flow import FLOW
from test_block_lanes import LANES

# one long row: a bypass from the first block to the last (a route longer than 6 in), a tap half way, a feedback
LONG = """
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
blocks:
  - {id: s0, name: xfer_a, role: datapath, parent: core, lane: main, cell: [0, 0]}
  - {id: s1, name: pulse_a, role: datapath, parent: core, lane: main, cell: [0, 1]}
  - {id: s2, name: check_unit, role: datapath, parent: core, lane: main, cell: [0, 2]}
  - {id: s3, name: pulse_b, role: datapath, parent: core, lane: main, cell: [0, 3]}
  - {id: s4, name: xfer_b, role: datapath, parent: core, lane: main, cell: [0, 4]}
  - {id: s5, name: alarm_hub, role: datapath, parent: core, lane: main, cell: [0, 5]}
  - {id: c0, name: regs_core, role: control, parent: core, lane: ctl, cell: [0, 2]}
edges:
  - {from: s0, to: s1, label: data, bus: true}
  - {from: s1, to: s2, label: data, bus: true}
  - {from: s2, to: s3, label: data, bus: true}
  - {from: s3, to: s4, label: data, bus: true}
  - {from: s4, to: s5, label: data, bus: true}
  - {from: s0, to: s5, label: bypass_data, bus: true}
  - {from: s0, to: s3, label: tap}
  - {from: s5, to: s0, label: hold_req, kind: control}
  - {from: c0, to: s2, label: cfg, kind: control}
  - {from: c0, to: s5, label: mode, kind: control}
  - {from: s1, to: s5, label: flag, kind: control}
"""

SPECS = {"flow": FLOW, "lanes": LANES, "long": LONG}
needs_elk = pytest.mark.skipif(not K.available(), reason="Node.js / elkjs not installed (npm install in the plugin directory)")
ENGINES = ["ports", pytest.param("elk", marks=needs_elk)]
NO_NODE = os.path.join(os.sep, "nonexistent", "node")


def sp(text, **upd):
    d = yaml.safe_load(text)
    d.update(upd)
    s = S.from_dict(d)
    S.validate(s)
    return s


def built(name, router):
    """spec, layout, [(edge, route points, label centre, label width)] of one fixture drawn by one router."""
    s = sp(SPECS[name])
    ops = B.block_ops(s, link_pages=set(), router=router)
    assert ops.router == router
    routes = [o for o in ops.ops if o["kind"] == "route"]
    assert len(routes) == len(s.edges)
    return s, L.place(s), [(e, [tuple(p) for p in o["points"]], tuple(o["label_at"]), o["label_w"]) for e, o in zip(s.edges, routes)]


def side_of(rect, p):
    x, y, w, h = rect
    if abs(p[0] - x) < 1e-6 and y <= p[1] <= y + h:
        return "W", p[1]
    if abs(p[0] - x - w) < 1e-6 and y <= p[1] <= y + h:
        return "E", p[1]
    if abs(p[1] - y) < 1e-6 and x <= p[0] <= x + w:
        return "S", p[0]
    if abs(p[1] - y - h) < 1e-6 and x <= p[0] <= x + w:
        return "N", p[0]
    raise AssertionError(f"{p} is not on the outline of {rect}")


def by_side(s, lay, rows):
    """(box id, side) -> [(position along the side, edge index)] for every route end that sits on a box."""
    boxes = {x.id for x in list(s.blocks) + list(s.outside)}
    out: dict = {}
    for i, (e, pts, _, _) in enumerate(rows):
        for bid, p in ((e.src, pts[0]), (e.dst, pts[-1])):
            if bid in boxes:
                side, at = side_of(lay.rect[bid], p)
                out.setdefault((bid, side), []).append((at, i))
    return out


def crossings(p, q) -> int:
    """Proper crossings of two orthogonal routes (a horizontal piece of one through a vertical piece of the other)."""
    n = 0
    for a, b in zip(p, p[1:]):
        for c, d in zip(q, q[1:]):
            for (h0, h1), (v0, v1) in (((a, b), (c, d)), ((c, d), (a, b))):
                if abs(h0[1] - h1[1]) < 1e-9 and abs(v0[0] - v1[0]) < 1e-9 and abs(h0[0] - h1[0]) > 1e-9 and abs(v0[1] - v1[1]) > 1e-9:
                    if min(h0[0], h1[0]) + 1e-6 < v0[0] < max(h0[0], h1[0]) - 1e-6 and min(v0[1], v1[1]) + 1e-6 < h0[1] < max(v0[1], v1[1]) - 1e-6:
                        n += 1
    return n


def box_to_route(box, pts) -> float:
    """Smallest distance between a rectangle (x, y, w, h) and an orthogonal route."""
    x0, y0, x1, y1 = box[0], box[1], box[0] + box[2], box[1] + box[3]
    best = 1e9
    for a, b in zip(pts, pts[1:]):
        sx0, sx1, sy0, sy1 = min(a[0], b[0]), max(a[0], b[0]), min(a[1], b[1]), max(a[1], b[1])
        dx = max(sx0 - x1, x0 - sx1, 0.0)
        dy = max(sy0 - y1, y0 - sy1, 0.0)
        best = min(best, (dx * dx + dy * dy) ** 0.5)
    return best


def label_box(at, w, h=0.14):
    return (at[0] - w / 2, at[1] - h / 2, w, h)


# ---------------------------------------------------------------- ports (item 4)
@pytest.mark.parametrize("router", ENGINES)
@pytest.mark.parametrize("name", list(SPECS))
def test_every_edge_has_its_own_port_and_ports_keep_their_distance(name, router):
    s, lay, rows = built(name, router)
    sides = by_side(s, lay, rows)
    assert any(len(v) > 1 for v in sides.values())                     # the fixture does put several edges on one side
    for key, ends in sides.items():
        at = sorted(a for a, _ in ends)
        assert all(b - a >= 0.1 - 1e-6 for a, b in zip(at, at[1:])), (key, at)


@pytest.mark.parametrize("router", ENGINES)
@pytest.mark.parametrize("name", list(SPECS))
def test_the_order_of_the_ports_on_a_side_makes_no_crossing(name, router):
    s, lay, rows = built(name, router)
    for key, ends in by_side(s, lay, rows).items():
        for k, (_, i) in enumerate(ends):
            for _, j in ends[k + 1:]:
                assert crossings(rows[i][1], rows[j][1]) == 0, (key, rows[i][0].label, rows[j][0].label)


def test_the_maze_router_does_bunch_edges_on_one_spot():
    """What the port routers are for: the edge-by-edge search lets two edges end 0.05 in apart."""
    s, lay, rows = built("long", "maze")
    gaps = [b - a for ends in by_side(s, lay, rows).values() for a, b in zip(sorted(x for x, _ in ends), sorted(x for x, _ in ends)[1:])]
    assert min(gaps) < 0.1 - 1e-6


# ---------------------------------------------------------------- routes
@pytest.mark.parametrize("router", ["maze"] + ENGINES)
@pytest.mark.parametrize("name", list(SPECS))
def test_routes_are_orthogonal_end_on_their_boxes_and_enter_no_block(name, router):
    s, lay, rows = built(name, router)
    rects = {x.id: lay.rect[x.id] for x in list(s.blocks) + list(s.outside)}
    for e, pts, _, _ in rows:
        assert all((a[0] == b[0]) != (a[1] == b[1]) for a, b in zip(pts, pts[1:])), e.label
        for bid, (x, y, w, h) in rects.items():
            assert not any(R._seg_hits(a, b, (x + 0.02, y + 0.02, w - 0.04, h - 0.04)) for a, b in zip(pts, pts[1:])), (e.label, bid)
        for bid, p in ((e.src, pts[0]), (e.dst, pts[-1])):
            if bid in rects:
                side_of(rects[bid], p)


@pytest.mark.parametrize("router", ENGINES)
def test_the_data_path_stays_one_straight_line(router):
    _, _, rows = built("flow", router)
    by = {(e.src, e.dst): pts for e, pts, _, _ in rows}
    for k in (("src_a", "HWP_0"), ("HWP_0", "HWP_2"), ("HWP_2", "HWP_5"), ("HWP_5", "sink"), ("src_b", "HWP_1"), ("peer", "HWP_4")):
        assert len(by[k]) == 2 and by[k][0][1] == by[k][1][1], k
    _, _, rows = built("lanes", router)
    for e, pts, _, _ in rows:
        if e.label in ("64", "data", "line"):
            assert len(pts) == 2 and pts[0][1] == pts[1][1], e.label
        if e.label == "stop_req":
            assert len(pts) == 2 and pts[0][0] == pts[1][0]
    _, _, rows = built("long", router)
    assert all(len(pts) == 2 for e, pts, _, _ in rows if e.label == "data")


@pytest.mark.parametrize("router", ENGINES)
@pytest.mark.parametrize("name", ["flow", "lanes"])
def test_a_route_that_crosses_a_frame_or_container_has_a_point_on_its_outline(name, router):
    s = sp(SPECS[name])
    ops = B.block_ops(s, link_pages=set(), router=router).ops
    lay = L.place(s)
    drops = {o["data"]["BkId"]: f"r{n + 1}" for n, o in enumerate(ops) if o["kind"] == "drop" and o["data"].get("BkKind") in ("frame", "container")}
    cps = [(bid, o) for bid, ref in drops.items() for o in ops if o["kind"] == "cp_add" and o["shape"] == ref and o["name"].startswith("x")]
    routes = [[tuple(p) for p in o["points"]] for o in ops if o["kind"] == "route"]
    crossed = 0
    for bid in drops:
        x, y, w, h = lay.rect[bid]
        for i, pts in enumerate(routes):
            for a, b in zip(pts, pts[1:]):
                for ex in (x, x + w):
                    if a[1] == b[1] and y < a[1] < y + h and min(a[0], b[0]) < ex < max(a[0], b[0]):
                        crossed += 1
                        assert any(c == bid and o["name"].startswith(f"x{i}_") and abs(x + o["fx"] * w - ex) < 1e-4 and abs(y + o["fy"] * h - a[1]) < 1e-4
                                   for c, o in cps), (bid, i)
                for ey in (y, y + h):
                    if a[0] == b[0] and x < a[0] < x + w and min(a[1], b[1]) < ey < max(a[1], b[1]):
                        crossed += 1
                        assert any(c == bid and o["name"].startswith(f"x{i}_") and abs(x + o["fx"] * w - a[0]) < 1e-4 and abs(y + o["fy"] * h - ey) < 1e-4
                                   for c, o in cps), (bid, i)
    assert crossed and crossed == len(cps)


# ---------------------------------------------------------------- labels (item 3)
@pytest.mark.parametrize("router", ["maze"] + ENGINES)
@pytest.mark.parametrize("name", list(SPECS))
def test_a_label_sits_beside_its_own_wire(name, router):
    _, _, rows = built(name, router)
    for e, pts, at, w in rows:
        assert box_to_route(label_box(at, w - 0.1), pts) <= 0.3, e.label


@pytest.mark.parametrize("router", ["maze"] + ENGINES)
def test_a_long_route_carries_its_label_at_the_sink_end(router):
    _, _, rows = built("long", router)
    long = [(e, pts, at, w) for e, pts, at, w in rows if R.route_len(pts) > 6.0]
    assert {e.label for e, _, _, _ in long} >= {"bypass_data", "hold_req"}
    for e, pts, at, w in long:
        x, y, bw, bh = label_box(at, w - 0.1)
        hx, hy = pts[-1]
        far = max(((cx - hx) ** 2 + (cy - hy) ** 2) ** 0.5 for cx in (x, x + bw) for cy in (y, y + bh))
        assert far <= 1.5, (e.label, far)


def test_a_short_route_keeps_its_label_on_its_longest_piece():
    pts = [(1.0, 1.0), (3.0, 1.0)]
    assert R.label_spot(pts, 0.4, 0.14, [], [])[0] == 2.0
    pts = [(1.0, 1.0), (9.0, 1.0)]
    at = R.label_spot(pts, 0.4, 0.14, [], [])
    assert 9.0 - at[0] <= 1.5 and abs(at[1] - 1.0) <= 0.3


# ---------------------------------------------------------------- the port stage on its own
def test_ports_are_spread_evenly_and_a_facing_pair_shares_one_height():
    blocks = {"a": (1.0, 3.0, 1.0, 1.0), "b": (3.0, 3.0, 1.0, 1.0), "c": (3.0, 5.0, 1.0, 0.6), "d": (3.0, 1.0, 1.0, 0.6)}
    edges = [(0, "a", "b", True), (1, "a", "c", True), (2, "a", "d", True), (3, "a", "b", False)]
    out = P.route_ports((6.0, 7.0), blocks, edges)
    ys = {k: pts[0][1] for k, pts in out.items()}
    assert len(out[0]) == 2 and ys[0] == 3.5                                # the straight hop: through the middle of the side
    assert len(out[3]) == 2                                                 # its twin: straight as well, beside it
    assert ys[1] > ys[0] > ys[2] and ys[1] > ys[3]                          # up goes out above it, down below
    assert len({ys[k] for k in ys}) == 4 and min(abs(ys[i] - ys[j]) for i in ys for j in ys if i < j) >= 0.1 - 1e-9
    ends = sorted(pts[-1][1] for k, pts in out.items() if k in (0, 3))      # two edges into one side of b: two ports
    assert ends[1] - ends[0] >= 0.1 - 1e-9


def test_an_order_from_outside_is_followed():
    blocks = {"a": (1.0, 1.0, 1.0, 1.0), "b": (4.0, 2.5, 1.0, 0.6), "c": (4.0, -0.5, 1.0, 0.6)}
    edges = [(0, "a", "b", True), (1, "a", "c", True)]
    plain = P.assign(blocks, edges)
    assert plain[(0, "a")][1] > plain[(1, "a")][1]                           # the edge that goes up leaves above the other
    turned = P.assign(blocks, edges, rank={(0, "a"): 0.0, (1, "a"): 1.0})    # a rank (ascending along the side) overrides it
    assert turned[(0, "a")][1] < turned[(1, "a")][1]


def test_a_crowded_side_still_gives_every_edge_a_port():
    blocks = {"a": (1.0, 1.0, 1.0, 0.4), **{f"t{i}": (3.0 + 1.5 * (i % 2), 0.2 + 0.9 * i, 1.0, 0.5) for i in range(6)}}
    edges = [(i, "a", f"t{i}", True) for i in range(6)]
    cells = P.assign(blocks, edges)
    at = [cells[(i, "a")] for i in range(6)]
    right = sorted(y for x, y in at if x == 2.0)
    assert 2 <= len(right) <= 3 and all(b - a >= 0.1 - 1e-9 for a, b in zip(right, right[1:]))      # what a 0.4 in side holds 0.1 in apart
    assert len(set(at)) == 6 and all(y in (1.0, 1.4) for x, y in at if x != 2.0)                   # the others: on the top / bottom side
    for y in (1.0, 1.4):
        xs = sorted(x for x, yy in at if yy == y and x != 2.0)
        assert all(b - a >= 0.1 - 1e-9 for a, b in zip(xs, xs[1:]))


# ---------------------------------------------------------------- choosing the router
def test_router_key_is_checked():
    with pytest.raises(S.SpecError, match="router must be"):
        sp(LANES, router="fast")
    with pytest.raises(S.SpecError, match="router needs routes: fixed"):
        sp(LANES, routes="visio", router="maze")
    assert sp(LANES).router == "" and sp(FLOW, router="maze").router == "maze"


def test_without_node_the_maze_router_draws_the_page(monkeypatch):
    monkeypatch.setenv("VISIOWORK_NODE", NO_NODE)
    assert not K.available()
    s = sp(LANES)
    assert B.route_engine(s) == "maze"
    auto = B.block_ops(s, link_pages=set())
    assert auto.router == "maze"
    assert auto.ops == B.block_ops(s, link_pages=set(), router="maze").ops
    assert B.block_ops(sp(LANES, router="ports"), link_pages=set()).router == "ports"       # needs no Node
    with pytest.raises(S.SpecError, match="Node"):                                          # asked for by name: say what is missing
        B.block_ops(sp(LANES, router="elk"), link_pages=set())


def test_a_failing_elk_run_falls_back(monkeypatch):
    def boom(*a, **k):
        raise K.ElkError("no result")
    monkeypatch.setattr(K, "available", lambda: True)
    monkeypatch.setattr(K, "rank", boom)
    assert B.block_ops(sp(LANES), link_pages=set()).router == "maze"
    with pytest.raises(S.SpecError, match="no result"):
        B.block_ops(sp(LANES), link_pages=set(), router="elk")


def test_the_command_line_wins_over_the_spec():
    s = sp(LANES, router="maze")
    assert B.block_ops(s, link_pages=set(), router="ports").router == "ports"
    assert B.block_ops(s, link_pages=set()).router == "maze"
    assert B.block_ops(sp(LANES), link_pages=set(), routed=False).router == ""              # Visio routes: no router at all


@needs_elk
def test_with_node_and_elkjs_the_elk_router_is_the_default():
    s = sp(LANES)
    assert B.route_engine(s) == "elk" and B.block_ops(s, link_pages=set()).router == "elk"


@needs_elk
def test_elk_keeps_the_rows_and_names_a_side_and_a_rank_for_every_end():
    blocks = {"a": (1.0, 1.0, 1.0, 1.0), "b": (4.0, 2.5, 1.0, 0.6), "c": (4.0, -0.5 + 1.0, 1.0, 0.6)}
    rank = K.rank(blocks, [(0, "a", "b"), (1, "a", "c"), (2, "c", "a")])
    assert set(rank) == {(k, n) for k, a, z in ((0, "a", "b"), (1, "a", "c"), (2, "c", "a")) for n in (a, z)}
    assert rank[(0, "a")] > rank[(1, "a")]                                    # ascending = up the side: b is above c


@needs_elk
@pytest.mark.parametrize("name", list(SPECS))
def test_elk_keeps_every_row_but_not_the_columns(name):
    """Why only ELK's port order is used: with our positions as its input it still moves the boxes sideways."""
    s = sp(SPECS[name])
    lay = L.place(s)
    blocks = {x.id: lay.rect[x.id] for x in list(s.blocks) + list(s.outside)}
    edges = [(i, e.src, e.dst) for i, e in enumerate(s.edges) if e.src in blocks and e.dst in blocks]
    m = K.moved(blocks, edges)
    assert m["dy"] < 0.01 and m["dx"] > 0.3


# ---------------------------------------------------------------- the written file
def cli(*args, env=None):
    return subprocess.run([sys.executable, "-m", "visiowork", *args], capture_output=True, text=True, env={**os.environ, **(env or {})})


@pytest.mark.parametrize("router", ["maze"] + ENGINES)
@pytest.mark.parametrize("name", list(SPECS))
def test_every_router_writes_a_page_that_passes_check(tmp_path, name, router):
    spec, doc = tmp_path / "d.yaml", tmp_path / "d.vsdx"
    spec.write_text(SPECS[name])
    r = cli("block", "build", "--doc", str(doc), "--spec", str(spec), "--page", "1", "--router", router)
    assert r.returncode == 0, r.stdout[-800:] + r.stderr[-800:]
    assert "check: PASS" in r.stdout and f"router: {router}" in r.stdout
    assert "check: PASS" in cli("check", "--doc", str(doc)).stdout


def test_the_command_line_falls_back_without_node(tmp_path):
    spec, doc = tmp_path / "d.yaml", tmp_path / "d.vsdx"
    spec.write_text(LANES)
    r = cli("block", "build", "--doc", str(doc), "--spec", str(spec), "--page", "1", env={"VISIOWORK_NODE": NO_NODE})
    assert r.returncode == 0 and "check: PASS" in r.stdout and "router: maze" in r.stdout
    r = cli("block", "build", "--doc", str(tmp_path / "e.vsdx"), "--spec", str(spec), "--page", "1", "--router", "elk", env={"VISIOWORK_NODE": NO_NODE})
    assert r.returncode == 2 and "Node" in r.stderr
