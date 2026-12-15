"""Live-Visio schematic tests: Module container master + schem builder (committed stencil/visiowork.vssx)."""
import pytest

from tests.visio.test_stencil import geo, ps, roles, vdoc, visio_pids  # noqa: F401  (vdoc is a fixture)
from visiowork import com
from visiowork.ops import Ops
from visiowork.schem import build
from visiowork.schem.spec import SchemSpec
from visiowork.stencil import build as sbuild

pytestmark = pytest.mark.visio
VSSX = sbuild.local_vssx()


def spec_dict():
    return {
        "modules": [{"inst": "u_m", "rect": [1, 1, 9, 6], "domain_hint": "clk_d",
                     "ports": [{"port": "a", "dir": "in", "side": "left", "pos": 3},
                               {"port": "clk", "dir": "in", "side": "left", "pos": 5.5},
                               {"port": "y", "dir": "out", "side": "right", "pos": 3},
                               {"port": "tst", "dir": "in", "side": "left", "pos": 2, "nc": True},
                               {"port": "dbg", "dir": "out", "side": "right", "pos": 2, "hidden": True}]}],
        "instances": [
            {"inst": "u_m.g1", "master": "AND2", "at": [3.5, 3.3], "domain": "clk_d", "module": "u_m"},
            {"inst": "u_m.f1", "master": "DFF", "at": [6, 3], "domain": "clk_d", "module": "u_m"},
            {"inst": "u_m.f2", "master": "DFF", "at": [6, 4.6], "domain": "clk_d", "module": "u_m"},
            {"inst": "u_m.f3", "master": "DFF", "at": [7.9, 5.8], "domain": "clk_d", "module": "u_m"},
        ],
        "nets": [
            {"net": "a", "driver": "u_m.a", "sinks": ["u_m.g1.in1"]},
            {"net": "n1", "driver": "u_m.g1.out", "sinks": ["u_m.f1.d", "u_m.f2.d"]},
            {"net": "q1", "driver": "u_m.f1.q", "sinks": ["u_m.y"]},
            {"net": "clk", "driver": "u_m.clk", "sinks": ["u_m.f1.clk", "u_m.f2.clk", "u_m.f3.clk"], "taps": {"u_m.f2.clk": 4.9}},
        ],
    }


def draw(vdoc):
    o = build.schem_ops(SchemSpec.from_dict(spec_dict()), 1, VSSX)
    refs = com.apply(vdoc, o)
    return o, refs, com.read(vdoc).pages[0]


def test_module_master_is_container(vdoc):
    o = Ops()
    r = o.add("drop", master=f"{VSSX}!Module", page=1, x=5, y=4, w=6, h=3, data={"Inst": "u_x", "Title": "u_x（clk_d）"})
    refs = com.apply(vdoc, o)
    pg = com.read(vdoc).pages[0]
    sid = refs[r]
    assert pg.containers[sid].kind == "plain"
    s = pg.shapes[sid]
    assert s.size == pytest.approx((6, 3), abs=1e-3) and s.pin == pytest.approx((5, 4), abs=1e-3)
    assert s.data["Inst"] == "u_x" and s.data["Title"] == "u_x（clk_d）"


def test_module_heading_follows_title(vdoc):
    """The heading sub-shape shows Shape Data Title on a dropped instance (not the master's default), and follows edits; ASCII titles: the PowerShell pipe is not UTF-8."""
    o = Ops()
    first = o.add("drop", master=f"{VSSX}!Module", page=1, x=3, y=3, w=3, h=2, data={"Title": "u_first"})
    second = o.add("drop", master=f"{VSSX}!Module", page=1, x=9, y=3, w=3, h=2, data={"Title": "u_rx (clk_d / rst_d_n)"})
    refs = com.apply(vdoc, o)

    def heading(sid):
        return ps("-Cmd", "subtext", "-Path", com.to_win(vdoc), "-ShapeId", str(sid), "-Row", "2")

    assert heading(refs[first]) == "u_first"
    assert heading(refs[second]) == "u_rx (clk_d / rst_d_n)"      # ids differ from the master's: the reference was re-targeted
    o = Ops()
    o.add("set_data", shape=refs[first], data={"Title": "u_renamed"})
    com.apply(vdoc, o)
    assert heading(refs[first]) == "u_renamed" and heading(refs[second]) == "u_rx (clk_d / rst_d_n)"


def test_schem_every_connector_glued_both_ends(vdoc):
    o, refs, pg = draw(vdoc)
    conns = [s for s in pg.shapes.values() if s.one_d]
    n_connect = sum(1 for op in o.ops if op["kind"] == "connect")
    assert len(conns) == n_connect == 1 + 3 + 1 + 5          # single, junction net (3), single, trunk with 2 junctions (3 + 2 drops)
    glued = {}
    for c in pg.connects:
        glued.setdefault(c.connector_id, {})[c.end] = c
    for s in conns:
        assert set(glued.get(s.id, {})) == {"begin", "end"}, f"connector {s.id} is not glued on both ends"
        assert all(not c.to_cp_noshow and c.to_cp for c in glued[s.id].values())
    assert {s.data["Net"] for s in conns} == {"a", "n1", "q1", "clk"}
    assert {s.data["Primary"] for s in conns if s.data["Net"] == "n1" and s.data["Primary"]} == {"u_m.f1.d"}    # the main line: the first of two equally far sinks


def test_members_inside_module_container(vdoc):
    o, refs, pg = draw(vdoc)
    mod = next(s for s in pg.shapes.values() if s.master == "Module")
    members = set(pg.containers[mod.id].members)
    boxes = [s for s in pg.shapes.values() if not s.one_d and s.id != mod.id and s.id in set(refs.values())]  # not the fixture's own shape
    assert {s.master for s in boxes} == {"PortIn", "PortOut", "AND2", "DFF", "junction"}          # no rail shapes any more
    assert len(boxes) == 4 + 1 + 3 + 3  # ports a clk tst y, g1, f1 f2 f3, a junction on n1 and two on clk
    assert not any(s.data.get("port", s.data.get("Port")) == "dbg" for s in boxes)          # hidden port not drawn
    assert mod.data["Omit"] == "dbg"
    x0, y0 = mod.pin[0] - mod.size[0] / 2, mod.pin[1] - mod.size[1] / 2
    x1, y1 = x0 + mod.size[0], y0 + mod.size[1]
    for s in boxes:
        assert s.id in members, f"{s.master} {s.data} is not a member of the module container"
        assert x0 - 1e-3 <= s.pin[0] - s.size[0] / 2 and s.pin[0] + s.size[0] / 2 <= x1 + 1e-3, s.master
        assert y0 - 1e-3 <= s.pin[1] - s.size[1] / 2 and s.pin[1] + s.size[1] / 2 <= y1 + 1e-3, s.master
    # Visio reads the port-name row back as "port" (row-name case of the Port master): compare case-insensitively
    pname = lambda s: next((v for k, v in s.data.items() if k.lower() == "port"), None)
    nc = next(s for s in boxes if pname(s) == "tst")
    assert nc.data["NC"] == "1"


# ---------------- reference appearance ----------------
import re as _re

from visiowork.lint import runner
from visiowork.stencil.build import load_theme

_THEME = load_theme()
_RULES = str(__import__("pathlib").Path(__file__).parents[2] / "skills" / "drawing-logic-schematic" / "rules.yaml")


def _rgb(s):
    return _re.sub(r"\s", "", s)


def _cell(vdoc, sid, cell, row=""):
    args = ["-Cmd", "cell", "-Path", com.to_win(vdoc), "-ShapeId", str(sid), "-Cell", cell]
    return ps(*args, *(["-Row", str(row)] if row else []))


def _pt(s):
    return float(s.split()[0])


def _ends(pg):
    ends = {}
    for c in pg.connects:
        ends.setdefault(c.connector_id, {})[c.end] = c
    return ends


def _orthogonal(verts, tol=0.02):
    return all(abs(a[0] - b[0]) <= tol or abs(a[1] - b[1]) <= tol for a, b in zip(verts, verts[1:]))


def _check_net_wires(pg, nets=("clk", "n1", "a", "q1")):
    """Every connector of the nets: dynamic, glued on both ends, orthogonal route that really ends at the glued pins."""
    ends = _ends(pg)
    seen = 0
    for cid, s in pg.shapes.items():
        if not (s.one_d and s.data.get("Net") in nets):
            continue
        seen += 1
        assert s.dynamic is True, f"connector {cid} is not a dynamic connector"
        assert set(ends.get(cid, {})) == {"begin", "end"}, f"connector {cid} lost a glue"
        assert s.verts and _orthogonal(s.verts), f"connector {cid} ({s.data['Net']}) is not orthogonal: {s.verts}"
        for end, v in (("begin", s.verts[0]), ("end", s.verts[-1])):
            c = ends[cid][end]
            assert (v[0] - c.x) ** 2 + (v[1] - c.y) ** 2 < 0.02 ** 2, f"connector {cid}: route {end} {v} is off the glued pin {(c.x, c.y)}"
    assert seen
    return seen


def test_clock_net_runs_through_a_junction_of_dynamic_connectors(vdoc):
    o, refs, pg = draw(vdoc)
    conns = [s for s in pg.shapes.values() if s.one_d and s.data.get("Net") == "clk"]
    assert len(conns) == 5 and all(c.data["Role"] == "clock" and _rgb(c.style["LineColor"]) == _rgb(_THEME["net"]["roles"]["clock"])
                                   and _pt(c.style["LineWeight"]) == pytest.approx(_pt(_THEME["net"]["weight"])) for c in conns)
    junc = [s for s in pg.shapes.values() if s.master == "junction" and s.data.get("Net") == "clk"]
    assert len(junc) == 2
    ends = _ends(pg)
    for j in junc:
        assert len([c for c in conns if j.id in (ends[c.id]["begin"].to_id, ends[c.id]["end"].to_id)]) == 3      # never a 2-line junction
        assert j.pin[1] == pytest.approx(5.5, abs=2e-3)             # on the port's row (the trunk)
    _check_net_wires(pg)
    assert not [s for s in pg.shapes.values() if s.master == "rail"]


def test_lint_net_structure_is_clean_for_the_built_drawing(vdoc):
    draw(vdoc)
    rep = runner.run(com.read(vdoc), [_RULES])
    bad = [v for v in rep.violations if v.rule in ("S001", "S003", "S004", "S012", "S013", "S015", "C002")]
    assert bad == []


def test_moving_components_in_x_and_y_reroutes_every_wire_orthogonally(vdoc):
    """User requirement: when a human moves a component its wires re-route by themselves. Moves (COM PinX / PinY, like a drag) a sink in X
    and another in Y, then a bigger move: every connector of the nets stays glued, dynamic and orthogonal (no diagonal, no snake)."""
    o, refs, pg = draw(vdoc)
    f1, f2 = (next(s.id for s in pg.shapes.values() if s.data.get("Inst") == i) for i in ("u_m.f1", "u_m.f2"))
    n = _check_net_wires(pg)
    for sid, cell, val in ((f1, "PinX", "6.6 in"), (f2, "PinY", "5.2 in")):
        ps("-Cmd", "setcell", "-Path", com.to_win(vdoc), "-ShapeId", str(sid), "-Cell", cell, "-Row", val)
    pg2 = com.read(vdoc).pages[0]
    assert _check_net_wires(pg2) == n
    assert not [v for v in runner.run(com.read(vdoc), [_RULES]).violations if v.rule in ("S012", "S013")]
    for sid, cell, val in ((f1, "PinY", "1.7 in"), (f2, "PinX", "4.4 in")):                 # a larger move, both axes
        ps("-Cmd", "setcell", "-Path", com.to_win(vdoc), "-ShapeId", str(sid), "-Cell", cell, "-Row", val)
    assert _check_net_wires(com.read(vdoc).pages[0]) == n


def test_net_role_inferred_and_colored(vdoc):
    d = spec_dict()
    d["nets"].append({"net": "rst_n", "driver": "u_m.a", "sinks": ["u_m.f1.d"]})
    d["nets"].append({"net": "en", "role": "enable", "driver": "u_m.y", "sinks": ["u_m.f2.d"]})
    o = build.schem_ops(SchemSpec.from_dict(d), 1, VSSX)
    com.apply(vdoc, o)
    pg = com.read(vdoc).pages[0]
    by = {}
    for s in pg.shapes.values():
        if s.one_d and s.data.get("Net"):
            by.setdefault(s.data["Net"], set()).add((s.data["Role"], _rgb(s.style["LineColor"])))
    roles = _THEME["net"]["roles"]
    assert by["clk"] == {("clock", _rgb(roles["clock"]))}
    assert by["rst_n"] == {("reset", _rgb(roles["reset"]))}
    assert by["en"] == {("enable", _rgb(roles["enable"]))}
    assert by["n1"] == {("data", _rgb(roles["data"]))}


def test_module_dashed_tinted_titled(vdoc):
    o, refs, pg = draw(vdoc)
    mod = next(s for s in pg.shapes.values() if s.master == "Module")
    blue = next(x for x in _THEME["domains"] if x["key"] == "blue")
    assert mod.data["DomainColor"] == "blue"
    assert _cell(vdoc, mod.id, "LinePattern", 1) == str(_THEME["module"]["line_pattern"])      # dashed body
    assert _rgb(_cell(vdoc, mod.id, "LineColor", 1)) == _rgb(blue["rgb"])
    assert _rgb(_cell(vdoc, mod.id, "FillForegnd", 1)) == _rgb(blue["fill"])
    assert _cell(vdoc, mod.id, "FillPattern", 1) == "1"
    assert _rgb(_cell(vdoc, mod.id, "Char.Color", 2)) == _rgb(blue["rgb"])                      # heading, same colour
    assert _pt(_cell(vdoc, mod.id, "Char.Size", 2)) == _pt(_THEME["module"]["title_size"])
    assert _cell(vdoc, mod.id, "Para.HorzAlign", 2) == "0"                                     # top-left
    assert ps("-Cmd", "subtext", "-Path", com.to_win(vdoc), "-ShapeId", str(mod.id), "-Row", "2").startswith("u_m")


def test_page_title_and_module_notes(vdoc):
    d = spec_dict()
    d["title"] = "Pulse sync (toggle)"
    d["modules"][0]["notes"] = ["line one", "line two"]
    o = build.schem_ops(SchemSpec.from_dict(d), 1, VSSX)
    refs = com.apply(vdoc, o)
    doc = com.read(vdoc)
    pg = doc.pages[0]
    texts = [s for s in pg.shapes.values() if s.master == "Text"]
    assert len(texts) == 2
    title = next(s for s in texts if "Pulse" in s.text)
    note = next(s for s in texts if "line one" in s.text)
    assert "line two" in note.text
    mod = next(s for s in pg.shapes.values() if s.master == "Module")
    green_or_blue = next(x for x in _THEME["domains"] if x["key"] == mod.data["DomainColor"])
    assert _pt(_cell(vdoc, title.id, "Char.Size")) == _pt(_THEME["text"]["title_size"])
    assert _pt(_cell(vdoc, note.id, "Char.Size")) == _pt(_THEME["text"]["note_size"])
    assert _rgb(_cell(vdoc, note.id, "Char.Color")) == _rgb(green_or_blue["rgb"])                # same colour as the domain
    assert title.pin[1] > mod.pin[1] + mod.size[1] / 2                                           # page head
    assert note.pin[1] < mod.pin[1]                                                              # container bottom
    assert note.id in pg.containers[mod.id].members
    assert mod.size[1] == pytest.approx(6, abs=0.01)                                            # the notes do not stretch the container (width: Visio pads edge ports, pre-existing)
    rep = runner.run(doc, [_RULES])
    assert not any({title.id, note.id} & set(v.shape_ids) for v in rep.violations)               # plain text: never linted


def test_s010_crooked_data_path_warns(vdoc):
    """The fixture's port a (y 3.0) -> g1.in1 (y 3.4) data line is crooked; reset / clock lines are never data paths. (Negative cases: unit tests.)"""
    o, refs, pg = draw(vdoc)
    rep = runner.run(com.read(vdoc), [_RULES])
    s10 = [v for v in rep.violations if v.rule == "S010"]
    assert s10 and all(v.severity == "warn" for v in s10)
    assert any("'a'" in v.message for v in s10) and not any("n1" in v.message for v in s10)
    assert not any("clk" in v.message for v in s10)


def test_drops_into_vertical_entry_pins_are_one_straight_vertical_segment(vdoc):
    """A junction dropped at a set pin's X feeds it with ONE straight vertical segment (2 vertices); the trunk's own end is an L ending vertically."""
    d = spec_dict()
    d["instances"] += [{"inst": f"u_m.s{k}", "master": "DFF-SET", "at": [2.5 + 1.9 * k, 1.9], "module": "u_m"} for k in range(4)]
    d["nets"].append({"net": "rst_n", "driver": "u_m.a", "sinks": [f"u_m.s{k}.set" for k in range(4)], "lane": 3.0})
    o = build.schem_ops(SchemSpec.from_dict(d), 1, VSSX)
    com.apply(vdoc, o)
    pg = com.read(vdoc).pages[0]
    rst = [s for s in pg.shapes.values() if s.one_d and s.data.get("Net") == "rst_n"]
    assert len(rst) == 1 + 2 * 3
    ends = _ends(pg)
    drops = 0
    for s in rst:
        tgt = pg.shapes[ends[s.id]["end"].to_id]
        if tgt.master == "junction":
            continue
        assert abs(s.verts[-1][0] - s.verts[-2][0]) < 0.01, f"connector {s.id}: the last segment is not a vertical drop"
        if pg.shapes[ends[s.id]["begin"].to_id].master == "junction" and ends[s.id]["begin"].to_cp == "c" and len(s.verts) == 2:
            drops += 1
    assert drops == 3                                                   # the three junction drops are one straight segment each
    rep = runner.run(com.read(vdoc), [_RULES])
    assert not [v for v in rep.violations if v.rule == "S011"]
