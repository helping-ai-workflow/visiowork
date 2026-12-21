"""A wire that gives way to a label (block build, 0.11.0) never makes the picture worse: review 2 of the ports / boundaries PR.

Every page here is made up. A page is built twice, with the give-way step and without it (build.GIVE_WAY), and the two pictures
are measured by visiowork.block.judge, the helper the builder itself accepts a re-route with and whose predicates `check` reports
with. `judge.worse(on, off)` names every way the first is worse than the second."""
import json
import pathlib

import pytest
import yaml

from visiowork.block import build as B
from visiowork.block import judge as J
from visiowork.block import spec as S

import test_block_ports as TP
import test_block_router as TR

ROOT = pathlib.Path(__file__).resolve().parents[2]
PAGES = ROOT / "tests" / "fixtures" / "block_give_way"
ROUTERS = ["ports", "maze"]

LANES_HEAD = """
kind: large
title: chip_top
layout: lanes
show_id: false
show_control: true
containers: [{id: k0, name: xfer_a, cell: [0, 0]}, {id: k1, name: xfer_b, cell: [0, 1]}]
"""

# R1: three control edges, two of them an antiparallel pair inside xfer_b
OWN_CONTAINER = LANES_HEAD + """
lanes: [{id: l0}, {id: l1}]
blocks:
  - {id: b3, name: check_unit, role: control, parent: k0, lane: l1, cell: [0, 2]}
  - {id: b4, name: line_io, role: control, parent: k1, lane: l0, cell: [0, 0]}
  - {id: b5, name: alarm_hub, role: datapath, parent: k1, lane: l1, cell: [0, 0]}
  - {id: b6, name: line_io, role: datapath, parent: k1, lane: l1, cell: [1, 0]}
edges:
  - {from: b3, to: b5, label: force_idle_request, kind: control}
  - {from: b4, to: b6, label: data, kind: control}
  - {from: b6, to: b4, label: path_is_idle, kind: control}
"""

# R1, a page that passes `check`: the same with xfer_a filled
OWN_CONTAINER_FULL = LANES_HEAD + """
lanes: [{id: l0}, {id: l1}]
blocks:
  - {id: b0, name: pulse_a, role: control, parent: k0, lane: l0, cell: [0, 0]}
  - {id: b1, name: pipe_mux, role: control, parent: k0, lane: l1, cell: [0, 0]}
  - {id: b2, name: line_io, role: datapath, parent: k0, lane: l1, cell: [0, 1]}
  - {id: b3, name: check_unit, role: control, parent: k0, lane: l1, cell: [0, 2]}
  - {id: b4, name: line_io, role: control, parent: k1, lane: l0, cell: [0, 0]}
  - {id: b5, name: alarm_hub, role: datapath, parent: k1, lane: l1, cell: [0, 0]}
  - {id: b6, name: line_io, role: datapath, parent: k1, lane: l1, cell: [1, 0]}
edges:
  - {from: b3, to: b5, label: force_idle_request, kind: control}
  - {from: b4, to: b6, label: data, kind: control}
  - {from: b6, to: b4, label: path_is_idle, kind: control}
  - {from: b1, to: b2, label: data, bus: true}
  - {from: b2, to: b3, label: data, bus: true}
  - {from: b1, to: b6, label: path_is_idle, kind: control}
  - {from: b6, to: b1, label: req, kind: control}
"""

# R2: an antiparallel pair across two lanes, a third control edge beside it
LONG_WAY = LANES_HEAD + """
lanes: [{id: l0}, {id: l1}, {id: l2}]
blocks:
  - {id: b4, name: idle_src, role: control, parent: k0, lane: l1, cell: [0, 1]}
  - {id: b5, name: xfer_a, role: control, parent: k0, lane: l1, cell: [1, 0]}
  - {id: b6, name: pipe_mux, role: datapath, parent: k0, lane: l1, cell: [1, 1]}
  - {id: b7, name: alarm_hub, role: control, parent: k0, lane: l2, cell: [0, 0]}
edges:
  - {from: b5, to: b6, label: data, bus: true}
  - {from: b4, to: b7, label: tick, kind: control}
  - {from: b7, to: b4, label: done_ack, kind: control}
  - {from: b5, to: b4, label: data, kind: control}
"""

# R3: a dense small page with two gated blocks (their condition notes stand on top of them)
GATE_NOTES = """
kind: small
title: pipe_core
show_id: false
layout: flow
blocks:
  - {id: u0, name: regs_core, role: control}
  - {id: u1, name: pulse_b, role: control, gated: "OPT_EN=1"}
  - {id: u2, name: line_io, role: safety}
  - {id: u3, name: line_io, role: datapath, gated: "OPT_EN=1"}
  - {id: u4, name: pipe_core, role: control}
  - {id: u5, name: idle_src, role: safety}
  - {id: u6, name: pulse_b, role: safety}
  - {id: u7, name: pulse_a, role: safety}
  - {id: u8, name: xfer_a, role: control}
outside:
  - {id: e0, name: ext_0, role: service, side: topleft}
  - {id: e1, name: ext_1, role: service, side: topleft}
  - {id: e2, name: ext_2, role: neighbour, side: upstream}
  - {id: e3, name: ext_3, role: service, side: service}
edges:
  - {from: u0, to: u1, label: hold_req, bus: true}
  - {from: u2, to: u3, label: cfg, bus: true}
  - {from: u3, to: u4, label: req, bus: true}
  - {from: u5, to: u6, label: select_path_mode, bus: true}
  - {from: u6, to: u7, label: fault, bus: true}
  - {from: u7, to: u8, label: path_is_idle, bus: true}
  - {from: u7, to: u1, label: hold_req, kind: control}
  - {from: u0, to: u7, label: st, kind: control}
  - {from: u7, to: u0, label: st, kind: control}
  - {from: u1, to: u7, label: req, kind: control}
  - {from: u0, to: u2, label: stop_req, kind: control}
  - {from: u5, to: u0, label: cfg, kind: control}
  - {from: u6, to: u5, label: st, kind: control}
  - {from: u1, to: u3, label: path_is_idle, kind: control}
  - {from: u3, to: u1, label: req, kind: control}
  - {from: u8, to: u1, label: stop_req, kind: control}
  - {from: u1, to: u8, label: cfg, kind: control}
  - {from: u1, to: u0, label: en, kind: control}
  - {from: u4, to: u3, label: hold_req, kind: control}
  - {from: u3, to: u8, label: ack, kind: control}
  - {from: u8, to: u3, label: fault, kind: control}
  - {from: e0, to: frame, label: tick, kind: control}
  - {from: e1, to: frame, label: force_idle_request, kind: control}
  - {from: e2, to: u7, label: force_idle_request, bus: true}
  - {from: frame, to: e3, label: cfg, kind: control}
"""


def spec(d):
    s = S.from_dict(json.loads(json.dumps(yaml.safe_load(d) if isinstance(d, str) else d)))
    S.validate(s)
    return s


_ROUTED: dict = {}
_PICTURES: dict = {}


@pytest.fixture(autouse=True)
def route_once(monkeypatch):
    """The router's own answer for a page does not depend on the give-way step: each page is routed once for all the builds of
    it here (with the step, without it, by the command line's own code), which is most of a dense page's build time."""
    for mod, name in ((B.P, "route_ports"), (B.R, "route_all")):
        def again(*a, _fn=getattr(mod, name), _name=name, **k):
            key = (_name, repr(a), repr(sorted(k.items())))
            if key not in _ROUTED:
                _ROUTED[key] = _fn(*a, **k)
            return {i: list(pts) for i, pts in _ROUTED[key].items()}
        monkeypatch.setattr(mod, name, again)


def pictures(d, router, monkeypatch) -> tuple:
    """(the page as built, the page built without the give-way step), both as judge sees them."""
    key = (d if isinstance(d, str) else json.dumps(d, sort_keys=True), router)
    if key not in _PICTURES:
        on = J.from_ops(B.block_ops(spec(d), link_pages=set(), router=router).ops)
        with monkeypatch.context() as m:
            m.setattr(B, "GIVE_WAY", False)
            off = J.from_ops(B.block_ops(spec(d), link_pages=set(), router=router).ops)
        _PICTURES[key] = (on, off)
    return _PICTURES[key]


def check_of(tmp_path, d, router, name="d") -> list:
    """The D011 / D004 findings `check` reports of the page the command line's own `block build` writes (in this process)."""
    import contextlib
    import io
    from visiowork import __main__ as main
    from visiowork import check as C
    sp, doc = tmp_path / f"{name}.yaml", tmp_path / f"{name}.vsdx"
    sp.write_text(d if isinstance(d, str) else yaml.safe_dump(d))
    with contextlib.redirect_stdout(io.StringIO()):
        main.main(["page", "add", "--doc", str(doc), "--name", "p"])
        assert main.main(["block", "build", "--doc", str(doc), "--spec", str(sp), "--page", "1", "--check", "warn", "--router", router]) in (0, 1)
    return [v for v in C.check(doc, pages=[1]).violations if v.severity in ("error", "warn")]


def changed(on, off) -> list:
    return [k for k in on.wires if list(on.wires[k]) != list(off.wires[k])]


# ---------------------------------------------------------------- R1: a wire stays in its container, a label on the page
@pytest.mark.parametrize("router", ROUTERS)
@pytest.mark.parametrize("page", [OWN_CONTAINER, OWN_CONTAINER_FULL], ids=["three edges", "full"])
def test_a_wire_that_gives_way_stays_in_its_container_and_its_label_on_the_page(page, router, monkeypatch):
    """Both ends of `data` / `path_is_idle` stand in xfer_b. Routed again round a label, `data` left xfer_b, ran round check_unit
    in xfer_a and came back (router ports); `path_is_idle` ran outside xfer_b's right edge with its label off the page (maze)."""
    on, off = pictures(page, router, monkeypatch)
    assert J.worse(on, off) == []
    for k in on.wires:
        home = J.home(off, k)
        assert home is None or not J.kept_in(off, k, home) or J.kept_in(on, k, home), (k, on.wires[k])
    for i in on.labels:                                # a label that is on the page (in a container) without the step stays there
        was = J.label_home(off, i)
        x, y, w, h = on.rect(i)
        assert was is None or (was[0] <= x and x + w <= was[0] + was[2] and was[1] <= y and y + h <= was[1] + was[3]), (on.labels[i], was)


def test_the_full_page_still_passes_check(tmp_path):
    for router in ROUTERS:
        assert [v.message for v in check_of(tmp_path, OWN_CONTAINER_FULL, router, router) if v.severity == "error"] == []


# ---------------------------------------------------------------- R2: no long way round, no more crossings
@pytest.mark.parametrize("router", ROUTERS)
@pytest.mark.parametrize("page", [LONG_WAY, GATE_NOTES, OWN_CONTAINER_FULL], ids=["lanes", "small", "full"])
def test_a_wire_that_gives_way_is_at_most_half_as_long_again_and_crosses_no_more(page, router, monkeypatch):
    """`done_ack` (router maze) was 3.1 in with 2 bends; routed again it was 5.9 in with 4 bends, round the far side of its
    lane. A way round is taken only up to 1.5 times and 1.5 in more than the router's route, and with no more wire crossings
    on the page."""
    on, off = pictures(page, router, monkeypatch)
    assert J.worse(on, off) == []
    for k in changed(on, off):
        a, b = J.route_len(on.wires[k]), J.route_len(off.wires[k])
        assert a <= b * 1.5 + 1e-6 and a <= b + 1.5 + 1e-6, (k, b, a)
        assert J.jogs(on.wires[k]) <= J.jogs(off.wires[k]), (k, on.wires[k])
    assert J.crossings(on) <= J.crossings(off)


# ---------------------------------------------------------------- R3: never a label warning traded for other warnings
@pytest.mark.parametrize("router", ROUTERS)
def test_giving_way_never_puts_a_wire_through_a_gate_note(tmp_path, router, monkeypatch):
    """`req` (router ports) gave way to a label and was drawn through the note [OPT_EN=1] of two gated blocks, with a 0.05 in
    jog: one D011 warning less, two D004 warnings more. `check` reports no wire through a text on this page, and no more
    warnings than without the step."""
    on, off = pictures(GATE_NOTES, router, monkeypatch)
    assert J.worse(on, off) == []
    assert J.measure(on)["d004"] <= J.measure(off)["d004"]
    assert J.check_counts(on)[1] <= J.check_counts(off)[1]
    found = check_of(tmp_path, GATE_NOTES, router)
    assert [v.message for v in found if v.severity == "error" or v.rule == "D004"] == []
    assert len(found) <= 1, [v.message for v in found]                             # as on main: one label warning at most


def test_an_end_leaves_its_side_only_where_no_way_on_that_side_removes_the_finding(monkeypatch):
    """The ways a wire is searched again, the one that changes least first: its two ends where they are, then an end on another
    spot of its side, last on another side. On GATE_NOTES (router ports) `req` does change sides (top of pulse_b -> its right
    side): none of the ways that keep the sides is acceptable. With those ways refused by hand nothing else changes, with the
    ways that leave the side refused the label stays under the wire."""
    on, off = pictures(GATE_NOTES, "ports", monkeypatch)
    moved = J.side_changes(on, off)
    assert {(k, was, now) for k, _, was, now in moved} == {(9, "N", "E"), (9, "S", "W")}
    real = B.R.Router.route

    def same_side_only(self, src, dst, data=True, a_port=None, z_port=None, a_side=None, z_side=None, *a, **k):
        free = (a_port is None and a_side is None) or (z_port is None and z_side is None)
        return [] if free and getattr(self, "again", False) else real(self, src, dst, data, a_port, z_port, a_side, z_side, *a, **k)
    made = B._again

    def again(*a, **k):
        r = made(*a, **k)
        r.again = True
        return r
    monkeypatch.setattr(B, "_again", again)
    monkeypatch.setattr(B.R.Router, "route", same_side_only)
    kept = J.from_ops(B.block_ops(spec(GATE_NOTES), link_pages=set(), router="ports").ops)
    assert J.side_changes(kept, off) == [] and kept.wires[9] == off.wires[9]
    assert len(J.measure(kept)["under"]) == len(J.measure(off)["under"]) == 1 and J.measure(on)["under"] == []


# ---------------------------------------------------------------- R4: a pin's wire is judged like an edge
def page_file(name) -> dict:
    return json.loads((PAGES / f"{name}.json").read_text())


@pytest.mark.parametrize("router", ROUTERS)
@pytest.mark.parametrize("name", ["pins_a", "pins_b"])
def test_a_pin_wire_that_gives_way_is_judged_like_an_edge(name, router, monkeypatch):
    """Two made-up lanes pages with boundary pins (found by a sweep of random pages). A pin's wire that ran through a label was
    routed again with its end on the block free and taken whenever it cleared the labels: it left its container, took a way
    more than twice as long, ran through a text, or ended 0.05 in from another wire's end on the block."""
    on, off = pictures(page_file(name), router, monkeypatch)
    assert J.worse(on, off) == []
    ends = J.ends(on)
    was = {(k, n): (bid, s, t) for k, n, bid, s, t in J.ends(off)}
    for k, n, bid, s, t in ends:
        if was.get((k, n)) == (bid, s, t):
            continue                                    # an end that moved: 0.1 in from every other end on its side
        near = [o for o in ends if o[0] != k and o[2:4] == (bid, s) and abs(o[4] - t) < 0.1 - 1e-6]
        assert not near, (k, bid, s, t, near)
    for k in changed(on, off):
        home = J.home(off, k)
        assert home is None or not J.kept_in(off, k, home) or J.kept_in(on, k, home), (k, on.wires[k])
        assert J.route_len(on.wires[k]) <= min(J.route_len(off.wires[k]) * 1.5, J.route_len(off.wires[k]) + 1.5) + 1e-6, k


# ---------------------------------------------------------------- R7: every page of the suite, the wire itself
def _fixture_pages() -> list:
    out = [(f"small/{p.stem}", json.loads(p.read_text())) for p in sorted((ROOT / "tests" / "fixtures" / "block_small_pages").glob("*.json"))]
    out += [(f"give_way/{p.stem}", json.loads(p.read_text())) for p in sorted(PAGES.glob("*.json"))]
    out += [("ports/lanes", yaml.safe_load(TP.PORT_LANES)), ("ports/flow", yaml.safe_load(TP.PORT_FLOW)), ("long", yaml.safe_load(TR.LONG)),
            ("vert", yaml.safe_load(TP.VERT)), ("vert/pins", {**yaml.safe_load(TP.VERT), "ports": TP.VERT_PINS}),
            ("vert/pins+cut", {**yaml.safe_load(TP.VERT), "ports": TP.VERT_PINS, "boundaries": TP.VERT_CUT})]
    for n, (_, pair, labels, data, ports) in enumerate(TP.ANTI_PAGES):
        d = yaml.safe_load(TP.ANTI)
        d["edges"] = (d["edges"] if data else []) + [{"from": pair[0], "to": pair[1], "label": labels[0], "kind": "control"},
                                                     {"from": pair[1], "to": pair[0], "label": labels[1], "kind": "control"}]
        out.append((f"anti/{n}", {**d, "ports": ports}))
    return out


FIXTURE_PAGES = _fixture_pages()


@pytest.mark.parametrize("router", ROUTERS)
@pytest.mark.parametrize("name,page", FIXTURE_PAGES, ids=[n for n, _ in FIXTURE_PAGES])
def test_giving_way_makes_no_page_of_the_suite_worse(name, page, router, monkeypatch):
    """Every made-up page the give-way tests use, both routers: nothing judge measures is worse than without the step (labels,
    what `check` reports, each re-routed wire's container, length, jogs, ends, the page's wire crossings), and every route is
    still orthogonal and enters no block."""
    on, off = pictures(page, router, monkeypatch)
    assert J.worse(on, off) == []
    assert J.check_counts(on)[0] <= J.check_counts(off)[0] and J.check_counts(on)[1] <= J.check_counts(off)[1]
    for k, pts in on.wires.items():
        assert all((a[0] == b[0]) != (a[1] == b[1]) for a, b in zip(pts, pts[1:])), (k, pts)
        for x, y, w, h in on.static.boxes.values():
            assert not any(J.seg_in(a, b, (x, y, x + w, y + h)) for a, b in zip(pts, pts[1:])), (k, pts)


def test_a_label_is_measured_at_its_real_text_height():
    """The label box of the give-way tests was 0.10 in high whatever the font; a 9 pt label is 0.18 in high in the builder
    (1.45 lines) and 0.15 in in `check` (1.2)."""
    pic = J.Picture(J.Static((10, 10), {}, {}, []), {0: [(1, 1), (3, 1)]}, {0: ("cfg", 9.0, (2.0, 1.2)), 1: ("cfg\nbus", 8.0, (2.0, 3.0))})
    assert pic.rect(0, "text")[3] == pytest.approx(9 * 1.45 / 72) and pic.rect(0)[3] == pytest.approx(0.18125)
    assert pic.rect(1, "text")[3] == pytest.approx(2 * 8 * 1.45 / 72)
    assert pic.rect(0)[2] == pytest.approx(pic.rect(0, "text")[2] + 0.1)
    x0, y0, x1, y1 = pic.box(0)
    assert y1 - y0 == pytest.approx(9 * 1.2 / 72)
    s = spec({**yaml.safe_load(TP.PORT_FLOW), "style": {"label_size": 9}})
    built = J.from_ops(B.block_ops(s, link_pages=set()).ops)
    assert {round(built.rect(i, "text")[3], 4) for i in built.labels} == {round(9 * 1.45 / 72, 4)}


# ---------------------------------------------------------------- the helper names every way a picture is worse
def _static():
    boxes = {"a": (1.0, 1.0, 1.0, 0.5), "b": (4.0, 1.0, 1.0, 0.5), "c": (4.0, 3.0, 1.0, 0.5)}
    return J.Static((8.0, 6.0), boxes, {"k": (0.5, 0.5, 5.0, 1.6), "top": (0.3, 0.3, 7.4, 5.4)}, [("xfer_a", (2.6, 1.55, 3.4, 1.75))])


def _pic(wires, labels=None):
    return J.Picture(_static(), wires, labels if labels is not None else {0: ("req", 8.0, (3.0, 1.35))})


STRAIGHT = {0: [(2.0, 1.25), (4.0, 1.25)], 1: [(4.5, 1.5), (4.5, 3.0)]}


@pytest.mark.parametrize("why,wires,labels", [
    ("leaves the container", {**STRAIGHT, 0: [(2.0, 1.25), (2.4, 1.25), (2.4, 2.4), (3.6, 2.4), (3.6, 1.25), (4.0, 1.25)]}, None),
    ("in long, was", {**STRAIGHT, 0: [(2.0, 1.25), (2.4, 1.25), (2.4, 2.0), (3.6, 2.0), (3.6, 1.25), (4.0, 1.25)]}, None),
    ("a piece shorter than", {**STRAIGHT, 0: [(2.0, 1.25), (3.0, 1.25), (3.0, 1.3), (4.0, 1.3)]}, None),
    ("from the end of wire", {**STRAIGHT, 1: [(4.5, 1.5), (4.5, 2.0), (3.5, 2.0), (3.5, 1.3), (4.0, 1.3)]}, None),
    ("runs through text 'xfer_a'", {**STRAIGHT, 0: [(2.0, 1.25), (2.3, 1.25), (2.3, 1.65), (3.7, 1.65), (3.7, 1.25), (4.0, 1.25)]}, None),
    ("wire crossings: 0 -> 1", {**STRAIGHT, 1: [(4.5, 1.5), (4.5, 1.8), (3.5, 1.8), (3.5, 0.8), (5.5, 0.8), (5.5, 3.25), (5.0, 3.25)]}, None),
    ("on_block: 0 -> 1", STRAIGHT, {0: ("req", 8.0, (4.4, 1.35))}),
    ("check_under: 0 -> 1", STRAIGHT, {0: ("req", 8.0, (4.5, 2.2))}),
    ("label of edge 0 (req) leaves the container", STRAIGHT, {0: ("req", 8.0, (3.0, 2.5))}),
    ("label of edge 0 (req) leaves the page", STRAIGHT, {0: ("req", 8.0, (7.95, 1.35))}),
])
def test_the_judge_names_every_way_a_picture_is_worse(why, wires, labels):
    old = _pic(STRAIGHT)
    assert J.worse(old, old) == []
    out = J.worse(_pic(wires, labels), old)
    assert any(why in x for x in out), out


def test_the_judge_counts_two_labels_on_each_other_and_too_close():
    two = {0: ("req", 8.0, (3.0, 1.35)), 1: ("ack", 8.0, (3.0, 2.6))}
    wires = {0: STRAIGHT[0], 1: [(2.0, 2.5), (4.0, 2.5)]}
    old = _pic(wires, two)
    assert J.worse(old, old) == []
    onto = J.worse(_pic(wires, {**two, 1: ("ack", 8.0, (3.05, 1.37))}), old)
    assert any(x.startswith("overlap: 0 -> 1") for x in onto) and any(x.startswith("check_overlap: 0 -> 1") for x in onto), onto
    beside = J.worse(_pic(wires, {**two, 1: ("ack", 8.0, (3.0 + J.text_w("req", 8) / 2 + J.text_w("ack", 8) / 2 + 0.04, 1.35))}), old)
    assert any(x.startswith("check_close: 0 -> 1") for x in beside), beside


# ---------------------------------------------------------------- the helper counts what `check` reports
@pytest.mark.parametrize("router", ROUTERS)
@pytest.mark.parametrize("name,page", [("gate notes", GATE_NOTES), ("full", OWN_CONTAINER_FULL), ("long way", LONG_WAY)] + [x for x in FIXTURE_PAGES if x[0].startswith(("small/", "give_way/"))],
                         ids=lambda v: v if isinstance(v, str) else None)
def test_the_judge_counts_what_check_reports(tmp_path, name, page, router, monkeypatch):
    """judge.check_counts of the builder's ops = the D011 (label on a block; under a wire; overlapping / too close) and D004
    (wire through a text) lines `check` prints for the written file, with the give-way step and without it: a re-route the
    builder accepts by this count is one `check` does not warn about more."""
    for off in (False, True):
        with monkeypatch.context() as m:
            m.setattr(B, "GIVE_WAY", not off)
            pic = pictures(page, router, monkeypatch)[1 if off else 0]
            vs = [v for v in check_of(tmp_path, page, router, str(off)) if v.rule in ("D011", "D004")]
        errors = sum(1 for v in vs if v.severity == "error" and "lies on block" in v.message)
        warns = sum(1 for v in vs if v.severity == "warn" and any(t in v.message for t in ("lies under the wire", "overlap", "too close", "a wire runs through text")))
        assert J.check_counts(pic) == (errors, warns), (off, [v.message for v in vs])
        assert sum(1 for v in vs if v.severity == "error") == errors               # nothing else of D011 / D004 on these pages
