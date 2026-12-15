"""Live-Visio stencil tests: build the .vssx from YAML, drop masters into a temp document of our own Visio instance."""
import os
import pathlib
import re
import subprocess
import uuid

import pytest

from visiowork import com
from visiowork.ops import Ops
from visiowork.stencil import build

pytestmark = pytest.mark.visio
FIX = pathlib.Path(__file__).with_name("fixture.ps1")
D = 0.08  # theme bubble diameter
PITCH = 0.2


def ps(*args) -> str:
    try:
        r = subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                            com.to_win(str(FIX)), *args], capture_output=True)
    finally:
        com.scrub_recovery()
    out = r.stdout.decode("utf-8", "replace")
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace") + out
    return out.strip()


def visio_pids() -> set:
    return {int(x) for x in ps("-Cmd", "pids").split(",") if x}


@pytest.fixture(scope="module")
def built():
    """Build the stencil (into the temp dir) twice: returns (vssx path, manifest, second manifest)."""
    d = com._tmpdir()
    before = visio_pids()
    a = os.path.join(d, f"st-{uuid.uuid4().hex[:8]}.vssx")
    b = os.path.join(d, f"st-{uuid.uuid4().hex[:8]}.vssx")
    m1 = build.build(a)
    m2 = build.build(b)
    assert build.hash_path(a).read_text().split()[0] == build.spec_hash()
    assert visio_pids() <= before, "build left a Visio instance behind"
    yield a, m1, m2
    for x in (a, b, str(build.hash_path(a)), str(build.hash_path(b))):
        if os.path.exists(x):
            os.remove(x)


@pytest.fixture
def vdoc():
    d = com._tmpdir()
    path = os.path.join(d, f"stx-{uuid.uuid4().hex[:8]}.vsdx")
    pid = int(re.search(r"PID (\d+)", ps("-Cmd", "launch", "-Path", com.to_win(path))).group(1))
    try:
        yield path
    finally:
        ps("-Cmd", "quit", "-Path", com.to_win(path), "-ProcId", str(pid))
        if os.path.exists(path):
            os.remove(path)


def drop(vdoc, vssx, master, x=3.0, y=5.0, data=None):
    o = Ops()
    r = o.add("drop", master=f"{com.to_win(vssx)}!{master}", page=1, x=x, y=y, **({"data": data} if data else {}))
    return com.apply(vdoc, o)[r]


def set_data(vdoc, sid, data):
    o = Ops()
    o.add("set_data", shape=sid, data=data)
    com.apply(vdoc, o)


def cps(vdoc, sid) -> dict:
    out = {}
    for line in ps("-Cmd", "cps", "-Path", com.to_win(vdoc), "-ShapeId", str(sid)).splitlines():
        n, x, y, ns = line.split()
        out[n] = (float(x), float(y), ns == "1")
    return out


def geo(vdoc, sid) -> dict:
    lines = dict(l.split(" ", 1) for l in ps("-Cmd", "geo", "-Path", com.to_win(vdoc), "-ShapeId", str(sid)).splitlines())
    return {"noshow": [x == "1" for x in lines["NOSHOW"].split()], "h": float(lines["H"]),
            "actions": int(lines["ACTIONS"]), "subshapes": int(lines["SUBSHAPES"])}


def roles(family) -> list:
    m = next(x for x in build.expand(build.load_sources()) if x.name == family)
    return [g.role for g in m.geometry]


def shown(vdoc, sid, family) -> set:
    g = geo(vdoc, sid)
    rs = roles(family)
    assert len(g["noshow"]) == len(rs)
    return {r for r, ns in zip(rs, g["noshow"]) if not ns}


def geoxy(vdoc, sid, idx) -> list:
    """Rows of geometry section idx (0-based): [x, y, a, b] results per row."""
    out = ps("-Cmd", "geoxy", "-Path", com.to_win(vdoc), "-ShapeId", str(sid), "-Row", str(idx + 1))
    return [[float(v) for v in l.split()] for l in out.splitlines()]


def visible(c: dict) -> list:
    return sorted(n for n, v in c.items() if not v[2])


# ---------------- stencil file ----------------
def test_stencil_masters_and_icons(built):
    _, man, _ = built
    by = {m["name"]: m for m in man["masters"]}
    want = {m.name for m in build.expand(build.load_sources())}
    assert set(by) == want
    vis = [m for m in man["masters"] if not m["hidden"]]
    assert {"gate", "ff", "sync_cell", "port"} <= {m["name"] for m in man["masters"] if m["hidden"]}
    assert {m["name"] for m in man["masters"] if m["hidden"]} >= {"WaveBlock", "WaveName", "WaveBlockPhase", "WaveLane", "WaveTail", "WaveFrame", "WaveHeader"}
    assert {n for n in (m["name"] for m in vis_(man)) if n.startswith("Wave")} == {"WaveDiagram", "WaveSpan", "WaveEdge"}
    for m in vis:
        assert m["icon_ink"] > 15, f"blank icon: {m['name']} ({m['icon_ink']} px)"
        assert re.search(r"[\u4e00-\u9fff]", m["label"]) and m["label"].startswith(m["name"]), m
        assert m["prompt"], m["name"]
    # the icons that used to render blank / unreadable (invisible box, wide container) are hand-drawn strokes now
    assert by["Text"]["icon_ink"] > 80, f"icon of Text too faint: {by['Text']['icon_ink']} px"
    # WaveDiagram is a 6:1 group (D + two lanes): its icon is a thin strip of the blue pulse / step strokes
    assert by["WaveDiagram"]["icon_ink"] > 40, f"icon of WaveDiagram too faint: {by['WaveDiagram']['icon_ink']} px"
    assert by["AND2"]["cps"] == [f"in{i}" for i in range(1, 9)] + ["out"]
    assert by["SYNC2"]["cps"] == ["d", "clk", "rst", "q"]
    nand = {p["name"]: p for p in by["NAND2"]["props"]}
    assert nand["InvertOut"]["value"] == "1" and nand["Type"]["type"] == 1 and nand["Type"]["format"] == "AND;OR;XOR;BUF"
    assert "TypeOR" in by["AND2"]["actions"]


def vis_(man):
    return [m for m in man["masters"] if not m["hidden"]]


def test_build_is_reproducible(built):
    _, m1, m2 = built
    strip = lambda man: [{k: v for k, v in m.items() if k != "icon_ink"} for m in man["masters"]]
    assert strip(m1) == strip(m2)


# ---------------- gate ----------------
def test_gate_inputs_3_shows_3_cps(built, vdoc):
    vssx = built[0]
    g = drop(vdoc, vssx, "AND2")
    assert visible(cps(vdoc, g)) == ["in1", "in2", "out"]
    set_data(vdoc, g, {"Inputs": "3"})
    c = cps(vdoc, g)
    assert visible(c) == ["in1", "in2", "in3", "out"]
    h = geo(vdoc, g)["h"]
    assert h == pytest.approx(3 * PITCH)
    ys = [c[f"in{i}"][1] for i in (1, 2, 3)]
    assert ys == pytest.approx([h * (1 - (i - 0.5) / 3) for i in (1, 2, 3)])  # evenly spread over the height
    assert ys[0] - ys[1] == pytest.approx(ys[1] - ys[2])
    s = shown(vdoc, g, "gate")
    assert {"lead_in1", "lead_in2", "lead_in3"} <= s and "lead_in4" not in s and "body_and" in s


def test_gate_invert_bubble_touches_body(built, vdoc):
    g = drop(vdoc, built[0], "AND2")
    x0 = cps(vdoc, g)["in2"][0]
    assert "bubble_in2" not in shown(vdoc, g, "gate")
    set_data(vdoc, g, {"InvertIn": "01000000"})
    c = cps(vdoc, g)
    assert c["in2"][0] == pytest.approx(x0) == pytest.approx(c["in1"][0])  # same cp x as a non-inverted pin
    s = shown(vdoc, g, "gate")
    assert "bubble_in2" in s and "bubble_in1" not in s
    rs = roles("gate")
    body_left = geoxy(vdoc, g, rs.index("body_and"))[0][0]
    bub = geoxy(vdoc, g, rs.index("bubble_in2"))[0]  # ellipse row: centre x,y, A,B = end of one axis
    assert bub[0] + D / 2 == pytest.approx(body_left)  # bubble's inner edge on the body edge
    assert bub[2] == pytest.approx(body_left)
    lead = geoxy(vdoc, g, rs.index("lead_in2"))
    assert lead[0][0] == pytest.approx(c["in2"][0])  # lead starts at the cp ...
    assert lead[1][0] == pytest.approx(bub[0] - D / 2)  # ... and ends on the bubble's outer edge
    out0 = cps(vdoc, g)["out"][0]
    set_data(vdoc, g, {"InvertOut": "1"})
    assert cps(vdoc, g)["out"][0] == pytest.approx(out0)
    bo = geoxy(vdoc, g, rs.index("bubble_out"))[0]
    assert bo[0] - D / 2 == pytest.approx(geoxy(vdoc, g, rs.index("lead_out"))[0][0] - D)


def test_gate_presets_render_their_bodies(built, vdoc):
    want = {"AND2": {"body_and"}, "NAND2": {"body_and", "bubble_out"}, "OR2": {"body_or"}, "NOR2": {"body_or", "bubble_out"},
            "XOR2": {"body_or", "back_xor"}, "XNOR2": {"body_or", "back_xor", "bubble_out"}, "BUF": {"body_buf"},
            "INV": {"body_buf", "bubble_out"}}
    bodies = {"body_and", "body_or", "back_xor", "body_buf", "bubble_out"}
    for i, (name, w) in enumerate(want.items()):
        g = drop(vdoc, built[0], name, x=1 + i, y=7)
        assert shown(vdoc, g, "gate") & bodies == w, name
    inv = cps(vdoc, g)
    assert visible(inv) == ["in1", "out"]


def test_shrinking_inputs_reports_orphan_glue(built, vdoc):
    vssx = built[0]
    g1 = drop(vdoc, vssx, "AND2", x=5, data={"Inputs": "5"})
    g2 = drop(vdoc, vssx, "AND2", x=2)
    o = Ops()
    k = o.add("connect", from_shape=g2, from_cp="out", to_shape=g1, to_cp="in5")
    kid = com.apply(vdoc, o)[k]
    pg = com.read(vdoc).pages[0]
    c = next(c for c in pg.connects if c.connector_id == kid and c.to_id == g1)
    assert c.to_cp == "in5" and c.to_cp_noshow is False
    set_data(vdoc, g1, {"Inputs": "2"})
    pg = com.read(vdoc).pages[0]
    c = next(c for c in pg.connects if c.connector_id == kid and c.to_id == g1)
    assert c.to_cp == "in5" and c.to_cp_noshow is True  # still glued, to a point that is no longer shown
    assert pg.shapes[g1].user["ns_in5"] in ("1", "TRUE")


def test_right_click_action_changes_type(built, vdoc):
    g = drop(vdoc, built[0], "AND2")
    assert geo(vdoc, g)["actions"] > 10
    ps("-Cmd", "trigger", "-Path", com.to_win(vdoc), "-ShapeId", str(g), "-Row", "TypeOR")
    sh = com.read(vdoc).pages[0].shapes[g]
    assert sh.data["Type"] == "OR"
    s = shown(vdoc, g, "gate")
    assert "body_or" in s and "body_and" not in s
    ps("-Cmd", "trigger", "-Path", com.to_win(vdoc), "-ShapeId", str(g), "-Row", "Inputs4")
    assert com.read(vdoc).pages[0].shapes[g].data["Inputs"] == "4"
    assert visible(cps(vdoc, g)) == ["in1", "in2", "in3", "in4", "out"]
    ps("-Cmd", "trigger", "-Path", com.to_win(vdoc), "-ShapeId", str(g), "-Row", "Inv3")
    assert com.read(vdoc).pages[0].shapes[g].data["InvertIn"] == "00100000"
    ps("-Cmd", "trigger", "-Path", com.to_win(vdoc), "-ShapeId", str(g), "-Row", "InvOut")
    assert "bubble_out" in shown(vdoc, g, "gate")


# ---------------- ff ----------------
def test_ff_neg_edge_bubble(built, vdoc):
    f = drop(vdoc, built[0], "DFF")
    c0 = cps(vdoc, f)
    assert visible(c0) == ["clk", "d", "q"]
    assert "bubble_clk" not in shown(vdoc, f, "ff") and "clock_triangle" in shown(vdoc, f, "ff")
    set_data(vdoc, f, {"Edge": "NEG"})
    c1 = cps(vdoc, f)
    assert "bubble_clk" in shown(vdoc, f, "ff")
    assert c1["clk"] == pytest.approx(c0["clk"])  # inversion never moves the connection point
    rs = roles("ff")
    box_left = geoxy(vdoc, f, rs.index("body"))[0][0]
    bub = geoxy(vdoc, f, rs.index("bubble_clk"))[0]
    assert bub[0] + D / 2 == pytest.approx(box_left)  # bubble touches the box
    assert geoxy(vdoc, f, rs.index("lead_clk"))[1][0] == pytest.approx(bub[0] - D / 2)
    assert geo(vdoc, f)["subshapes"] == 7  # pin-name labels


def test_ff_presets_pins(built, vdoc):
    want = {"DFF": ["clk", "d", "q"], "DFF-CLR": ["clk", "clr", "d", "q"], "DFF-SET": ["clk", "d", "q", "set"],
            "DFFE": ["clk", "d", "en", "q"]}
    for i, (name, pins) in enumerate(want.items()):
        assert visible(cps(vdoc, drop(vdoc, built[0], name, x=1 + 1.5 * i, y=2))) == pins, name
    f = drop(vdoc, built[0], "DFF", x=7, y=7, data={"Outputs": "QQN", "Reset": "SYNC", "Type": "LATCH"})
    assert visible(cps(vdoc, f)) == ["clr", "d", "en", "q", "qn"]


# ---------------- sync cell ----------------
def test_sync_expand_toggles_geometry(built, vdoc):
    s = drop(vdoc, built[0], "SYNC2")
    c0 = cps(vdoc, s)
    assert sorted(c0) == ["clk", "d", "q", "rst"] and visible(c0) == ["clk", "d", "q", "rst"]
    stages = lambda: sorted(r for r in shown(vdoc, s, "sync_cell") if re.fullmatch(r"stage\d", r))
    assert stages() == []
    set_data(vdoc, s, {"Expand": "1"})
    assert stages() == ["stage1", "stage2"]
    set_data(vdoc, s, {"Stages": "3"})
    assert stages() == ["stage1", "stage2", "stage3"]
    assert cps(vdoc, s) == c0  # connection points never move or change
    set_data(vdoc, s, {"Expand": "0"})
    assert stages() == []


# ---------------- port / junction / rail ----------------
def test_port_nc_hidden_and_dir(built, vdoc):
    p = drop(vdoc, built[0], "PortIn")
    assert cps(vdoc, p)["p"][0] == pytest.approx(0.7)
    assert shown(vdoc, p, "port") == {"flag_in"}
    set_data(vdoc, p, {"Dir": "out", "Port": "init_s_n", "NC": "1"})
    sh = com.read(vdoc).pages[0].shapes[p]
    assert sh.text == "init_s_n NC"
    assert shown(vdoc, p, "port") == {"flag_out"}  # distinct outline: notched tail, wire enters at the notch
    assert cps(vdoc, p)["p"][0] == pytest.approx(0.1)
    set_data(vdoc, p, {"Hidden": "1"})
    assert shown(vdoc, p, "port") == set()


def test_junction_master_and_no_rail_master(built):
    """a branch point is the junction master (dynamic connectors glue to it); there is no rail master."""
    names = {m["name"] for m in built[1]["masters"]}
    assert "junction" in names and "rail" not in names


# ---------------- live-wave masters: structure as built ----------------
def test_wave_masters_as_built(built):
    _, man, _ = built
    by = {m["name"]: m for m in man["masters"]}
    assert {m for m in by if m.startswith("Wave") and by[m]["hidden"]} == {"WaveBlock", "WaveName", "WaveBlockPhase", "WaveLane", "WaveTail", "WaveFrame", "WaveHeader"}
    assert [p["name"] for p in by["WaveBlock"]["props"]] == ["Value", "Label", "Node"]
    assert [p["name"] for p in by["WaveFrame"]["props"]] == ["Unit", "NameCol"]       # D holds Unit / NameCol; WaveDiagram is a group of D + clk + rst_n lanes, dissolved on drop; D derives its lane registry live
    assert "Entry" not in {p["name"] for p in by["WaveBlock"]["props"]} and not {"Unit", "NameCol"} & {p["name"] for p in by["WaveLane"]["props"]}
    acts = by["WaveBlock"]["actions"]
    assert acts[:1] == ["VW"] and set(acts) == {"VW", "V0", "V1", "Vx", "Vz", "Vq", "Vd", "InsNext", "InsPrev"}
    assert by["WaveLane"]["actions"] == ["VW", "InsBelow", "InsAbove", "DelSig"]
    assert by["WaveBlock"]["cps"] == ["l", "r", "lt", "lb", "rt", "rb"]


def test_use_right_after_a_rebuild_back_to_back():
    """Root cause of the 'first run right after a stencil rebuild fails (COM setup / master not found)' flake: the build quit its own
    Visio on a fixed 800 ms sleep, so the NEXT activation raced the shutting-down process (and the just-written .vssx).  The builder
    now waits for its instance to be gone, activation retries, and the master lookup is patient: rebuild then use at once, twice."""
    d = com._tmpdir()
    before = visio_pids()
    vssx = os.path.join(d, f"rb-{uuid.uuid4().hex[:8]}.vssx")
    try:
        build.build(vssx)
        assert visio_pids() <= before, "the build left its Visio instance running when it returned"
        for _ in range(2):                                   # no pause: launch -> drop from the fresh stencil -> quit, back to back
            path = os.path.join(d, f"rbd-{uuid.uuid4().hex[:8]}.vsdx")
            pid = int(re.search(r"PID (\d+)", ps("-Cmd", "launch", "-Path", com.to_win(path))).group(1))
            try:
                g = drop(path, vssx, "WaveLane")
                assert g
            finally:
                ps("-Cmd", "quit", "-Path", com.to_win(path), "-ProcId", str(pid))
                if os.path.exists(path):
                    os.remove(path)
        assert visio_pids() <= before
    finally:
        for x in (vssx, str(build.hash_path(vssx))):
            if os.path.exists(x):
                os.remove(x)
