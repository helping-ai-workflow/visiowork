import pathlib

from visiowork.lint import runner, wave_rules as W
from visiowork.lint.runner import LintCtx
from visiowork.wave import struct as st
from visiowork.model import Connect, Container, Document, Page, Shape

ROOT = pathlib.Path(__file__).parents[2]
RULES = str(ROOT / "skills" / "drawing-timing-waveform" / "rules.yaml")


def sh(i, master, data=None, x=1.0, y=1.0, w=0.5, h=0.3, text="", one_d=False, user=None):
    return Shape(i, f"S{i}", master, text, dict(data or {}), dict(user or {}), (x, y), (w, h), one_d, 1)


def frame(lane_ids, d_id=90000):
    """D (User.IsWD) with the live registry its lanes publish: slot k = lane k, row k, alive."""
    user = {"IsWD": "1"}
    for k in range(1, 33):
        lid = lane_ids[k - 1] if k <= len(lane_ids) else None
        user.update({f"A{k}": "1" if lid else "0", f"I{k}": str(lid) if lid else "-", f"R{k}": str(k) if lid else "0"})
    return sh(d_id, None, {"Unit": "0.5", "NameCol": "1.5"}, x=5, y=5, user=user)


def lane_shape(lid, name, data=None, x=5, y=5.0, w=9.0, extra_user=None):
    """An ungrouped lane: no master, User.Join marks it, its text is the signal name."""
    return sh(lid, None, {"Lane": name, "Period": "1", "Phase": "0", **(data or {})}, x=x, y=y, w=w, text=name,
              user={"Join": "", "Del": "0", "Row": "1", **(extra_user or {})})


def lane_doc(cells, lane_data=None, extra=(), connects=(), lane_id=100, slots=True, id0=1):
    """cells: [(value, label)]; cell ids id0..; returns Document with D (id 50) + ONE live lane. With `slots` the cells / lane carry the
    User.Sig / Sl<i> the live masters publish (what the simulated Visio computes)."""
    lane = lane_shape(lane_id, (lane_data or {}).get("Lane", "a"), lane_data)
    shapes = [lane, sh(lane_id - 1, None, text="", user={"Ord": "2"}), frame([lane_id])]
    for k, (v, lab) in enumerate(cells):
        b = sh(id0 + k, None, {"Value": v, "Label": lab or "", "Node": ""}, x=2 + k, user={"Mat": "0", "Ord": str(k + 3)})
        if slots:
            sig = v + (lab or "") if v == "=" else v
            b.user.update({"Val": v, "Lbl": lab or "", "Sig": sig})
            lane.user[f"Sl{k + 1}"] = sig
        shapes.append(b)
    shapes += list(extra)
    members = [lane_id - 1] + [id0 + k for k in range(len(cells))]
    return Document("t.vsdx", [Page(1, "P", 40.0, 10.0, {s.id: s for s in shapes}, list(connects),
                                    {lane_id: Container(lane_id, "list", members)})])


def diagram_doc(*lanes):
    """One diagram D (id 50) holding one live lane per entry (a list of cell values)."""
    shapes, conts, nxt, ids = [], {}, 1000, []
    for i, vals in enumerate(lanes):
        lid, name = 100 + i * 10, 101 + i * 10
        shapes.append(lane_shape(lid, f"l{i}", y=5 - i, extra_user={"Row": str(i + 1)}))
        shapes.append(sh(name, None, user={"Ord": "2"}))
        mem = [name]
        for k, v in enumerate(vals):
            nxt += 1
            shapes.append(sh(nxt, None, {"Value": v}, x=2 + k, user={"Mat": "0", "Ord": str(k + 3)}))
            mem.append(nxt)
        conts[lid] = Container(lid, "list", mem, 0)
        ids.append(lid)
    shapes.append(frame(ids))
    return Document("t.vsdx", [Page(1, "P", 40.0, 10.0, {s.id: s for s in shapes}, [], conts)])


def ctx():
    return LintCtx()


# ---- W003 / W004 ----
def edge(i, master="WaveEdge", arrow="~>"):
    return sh(i, master, {"Arrow": arrow, "Label": ""}, one_d=True)


def test_w003_positive():
    d = lane_doc([("0", None), ("1", None)], extra=[edge(50), edge(51, "WaveSpan", "")],
                 connects=[Connect(50, "begin", 1, "lt"), Connect(50, "end", 2, "lt"),
                           Connect(51, "begin", 1, "lb"), Connect(51, "end", 2, "rb")])
    assert W.w003(d, ctx()) == []


def test_w003_note_edge_without_end_ok():
    d = lane_doc([("0", None)], extra=[edge(50, arrow="")], connects=[Connect(50, "begin", 1, "lt")])
    assert W.w003(d, ctx()) == []


def test_w003_negative():
    d = lane_doc([("0", None), ("1", None)], extra=[edge(50), edge(51, "WaveSpan", "")],
                 connects=[Connect(50, "begin", 1, "lt"), Connect(51, "begin", 1, "lb"), Connect(51, "end", 100, None)])
    vs = W.w003(d, ctx())
    assert sorted(v.shape_ids[0] for v in vs) == [50, 51]


def test_w004_positive():
    d = lane_doc([("0", None), ("1", None)], extra=[edge(51, "WaveSpan", "")],
                 connects=[Connect(51, "begin", 1, "lb"), Connect(51, "end", 2, "rb")])
    assert W.w004(d, ctx()) == []
    d = lane_doc([("0", None)], extra=[edge(51, "WaveSpan", "")],       # single-cell span
                 connects=[Connect(51, "begin", 1, "lb"), Connect(51, "end", 1, "rb")])
    assert W.w004(d, ctx()) == []


def test_w004_negative():
    d = lane_doc([("0", None), ("1", None)], extra=[edge(51, "WaveSpan", "")],
                 connects=[Connect(51, "begin", 2, "lb"), Connect(51, "end", 1, "rb")])
    assert [v.shape_ids for v in W.w004(d, ctx())] == [[51]]


# ---- W005 ----
def test_w005():
    assert W.w005(lane_doc([("0", None)] * 400, lane_id=5000), ctx()) == []
    vs = W.w005(lane_doc([("0", None)] * 401, lane_id=5000), ctx())
    assert [v.shape_ids for v in vs] == [[5000]] and "401" in vs[0].message


# ---- W006 (warn) ----
def test_w006_positive():
    assert W.w006(lane_doc([], {"Lane": "stage_d", "Src": "tb.u_rx.stage_d"}), ctx()) == []
    assert W.w006(lane_doc([], {"Lane": "x"}), ctx()) == []                       # no Src: nothing to compare


def test_w006_negative():
    vs = W.w006(lane_doc([], {"Lane": "stage_d", "Src": "tb.u_rx.stage_q"}), ctx())
    assert [v.shape_ids for v in vs] == [[100]]


def test_stale_names_warn():
    """Review Focus 5: a renamed signal makes the lane's Src stale -> warning, status stays PASS."""
    d = lane_doc([("0", None)], {"Lane": "stage_d", "Src": "tb.u_rx.stage_q"})
    rep = runner.run(d, [RULES], LintCtx(), fix=False)
    w6 = [v for v in rep.violations if v.rule == "W006"]
    assert w6 and w6[0].severity == "warn" and rep.status == "PASS"


# ---- W007 (info) ----
def test_w007_positive():
    assert W.w007(lane_doc([], {"Async": "0"}), ctx()) == []


def test_w007_negative_info_never_fails():
    d = lane_doc([("0", None)], {"Async": "1"})
    assert [v.shape_ids for v in W.w007(d, ctx())] == [[100]]
    rep = runner.run(d, [RULES], LintCtx(), fix=False)
    w7 = [v for v in rep.violations if v.rule == "W007"]
    assert w7[0].severity == "info" and rep.status == "PASS"
    y = rep.to_dict()
    assert y["errors"] == 0 and y["warnings"] == 0 and y["infos"] == 1


# ---- W008 (warn) ----
def test_w008_positive():
    assert W.w008(diagram_doc(list("0101"), list("1010")), ctx()) == []
    assert W.w008(lane_doc([("0", None)]), ctx()) == []                  # no diagram: nothing to compare


def test_w008_mixed_period_aligned_is_not_warned():
    d = diagram_doc(list("0101"), list("10"))                       # 4 x period 1 == 2 x period 2: same time length
    d.pages[0].shapes[110].data["Period"] = "2"
    assert W.w008(d, ctx()) == []
    d.pages[0].shapes[110].data["Phase"] = "1"                      # phase counts: 1 + 4 != 4
    vs = W.w008(d, ctx())
    assert len(vs) == 1 and "time length" in vs[0].message


def test_w008_negative_warns_but_passes():
    d = diagram_doc(list("0101"), list("10"), list("0101"))
    vs = W.w008(d, ctx())
    assert len(vs) == 1 and vs[0].shape_ids[0] == 90000 and "'l1'=2" in vs[0].message
    rep = runner.run(d, [RULES], LintCtx(), fix=False)
    w8 = [v for v in rep.violations if v.rule == "W008"]
    assert w8 and w8[0].severity == "warn" and rep.status == "PASS"


# ---- W009 (error) ----
def test_w009_positive():
    assert W.w009(lane_doc([("0", None), ("=", "A"), ("=", "A"), ("1", None)]), ctx()) == []
    assert W.w009(lane_doc([("0", None)], slots=False), ctx()) == []     # nothing published: not judged


def test_w009_negative_slot_disagrees_with_block():
    d = lane_doc([("0", None), ("1", None), ("1", None)])
    d.pages[0].shapes[100].user["Sl2"] = "0"
    vs = W.w009(d, ctx())
    assert [v.shape_ids for v in vs] == [[2, 100]] and "cycle 2" in vs[0].message
    rep = runner.run(d, [RULES], LintCtx(), fix=False)
    assert [v.rule for v in rep.violations if v.rule == "W009"] == ["W009"] and rep.status == "FAIL"


def test_w009_over_cap():
    d = lane_doc([("0", None)] * 4, lane_id=500)
    d.pages[0].shapes[500].user["Cap"] = "3"
    vs = W.w009(d, ctx())
    assert len(vs) == 1 and "4 cycles exceed its 3 slots" in vs[0].message
    d = lane_doc([("0", None)] * 3, lane_id=500)
    d.pages[0].shapes[500].user["Cap"] = "3"
    assert W.w009(d, ctx()) == []


# ---- W010 (info) ----
def test_w010_positive():
    assert W.w010(diagram_doc(list("01"), list("10")), ctx()) == []


def test_w010_negative_leftover_soft_deleted_lane_is_info():
    d = diagram_doc(list("01"), list("10"))
    dead = lane_shape(300, "gone", extra_user={"Del": "1", "Row": "0"})
    d.pages[0].shapes[300] = dead
    vs = W.w010(d, ctx())
    assert [v.shape_ids for v in vs] == [[300]] and "'gone'" in vs[0].message
    rep = runner.run(d, [RULES], LintCtx(), fix=False)
    w10 = [v for v in rep.violations if v.rule == "W010"]
    assert w10 and w10[0].severity == "info" and rep.status == "PASS"
    assert W.w008(d, ctx()) == [] and W.w009(d, ctx()) == []          # a dead lane is not a live lane: the other rules ignore it


def test_rules_yaml():
    rules = runner.load_rules([RULES])
    assert [r["id"] for r in rules] == [f"W{i:03d}" for i in range(3, 15)]        # W001 (Entry) and W002 (label on the first cell) are gone
    assert all(r["applies"] == "waveform" for r in rules)
    sev = {r["id"]: r["severity"] for r in rules}
    assert sev["W008"] == "warn" and sev["W009"] == "error" and sev["W010"] == "info" and sev["W011"] == "error" and sev["W014"] == "warn"
    assert not any(r["auto_fixable"] for r in rules)


def test_wave_rules_per_diagram():
    """Two diagrams, each consistent inside itself but different from each other (time length, lane names): nothing is pooled."""
    from tests.unit.test_wave_build import _two_diagrams
    f, _, _, ds = _two_diagrams()
    doc = f.doc
    c = ctx()
    for rule in (W.w003, W.w004, W.w005, W.w006, W.w007, W.w008, W.w009, W.w010, W.w011):
        assert rule(doc, c) == [], rule.__name__
    # a real problem in ONE diagram is reported against that diagram only
    pg = doc.pages[0]
    lane = st.live_lanes(pg, ds[1])[0]
    lane.data["Async"] = "1"
    out = W.w007(doc, c)
    assert len(out) == 1 and out[0].shape_ids == [lane.id]


# ---- W011: the lead never hides an edge ----
def _lead_doc(first, lead, phase="27", period="100"):
    return lane_doc([(first, "")] + [(first, "")] * 3, {"Lane": "clk", "Phase": phase, "Period": period, "Lead": lead})


def test_w011_clock_anchored_on_first_edge_is_clean():
    assert W.w011(_lead_doc("n", "1"), ctx()) == []                # high-phase start: 'n' cells, lead 1
    assert W.w011(_lead_doc("p", "0"), ctx()) == []                # low-phase start: 'p' cells, lead 0
    assert W.w011(_lead_doc("p", "1", phase="0"), ctx()) == []     # no phase spacer: no lead drawn
    assert W.w011(_lead_doc("1", "1"), ctx()) == []                # a level cell derives its edge from the lead


def test_w011_glitch_lead_equals_edge_target():
    out = W.w011(_lead_doc("p", "1", phase="77"), ctx())           # the reported defect: high lead, then a rise
    assert len(out) == 1 and "glitch" in out[0].message and out[0].shape_ids == [100]
    assert len(W.w011(_lead_doc("n", "0", phase="10"), ctx())) == 1


def test_w011_lead_longer_than_half_a_period():
    out = W.w011(_lead_doc("p", "0", phase="77"), ctx())
    assert len(out) == 1 and "half" in out[0].message


def test_w011_in_rules_runner():
    rep = runner.run(_lead_doc("p", "1", phase="77"), [RULES], ctx())
    assert [(v.rule, v.severity) for v in rep.violations if v.rule == "W011"] == [("W011", "error")]


def test_w008_clock_run_lane_may_end_up_to_one_cycle_early():
    """A clock ends at its last whole cycle inside the window: a run-lane clock (Period 1, cells of Dur 100) 53 units short is no
    difference; a data lane 53 units short is."""
    import json
    from tests.unit.fake_apply import FakeVisio
    from visiowork.wave import build
    from visiowork.wave.codec import parse_wavedrom
    clk = {"name": "clk", "runs": [[0, "0"]] + [[7 + 100 * k, "p"] for k in range(19)], "end": 1907}
    j = {"signal": [clk, {"name": "d", "runs": [[0, "0"], [500, "1"]], "end": 1960}]}
    f = FakeVisio()
    f.apply(build.page_ops(parse_wavedrom(json.dumps(j)), 1, (1.0, 7.0), 0.005))
    assert W.w008(f.doc, ctx()) == []
    j["signal"].append({"name": "e", "runs": [[0, "0"], [500, "1"]], "end": 1907})
    f = FakeVisio()
    f.apply(build.page_ops(parse_wavedrom(json.dumps(j)), 1, (1.0, 7.0), 0.005))
    out = W.w008(f.doc, ctx())
    assert len(out) == 1
