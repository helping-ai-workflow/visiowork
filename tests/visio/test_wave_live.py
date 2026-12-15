"""Live waveform masters, list-based wave structure (the real-UI fixes are verified separately by tests/visio_ui, final gate only).

tests/visio/wave_live.ps1 runs the scenarios once (own Visio.InvisibleApp, never visible, quits it) against the PRODUCT stencil and dumps every
readback as JSON; the assertions here are exact: the dropped WaveDiagram (D + clk + rst_n, ungrouped), the live slot registry derived from the
lanes' PubPos, the lane menu (insert below / above, soft delete) driven like a click (select + Trigger inside an undo scope), the C2 v3 cell
behaviour (effective value, label, whether the label text is shown, edge kind 0 none / 1 rise / 2 fall / 3 cross / 4 to-z, displayed text,
which geometry sections are on), tool-driven Unit / NameCol, and the real-UI fixes as stored in the masters."""
import json
import os
import pathlib
import subprocess
import uuid

import pytest

from visiowork import com
from visiowork.stencil import build

pytestmark = pytest.mark.visio
HELPER = pathlib.Path(__file__).with_name("wave_live.ps1")
ROLES = [g.role for g in next(m for m in build.load_sources() if m.name == "WaveBlock").geometry][1:]   # Geometry2..13
LEVEL = {"0": "level_low", "1": "level_high", "x": "unknown", "z": "level_z", "=": "data", "p": "clock_p", "n": "clock_n", "|": "gap"}
EDGE = {"1": "edge_rise", "2": "edge_fall", "3": "edge_cross", "4": "edge_z"}
BIG = 1e9


def visio_pids() -> str:
    r = subprocess.run(["powershell.exe", "-NoProfile", "-Command",
                        "(Get-CimInstance Win32_Process -Filter \"Name='VISIO.EXE'\" -ErrorAction SilentlyContinue | "
                         "Where-Object { [string]$_.CommandLine -match '/Invisible' } | ForEach-Object { $_.ProcessId }) -join ','"], capture_output=True)
    return r.stdout.decode().strip()


@pytest.fixture(scope="module")
def run():
    d = com._tmpdir()
    out = os.path.join(d, f"wave-live-{uuid.uuid4().hex[:8]}.json")
    png = os.path.join(d, "wave-live-png")
    os.makedirs(png, exist_ok=True)
    before = visio_pids()
    r = subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", com.to_win(str(HELPER)),
                        "-Stencil", build.local_vssx(), "-Out", com.to_win(out), "-PngDir", com.to_win(png)],
                       capture_output=True, timeout=3000)
    com.scrub_recovery()
    assert os.path.exists(out), r.stderr.decode("utf-8", "replace") + r.stdout.decode("utf-8", "replace")
    with open(out, encoding="utf-8-sig") as f:
        res = json.load(f)
    os.remove(out)
    assert visio_pids() == before, "wave_live.ps1 left a Visio instance behind"
    assert "_fatal" not in res, res.get("_fatal")
    return res


def sc(run, name):
    r = run[name]
    assert "error" not in r, f"{name}: {r['error']}"
    return r


def cells(l, f):
    return l[f].split(",")


def near(a, b, tol=0.001):
    return abs(float(a) - float(b)) < tol


def check_lane(l, vals, edges, labels=None, shown=None, text=None):
    assert l["vals"] == vals and l["n"] == len(vals)
    assert l["edges"] == edges
    if labels is not None:
        assert l["labels"] == labels
    if shown is not None:
        assert l["shown"] == shown
    if text is not None:
        assert l["text"] == text
    # geometry readback: each cell draws exactly its level plus its left-edge kind, nothing else
    for v, e, g in zip(l["vals"], l["edges"], l["geo"].split()):
        on = {r for r, c in zip(ROLES, g) if c == "1"}
        assert on == {LEVEL[v]} | ({EDGE[e]} if e in EDGE else set()), (v, e, on)


def check_valid(v):
    assert v["ok"], v["info"]


def check_registry(state):
    """The registry is DERIVED: no order string / counter is stored. Alive slots rank by their lanes' PubPos; neighbours and the free slot follow."""
    reg = state["reg"]
    alive = [s for s in reg if s["A"] == 1]
    assert state["NL"] == len(alive) == len(state["lanes"])
    for s in reg:
        if s["A"] == 0:
            assert s["Q"] == BIG and s["R"] == 0
    keys = sorted(s["Q"] for s in alive)
    for s in alive:
        assert s["R"] == keys.index(s["Q"]) + 1
        assert s["Q"] == pytest.approx(s["P"] - 1000, abs=1e-6)
        above = [k for k in keys if k < s["Q"]]
        below = [k for k in keys if k > s["Q"]]
        assert s["Pv"] == (max(above) if above else -BIG) and s["Nx"] == (min(below) if below else BIG)
    dead = [s["slot"] for s in reg if s["A"] == 0]
    assert state["Free"] == (min(dead) if dead else 99)
    assert state["Max"] == max(s["N"] for s in alive)
    assert [l["row"] for l in state["lanes"]] == list(range(1, len(alive) + 1))     # rows are the ranks, top lane first
    assert all(near(a["top"] - b["top"], 0.4) for a, b in zip(state["lanes"], state["lanes"][1:]))


# ---------------- DROP: dragging WaveDiagram onto a page ----------------
def test_drop_produces_d_and_clk_and_rst_n_lanes_ungrouped(run):
    r = sc(run, "DROP")
    names = r["names"].split(",")
    assert names[0] == "WaveFrame" and names.count("WaveLane") == 1 and sum(n.startswith("WaveLane.") for n in names) == 1
    assert not any(n.startswith("WaveDiagram") for n in names)               # the group ungrouped itself on drop
    assert r["shapes"] == 25 and r["selection"] == 0                         # 1 D + 2 x (lane + tail + pad + phase + 8 cells); lanes never pre-selected
    st = r["state"]
    assert [(l["name"], l["vals"], l["n"], l["slot"]) for l in st["lanes"]] == [("clk", "pppppppp", 8, 1), ("rst_n", "00111111", 8, 2)]
    assert st["NL"] == 2 and st["Free"] == 3 and st["Max"] == 8 and st["Unit"] == 0.5 and st["NameCol"] == 1.5
    check_registry(st)
    check_valid(r["valid"])
    assert r["align"] is True
    check_lane(r["clk"], "pppppppp", "00000000")
    check_lane(r["rst_n"], "00111111", "00100000")
    # every lane is ONE list [tail, pad, phase spacer, 8 cells]: no list inside a list, D is a plain no-fill / no-line shape
    assert r["members"] == "WaveTail,WaveName,WaveBlockPhase" + ",WaveBlock" * 8
    assert r["d_fill"] == 0 and r["d_line"] == 0 and r["lane_select_mode"] == 0
    assert r["pad_order"] == "2.0000" and r["phase_order"] == "3.0000"       # PdO / PhO published by the pad / the phase spacer
    assert r["clk"]["idx"] == ",".join(f"{i}.0000" for i in range(1, 9))     # Idx = rank among the cells, from PdO / PhO


# ---------------- registry + menu actions ----------------
def test_insert_below_above_and_soft_delete_keep_the_registry_derived(run):
    r = sc(run, "INS")
    check_valid(r["start"])
    b = r["below"]
    check_valid(b["valid"]); check_registry(b["state"])
    assert [(l["name"], l["vals"]) for l in b["state"]["lanes"]] == [("clk", "pppppppp"), ("rst_n", "00111111"), ("Signal", "00000000")]
    b2 = r["below2"]
    check_valid(b2["valid"]); check_registry(b2["state"])
    assert b2["state"]["NL"] == 4 and [l["name"] for l in b2["state"]["lanes"]] == ["clk", "rst_n", "Signal", "Signal"]
    d = r["deleted"]                                                         # soft delete of the 4th lane
    check_registry(d["state"])
    assert d["state"]["NL"] == 3 and d["state"]["Free"] == 4 and [l["name"] for l in d["state"]["lanes"]] == ["clk", "rst_n", "Signal"]
    assert len(d["dead"]) == 1 and d["dead"][0]["row"] == 0                   # the dead lane stays, row 0, until the tool sweeps it
    dead_slot = d["state"]["reg"][3]
    assert dead_slot["A"] == 0 and dead_slot["P"] == BIG and dead_slot["Q"] == BIG   # PubPos = 1e9 kills the slot
    # known (headless) behaviour the sweeper must handle: the dead lane's 8 cells lose their membership (collapsed to a 0.002 strip) and stay as loose shapes
    assert d["valid"]["info"].count("loose=8") == 1 and "ghosts=0" in d["valid"]["info"]
    # insert above clk with clk grown to 10 cells: the new lane takes the longest length, on top
    check_valid(r["grown_start"])
    a = r["above"]
    check_valid(a["valid"]); check_registry(a["state"])
    assert [(l["name"], l["vals"]) for l in a["state"]["lanes"]] == [("Signal", "0" * 10), ("clk", "p" * 10), ("rst_n", "00111111")]
    assert a["state"]["Max"] == 10 and a["state"]["lanes"][0]["slot"] == 3        # the first dead slot is reused
    m = r["mixed"]
    check_valid(m["valid"]); check_registry(m["state"])
    assert [l["name"] for l in m["state"]["lanes"]] == ["Signal", "clk", "Signal", "Signal", "rst_n"] and m["state"]["NL"] == 5


# ---------------- C2 v3 on the new structure: S (values on the blocks / drags), T (typed text) ----------------
def test_S0_baseline(run):
    r = sc(run, "S0")
    check_lane(r["a"], "00011100", "00010020", shown="hhhhhhhh")
    check_lane(r["d"], "xx====xx", "00303030", labels="-,-,A,A,B,B,-,-", shown="hhShShhh")
    check_lane(r["rst_n"], "00111111", "00100000")
    check_valid(r["valid"])


def test_S1_drag_middle_one_to_position_2(run):
    r = sc(run, "S1")
    check_lane(r["a"], "01001100", "01201020"); check_valid(r["valid"])


def test_S2_drag_first_one_to_the_end(run):
    r = sc(run, "S2")
    check_lane(r["a"], "00011001", "00010201"); check_valid(r["valid"])


def test_S4_insert_next_copies_the_value(run):
    r = sc(run, "S4")
    check_lane(r["a"], "000011100", "000010020"); check_valid(r["valid"])        # the new cell copies cell 3's value (0): 0 0 0 | 0 | 1 1 1 0 0
    # (the lane 'a' was the clicked lane of the next "insert signal": its list orders keep a hole, the cell action still lands correctly)
    assert r["a"]["idx"] == ",".join(f"{i}.0000" for i in range(1, 10))


def test_insert_next_and_previous_land_right_in_the_lane_an_insert_signal_was_clicked_on(run):
    r = sc(run, "HOLE")
    for k in ("next_mid", "prev_mid", "next_last", "prev_first", "next_after_two"):
        assert r[k]["ords"] == ",".join(f"{i}.0000" for i in (1, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12)), k                          # the hole the cell actions have to live with (no heal step)
        check_valid(r[k]["valid"]); assert r[k]["lane"]["idx"] == ",".join(f"{i}.0000" for i in range(1, 10)), k
    # rst_n = 00111111: a copy of cell 2 (a 0) next to it, either way the values / edges are the same ("insert previous" inserts a copy: identical values)
    check_lane(r["next_mid"]["lane"], "000111111", "000100000")
    check_lane(r["prev_mid"]["lane"], "000111111", "000100000")
    check_lane(r["next_last"]["lane"], "001111111", "001000000")                      # a copy of the last 1 appended
    check_lane(r["prev_first"]["lane"], "000111111", "000100000")                     # a copy of the first 0 in front
    check_lane(r["next_after_two"]["lane"], "001111111", "001000000")                 # cell 6 is a 1


def test_deleting_the_last_cell_keeps_the_lane_and_the_glued_annotations(run):
    r = sc(run, "DELLAST")
    check_lane(r["before"], "xx====xx", "00303030")
    check_lane(r["after"], "xx====x", "0030303"); check_valid(r["valid"])
    assert r["state"]["NL"] == 4 and [l["n"] for l in r["state"]["lanes"]] == [8, 8, 8, 7] and r["state"]["Max"] == 8
    for k in "LRTB":                                                             # the span sits on cells 2 .. 6: nothing moved
        assert near(r["box0"][k], r["box1"][k]), (k, r["box0"], r["box1"])
    assert r["cbegin0"] == r["cbegin1"]
    check_lane(r["a"], "00011100", "00010020")                                     # the lane the span is glued to is untouched


def test_S5_move_data_cell_to_front(run):
    r = sc(run, "S5")
    check_lane(r["d"], "=xx===xx", "03030330", labels="B,-,-,A,A,B,-,-", shown="ShhShShh"); check_valid(r["valid"])


def test_S6_set_first_cell_to_one_in_shape_data(run):
    check_lane(sc(run, "S6")["a"], "10011100", "02010020")


def test_S7_insert_previous_on_a_data_cell_copies_value_and_label(run):
    r = sc(run, "S7")
    check_lane(r["d"], "xx=====xx", "003030030", labels="-,-,A,A,B,B,B,-,-", shown="hhShShhhh"); check_valid(r["valid"])


def test_T1_type_a_label_in_front_of_data(run):
    check_lane(sc(run, "T1")["d"], "x=====xx", "03303030", labels="-,C,A,A,B,B,-,-", shown="hSShShhh", text="-,C,A,A,B,B,-,-")


def test_T2_same_label_twice_is_one_segment(run):
    check_lane(sc(run, "T2")["d"], "x=====xx", "03033030", labels="-,C,C,A,B,B,-,-", shown="hShSShhh")


def test_T3_four_different_labels_all_shown(run):
    check_lane(sc(run, "T3")["d"], "x=====xx", "03333030", labels="-,C,D,C,B,B,-,-", shown="hSSSShhh")


def test_T4_single_char_text_is_a_level(run):
    check_lane(sc(run, "T4")["a"], "01011100", "01210020", labels="-,-,-,-,-,-,-,-", shown="hhhhhhhh")


def test_T5_equals_prefix_is_data_and_label_is_the_rest(run):
    l = sc(run, "T5")["d"]
    check_lane(l, "xx=====x", "00303033", labels="-,-,A,A,B,B,1,-", shown="hhShShSh")
    assert cells(l, "text")[6] == "=1"


def test_T6_drag_merges_segment_then_insert_next_keeps_one_label(run):
    r = sc(run, "T6")
    check_lane(r["a"], "x======x", "03030303", labels="-,C,C,A,A,B,B,-", shown="hShShShh")
    check_lane(r["b"], "x=======x", "030030303", labels="-,C,C,C,A,A,B,B,-", shown="hShhShShh")


def test_T7_set_to_zero_ignores_the_typed_text(run):
    r = sc(run, "T7")
    check_lane(r["d"], "xx0===xx", "00333030", labels="-,-,-,A,B,B,-,-", shown="hhhSShhh")
    assert r["d_3_text"] == "C" and r["d_3_ign"] == "C"


def test_Q1_set_to_data_extends_the_previous_segment_or_starts_empty(run):
    r = sc(run, "Q1")
    check_lane(r["keep"], "xx====xx", "00303030", labels="-,-,A,A,B,B,-,-")               # cell 4 is data already: label A stays
    check_lane(r["after_x"], "x=====xx", "03303030", labels="-,-,A,A,B,B,-,-")            # cell 2 (x) after cell 1 (x): data with an empty label
    check_lane(r["a"], "0001=100", "00013320", labels="-,-,-,-,-,-,-,-", shown="hhhhShhh")  # cell 5 (1) after a level: data, empty label


# ---------------- menus: ONE top-level "visiowork" item with flyout children in a fixed order ----------------
def test_menus_order_and_labels(run):
    r = sc(run, "T8")
    for key in ("block", "lane"):
        rows = [x.split("|", 5) for x in r[key]]
        top = [x for x in rows if x[2] == "0"]
        assert [x[1] for x in top] == ["visiowork"] and top[0][0] == "VW" and sorted(rows, key=lambda x: x[3])[0][0] == "VW"
    kids = [x.split("|", 5) for x in r["block"]][1:]
    assert [x[1] for x in sorted(kids, key=lambda x: x[3])] == ["設為 0", "設為 1", "設為 x", "設為 z", "設為 data", "設 data…", "插入下一格", "插入上一格"]
    act = {x[0]: x[4] for x in (y.split("|", 5) for y in r["block"])}
    assert "DOCMD(1312)" in act["Vd"] and "DOCMD(2271)" in act["InsNext"] and "DOCMD(2270)" in act["InsPrev"] and "DOCMD" not in act["Vq"]
    lane = [x.split("|", 5) for x in r["lane"]]
    assert [x[1] for x in sorted(lane, key=lambda x: x[3])] == ["visiowork", "在下方新增訊號", "在上方新增訊號", "刪除這條訊號"]
    inv = {x[0]: x[5] for x in lane}
    assert inv["InsBelow"] == inv["InsAbove"] == "OR(User.InD=0,User.Del=1)" and inv["DelSig"] == "OR(User.InD=0,User.Del=1,User.NL<=1)"
    # Bring Forward first (clicked lane alone selected -> Ctrl+Z gives it back), then members only (2219), fresh tail copy, ungroup, build
    for k in ("InsBelow", "InsAbove"):
        a = next(x[4] for x in lane if x[0] == k)
        assert "+DOCMD(1045)+DOCMD(2219)+DOCMD(2271)+DOCMD(1052)+DOCMD(2499)+" in a


# ---------------- Unit / NameCol are tool-driven under DeferRecalc ----------------
def test_D4_unit_and_namecol_under_deferrecalc(run):
    r = sc(run, "D4")
    assert near(r["w05"], 0.5) and r["align05"] is True
    assert near(r["w03"], 0.3) and near(r["phase_w"], 0) and r["members_before"] == r["members_after"] == r["members_after_nc"] == "11,11"
    check_valid(r["valid03"])
    assert near(r["namecol_w"], 2.0)
    check_valid(r["valid_nc"])
    assert near(r["d_w"], 0.2 + 2.0 + 8 * 0.3, 0.01)                         # D follows the longest lane: margins + name column + 8 cells


# ---------------- WaveSpan / connector glued to cells follow them ----------------
def test_D5_span_is_glued_between_two_cells_and_follows_them(run):
    r = sc(run, "D5")
    assert r["oned"] is True
    for box, exp in (("box0", "exp0"), ("box1", "exp1"), ("box2", "exp2")):
        for k in "LRTB":
            assert near(r[box][k], r[exp][k]), (box, k, r[box], r[exp])
    check_valid(r["valid1"]); check_valid(r["valid2"])


def test_D7_connector_follows_its_cells(run):
    r = sc(run, "D7")
    for k in ("initial", "after_insert_above"):
        for a, b in (("begin", "exp_begin"), ("end", "exp_end")):
            assert all(near(x, y) for x, y in zip(r[k][a].split(), r[k][b].split())), (k, r[k])


# ---------------- real-UI fixes as stored in the built masters ----------------
def test_q10_ui_fixes_are_in_the_masters(run):
    r = sc(run, "MASTERS")
    assert r["lane_required"] == '"WaveBlock"'                              # only tail / pad / phase / cells may join a lane
    assert r["lane_select_mode"] == 0 and r["lane_structure"] == '"List"'
    ims = r["lane_item_masters"].split(";")
    assert ims[:3] == ['USE("WaveTail")', 'USE("WaveName")', 'USE("WaveBlockPhase")'] and len(ims) == 68 and set(ims[3:]) == {'USE("WaveBlock")'}
    assert r["group_event_drop"] == "DOCMD(1052)+DOCMD(2219)"               # lanes are never pre-selected after the drop
    assert r["group_subs"] == 25 and r["group_hidden"] == 0 and r["lane_hidden"] == -1 and r["tail_hidden"] == -1 and r["d_hidden"] == -1
    assert r["d_fill"] == 0 and r["d_line"] == 0                            # D never is a click target
    assert r["tail_width"].replace(" ", "") in ("GUARD(1E-05)", "GUARD(0.00001)", "GUARD(1e-5)") and r["tail_has_lane"] and r["tail_lane_fresh"] == "1"
    assert "User.Ord>=2" in r["tail_go"] and "User.DID>0" in r["tail_go"]
    assert r["block_idx"] == "User.Ord-IFERROR(LISTSHEETREF()!User.PDO,2)-IF(User.Ord>IFERROR(LISTSHEETREF()!User.PHO,3),1,0)"
    assert "SETF(GetRef(PinX)" in r["block_fx"] and "SETF(GetRef(PinY),LISTSHEETREF()!User.PT-Height+LocPinY)" in r["block_fy"]
    assert "SETF(GetRef(PinY),User.TY-Height+LocPinY)".lower() in r["lane_fy"].lower() and "SETF(GetRef(PinX),User.TX+LocPinX)".lower() in r["lane_fx"].lower()   # absolute targets
    assert "LISTSHEETREF()!User.PDO" in r["pad_pd"] and r["pad_geo"] == 0 and "LISTSHEETREF()!User.PHO" in r["phase_po"]
    vis = [x.split(":") for x in r["names"].split(",")]
    assert {n for n, h in vis if h == "0" and n.startswith("Wave")} == {"WaveDiagram", "WaveSpan", "WaveEdge"}
