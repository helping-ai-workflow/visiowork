"""Black-box sub-module instances (`submodules:` in schem.yaml, issue #14): spec validation, the ops a box emits (both backends
consume them), the generated .vsdx page, the dry-run of the generic example and the yosys cross-check of it."""
import json
import pathlib
import re
import zipfile

import jsonschema
import pytest
import yaml

from visiowork import __main__ as cli
from visiowork import audit as audit_mod
from visiowork import com
from visiowork.lint import runner
from visiowork.rtl.yosys import ModInfo, RtlInfo
from visiowork.schem import build
from visiowork.schem.spec import SchemSpec, SpecError, off_page, translate
from visiowork.sim import FakeVisio

ROOT = pathlib.Path(__file__).resolve().parents[2]
SKILL = ROOT / "skills" / "drawing-logic-schematic"
EXAMPLE = SKILL / "example-blackbox.yaml"
INSIDE = SKILL / "example-blackbox-pulse_sync.yaml"
RTL = ROOT / "tests" / "fixtures" / "rtl" / "data_sync.sv"
SCHEMA = json.loads((ROOT / "schemas" / "ops.schema.json").read_text())


def bb():
    """A parent module `top` with one black box `u_sub : leaf` wired between the parent's ports."""
    return {
        "modules": [{"inst": "top", "rect": [0.5, 0.5, 10, 6],
                     "ports": [{"port": "a", "dir": "in", "side": "left", "pos": 4},
                               {"port": "y", "dir": "out", "side": "right", "pos": 4}]}],
        "submodules": [{"inst": "u_sub", "module": "leaf", "parent": "top", "rect": [3, 2, 3, 3], "link": "leaf_page",
                        "params": "W=4",
                        "ports": [{"port": "d", "dir": "in", "side": "left", "pos": 4, "domain": "clk"},
                                  {"port": "q", "dir": "out", "side": "right", "pos": 4, "domain": "clk"}]}],
        "nets": [{"net": "a", "driver": "top.a", "sinks": ["u_sub.d"]},
                 {"net": "y", "driver": "u_sub.q", "sinks": ["top.y"]}],
    }


def ops_of(d, **kw):
    o = build.schem_ops(SchemSpec.from_dict(d), **kw)
    jsonschema.validate(json.loads(o.to_json()), SCHEMA)
    return o.ops


def the_box(ops):
    boxes = [o for o in ops if o["kind"] == "drop" and (o.get("data") or {}).get("Role") == "BlackBox"]
    assert len(boxes) == 1
    return boxes[0]


# ---------------- spec
def test_spec_reads_submodules():
    sp = SchemSpec.from_dict(bb())
    (s,) = sp.submodules
    assert (s.inst, s.module, s.parent, s.rect, s.link, s.params) == ("u_sub", "leaf", "top", (3.0, 2.0, 3.0, 3.0), "leaf_page", "W=4")
    assert [(p.port, p.dir, p.side, p.pos, p.domain) for p in s.ports] == [("d", "in", "left", 4.0, "clk"), ("q", "out", "right", 4.0, "clk")]
    kind, port, owner = sp.resolve("u_sub.d")
    assert kind == "port" and port.port == "d" and owner is s


def test_spec_without_submodules_is_unchanged():
    d = bb()
    del d["submodules"]
    d["nets"] = []
    assert SchemSpec.from_dict(d).submodules == []


@pytest.mark.parametrize("link", ["leaf_page", "page with spaces", "other.vsdx#leaf", "sub/dir/Other.VSDX#page 2"])
def test_link_formats_accepted(link):
    d = bb()
    d["submodules"][0]["link"] = link
    assert SchemSpec.from_dict(d).submodules[0].link == link


@pytest.mark.parametrize("link", ["", "  ", "other.vsdx#", "#page", "notes.txt#page", "a.vsdx#b#c"])
def test_bad_link_formats_raise(link):
    d = bb()
    d["submodules"][0]["link"] = link
    with pytest.raises(SpecError, match="link"):
        SchemSpec.from_dict(d)


@pytest.mark.parametrize("mut, what", [
    (lambda d: d["submodules"][0].update(parent="nobody"), "parent"),
    (lambda d: d["submodules"][0]["ports"].append({"port": "d", "dir": "in", "side": "left", "pos": 3}), "duplicate port"),
    (lambda d: d["submodules"][0].update(inst="top"), "duplicate inst"),
    (lambda d: d["submodules"][0]["ports"][0].update(side="right"), "left"),
    (lambda d: d["submodules"][0]["ports"][0].update(dir="sideways"), "dir"),
    (lambda d: d["submodules"][0].update(rect=[3, 2, 0, 3]), "rect"),
    (lambda d: d["submodules"][0].update(rect=[9, 2, 3, 3]), "inside"),            # sticks out of its parent
    (lambda d: d["submodules"][0].pop("module"), "module"),
    (lambda d: d["nets"].append({"net": "b", "driver": "u_sub.d", "sinks": ["top.y"]}), "input"),     # a box input drives nothing
    (lambda d: d["nets"].append({"net": "b", "driver": "top.a", "sinks": ["u_sub.q"]}), "output"),    # a box output is driven inside
    (lambda d: d.setdefault("instances", []).append({"inst": "g", "master": "AND2", "at": [4, 3], "module": "u_sub"}), "black box"),
])
def test_invalid_submodules_raise(mut, what):
    d = bb()
    mut(d)
    with pytest.raises(SpecError, match=what):
        SchemSpec.from_dict(d)


def test_translate_and_off_page_cover_submodules():
    sp = translate(SchemSpec.from_dict(bb()), 1.0, 2.0)
    s = sp.submodules[0]
    assert s.rect == (4.0, 4.0, 3.0, 3.0) and [p.pos for p in s.ports] == [6.0, 6.0]
    sp0 = SchemSpec.from_dict(bb())
    sp0.submodules[0].rect = (-1.0, 2.0, 3.0, 3.0)
    assert "submodule u_sub" in off_page(sp0)


# ---------------- ops (the same list goes to vw.ps1 and to the vsdx generator)
def test_box_ops_title_style_ports_link_and_membership():
    ops = ops_of(bb())
    box = the_box(ops)
    assert box["master"].endswith("!Text") and (box["x"], box["y"], box["w"], box["h"]) == (4.5, 3.5, 3.0, 3.0)
    assert {k: box["data"][k] for k in ("Inst", "Module", "Parent", "Link", "Params")} == \
        {"Inst": "u_sub", "Module": "leaf", "Parent": "top", "Link": "leaf_page", "Params": "W=4"}
    cells = box["cells"]
    assert cells["LinePattern"] == "1" and cells["FillPattern"] == "1" and "FillForegnd" in cells   # solid outline, light fill
    assert cells["VerticalAlign"] == "0"                                                              # title at the top
    text = [o for o in ops if o["kind"] == "set_text" and o["shape"] == box["ref"]]
    assert [t["text"] for t in text] == ["u_sub : leaf\nW=4"]
    ports = {o["data"]["Port"]: o for o in ops if o["kind"] == "drop" and (o.get("data") or {}).get("Box") == "u_sub"}
    assert set(ports) == {"d", "q"}
    assert ports["d"]["master"].endswith("!PortIn") and ports["q"]["master"].endswith("!PortOut")
    assert ports["d"]["data"]["Domain"] == "clk" and ports["d"]["data"]["Dir"] == "in"
    # the ports sit inside the box against its edges, like module ports
    assert ports["d"]["x"] == pytest.approx(3 + 0.35) and ports["q"]["x"] == pytest.approx(6 - 0.35)
    links = [o for o in ops if o["kind"] == "hyperlink"]
    assert links == [{"kind": "hyperlink", "ref": links[0]["ref"], "shape": box["ref"], "page_name": "leaf_page"}]
    parent = next(o for o in ops if o["kind"] == "drop" and o["master"].endswith("!Module"))
    members = {o["shape"] for o in ops if o["kind"] == "container_add" and o["container"] == parent["ref"]}
    assert box["ref"] in members and not {ports["d"]["ref"], ports["q"]["ref"]} & members     # the ports belong to the box
    # nets glue to the ports' OUTER ends: the wires stay outside the box
    con = {o["data"]["Net"]: o for o in ops if o["kind"] == "connect"}
    assert (con["a"]["to_shape"], con["a"]["to_cp"]) == (ports["d"]["ref"], "x")
    assert (con["y"]["from_shape"], con["y"]["from_cp"]) == (ports["q"]["ref"], "x")
    # ops order: the box is dropped after its parent container and before its ports (ports on top)
    idx = {o["ref"]: i for i, o in enumerate(ops)}
    assert idx[parent["ref"]] < idx[box["ref"]] < idx[ports["d"]["ref"]]


def test_box_is_a_container_that_holds_its_ports():
    """Dragging only the box must move its ports (and so their wires): the box is a Visio container (User.msvStructureType) whose
    members are its ports, itself a member of the parent module. Same ops for vw.ps1 and the generator."""
    ops = ops_of(bb())
    box = the_box(ops)
    ports = [o["ref"] for o in ops if o["kind"] == "drop" and (o.get("data") or {}).get("Box") == "u_sub"]
    assert [o["user"] for o in ops if o["kind"] == "set_user" and o["shape"] == box["ref"]] == [{"msvStructureType": "Container"}]
    assert sorted(o["shape"] for o in ops if o["kind"] == "container_add" and o["container"] == box["ref"]) == sorted(ports)
    idx = {o["ref"]: i for i, o in enumerate(ops)}
    su = next(o for o in ops if o["kind"] == "set_user" and o["shape"] == box["ref"])
    assert all(idx[su["ref"]] < idx[o["ref"]] for o in ops if o["kind"] == "container_add" and o["container"] == box["ref"])


def test_dry_run_box_ports_sit_on_the_box_edges(monkeypatch, tmp_path, capsys):
    """The simulator sizes ports like the master (label-dependent width), so the edge check holds in a dry run too."""
    f = FakeVisio()
    f.apply(build.schem_ops(SchemSpec.from_dict(bb()), link_pages=set()), 1)
    pg = f.doc.pages[0]
    box = next(s for s in pg.shapes.values() if s.data.get("Role") == "BlackBox")
    ports = [s for s in pg.shapes.values() if s.data.get("Box") == "u_sub"]
    assert box.id in pg.containers and {s.id for s in ports} == set(pg.containers[box.id].members)
    x0, _, x1, _ = box.bbox()
    for s in ports:
        a, _, c, _ = s.bbox()
        assert a == pytest.approx(x0) or c == pytest.approx(x1)


def _page_size(path):
    m = re.search(r"^# Page: ([\d.]+) x ([\d.]+) in", path.read_text(), re.M)
    assert m, f"{path.name}: header must give the page size (# Page: W x H in)"
    return float(m.group(1)), float(m.group(2))


@pytest.mark.parametrize("path", [EXAMPLE, INSIDE])
def test_examples_fit_their_documented_page(path):
    """The header names the page size to `page add`; every shape (title included) fits on it (no off-page shape)."""
    from visiowork.lint import common
    w, h = _page_size(path)
    f = FakeVisio()
    f.apply(build.schem_ops(SchemSpec.from_dict(yaml.safe_load(path.read_text())), link_pages=set()), 1)
    pg = f.doc.pages[0]
    pg.width, pg.height = w, h
    assert common.c005(f.doc, runner.LintCtx()) == []


def test_example_note_stays_clear_of_ports_parts_and_wires():
    """The module note at the bottom of data_sync must not sit on a port, a component or a wire's row."""
    sp = SchemSpec.from_dict(yaml.safe_load(EXAMPLE.read_text()))
    (m,) = sp.modules
    note_top = m.rect[1] + 0.2 + 0.17 * len(m.notes) + 0.08
    ports = [p.pos - 0.1 for p in m.ports] + [p.pos - 0.1 for b in sp.submodules for p in b.ports]
    parts = [i.at[1] - build.size_of(i)[1] / 2 for i in sp.instances] + [b.rect[1] for b in sp.submodules]
    rows = [build.pin_xy(sp, n.driver)[1] if n.lane is None else n.lane for n in sp.nets]
    assert min(ports + parts + rows) > note_top + 0.05


def test_box_looks_unlike_a_module():
    ops = ops_of(bb())
    box = the_box(ops)
    assert not box["master"].endswith("!Module")
    assert box["data"].get("Role") == "BlackBox"


def test_link_to_a_missing_page_keeps_the_data_but_draws_no_hyperlink():
    ops = ops_of(bb(), link_pages=set())
    assert the_box(ops)["data"]["Link"] == "leaf_page"
    assert not [o for o in ops if o["kind"] == "hyperlink"]
    assert [o for o in ops_of(bb(), link_pages={"leaf_page"}) if o["kind"] == "hyperlink"]


def test_link_to_another_file_carries_the_address():
    d = bb()
    d["submodules"][0]["link"] = "leaf.vsdx#leaf top"
    (h,) = [o for o in ops_of(d, link_pages=set()) if o["kind"] == "hyperlink"]
    assert (h["address"], h["page_name"]) == ("leaf.vsdx", "leaf top")


def test_box_without_link_or_params():
    d = bb()
    del d["submodules"][0]["link"], d["submodules"][0]["params"]
    ops = ops_of(d)
    assert not [o for o in ops if o["kind"] == "hyperlink"]
    assert [o["text"] for o in ops if o["kind"] == "set_text" and o["shape"] == the_box(ops)["ref"]] == ["u_sub : leaf"]
    assert "Link" not in the_box(ops)["data"]


def test_scope_and_offset_reach_the_box():
    sp = translate(SchemSpec.from_dict(bb()), 2.0, 1.0)
    ops = build.schem_ops(sp, scope="B").ops
    box = the_box(ops)
    assert box["data"]["Scope"] == "B" and (box["x"], box["y"]) == (6.5, 4.5)
    assert all(o["data"].get("Scope") == "B" for o in ops if o["kind"] == "drop" and (o.get("data") or {}).get("Box"))


def test_hidden_box_port_goes_to_omit():
    d = bb()
    d["submodules"][0]["ports"].append({"port": "dbg", "dir": "out", "side": "right", "pos": 3, "hidden": True})
    ops = ops_of(d)
    box = the_box(ops)
    assert any(o["kind"] == "set_data" and o["shape"] == box["ref"] and o["data"] == {"Omit": "dbg"} for o in ops)
    assert "dbg" not in {(o.get("data") or {}).get("Port") for o in ops if o["kind"] == "drop"}


def test_hyperlink_op_with_an_address_in_the_simulator():
    from visiowork.ops import Ops
    o = Ops()
    r = o.add("drop", master="visiowork.vssx!Text", page=1, x=1, y=1)
    o.add("hyperlink", shape=r, page_name="elsewhere", address="other.vsdx")    # no such page here: another file
    f = FakeVisio()
    f.apply(o, 1)
    assert [s.link for s in f.doc.pages[0].shapes.values()] == ["elsewhere"]


# ---------------- dry run (simulator) and the generated .vsdx page
def _dry(spec_path, monkeypatch, tmp_path, capsys, rtl=None, extra=()):
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path))
    if rtl is not None:
        monkeypatch.setattr(audit_mod, "rtl_from_args", lambda ap, a: rtl)
    rc = cli.main(["schem", "build", "--spec", str(spec_path), "--dry-run", *extra])
    out = capsys.readouterr().out
    return rc, yaml.safe_load(out[out.index("status:"):])


def test_example_dry_run_passes_without_rtl(monkeypatch, tmp_path, capsys):
    for p in (EXAMPLE, INSIDE):
        rc, rep = _dry(p, monkeypatch, tmp_path, capsys)
        assert rc == 0 and rep["errors"] == 0, rep


def _example_rtl():
    """What yosys reports for tests/fixtures/rtl/data_sync.sv, top data_sync (see test_yosys_cross_check_of_the_example)."""
    top = ModInfo("data_sync", {"clk_s": "input", "rst_s_n": "input", "load": "input", "din": "input", "clk_d": "input",
                                "rst_d_n": "input", "dout": "output", "valid": "output"}, {"W": 8},
                  {"clk_s", "rst_s_n", "load", "din", "clk_d", "rst_d_n", "dout", "valid", "pulse_d"},
                  {"u_event": {"clk_s": {"clk_s"}, "rst_s_n": {"rst_s_n"}, "pulse_s": {"load"}, "clk_d": {"clk_d"},
                               "rst_d_n": {"rst_d_n"}, "pulse_d": {"pulse_d", "valid"}}})
    sub = ModInfo("$paramod\\pulse_sync\\STAGES=s32'00000000000000000000000000000010",
                  {"clk_s": "input", "rst_s_n": "input", "pulse_s": "input", "clk_d": "input", "rst_d_n": "input", "pulse_d": "output"},
                  {"STAGES": 2}, {"clk_s", "rst_s_n", "pulse_s", "clk_d", "rst_d_n", "pulse_d", "toggle_s", "sync_d", "toggle_d"})
    return RtlInfo({"data_sync": top, "data_sync.u_event": sub})


def test_example_dry_run_cross_checks_the_box(monkeypatch, tmp_path, capsys):
    rc, rep = _dry(EXAMPLE, monkeypatch, tmp_path, capsys, _example_rtl())
    assert rc == 0 and rep["errors"] == 0, rep
    rules = {v["rule"] for v in rep["violations"]}
    assert not rules & {"S007", "S008", "S009", "S016"}, rep


def test_wrong_box_port_name_is_caught(monkeypatch, tmp_path, capsys):
    d = yaml.safe_load(EXAMPLE.read_text())
    d["submodules"][0]["ports"][0]["port"] = "pulse_x"
    for n in d["nets"]:
        n["sinks"] = ["u_event.pulse_x" if s == "u_event.pulse_s" else s for s in n["sinks"]]
    p = tmp_path / "bad.yaml"
    p.write_text(yaml.safe_dump(d))
    rc, rep = _dry(p, monkeypatch, tmp_path, capsys, _example_rtl())
    s7 = [v for v in rep["violations"] if v["rule"] == "S007"]
    assert rc == 1 and s7 and all(v["severity"] == "error" for v in s7)
    msgs = " ".join(v["message"] for v in s7)
    assert "u_event" in msgs and "pulse_x" in msgs and "pulse_s" in msgs


@pytest.fixture
def vsdx_env(monkeypatch, tmp_path):
    monkeypatch.setenv("VISIOWORK_NO_VISIO", "1")
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path / "out"))
    for n in ("apply", "read", "export_png", "page_names", "attach"):
        monkeypatch.setattr(com, n, lambda *a, _n=n, **k: pytest.fail(f"com.{_n} called on the vsdx path"))
    return tmp_path


def test_generated_page_has_the_box_its_ports_glued_nets_and_the_link(vsdx_env, capsys):
    from visiowork.vsdx.read import read
    doc = str(vsdx_env / "bb.vsdx")
    assert cli.main(["page", "add", "--doc", doc, "--name", "pulse_sync", "--width", "18", "--height", "7"]) == 0
    assert cli.main(["page", "add", "--doc", doc, "--name", "data_sync", "--width", "11.5", "--height", "7"]) == 0
    assert cli.main(["schem", "build", "--doc", doc, "--spec", str(INSIDE), "--page", "1"]) == 0
    assert cli.main(["schem", "build", "--doc", doc, "--spec", str(EXAMPLE), "--page", "2"]) == 0
    pg = read(doc).pages[1]
    (box,) = [s for s in pg.shapes.values() if s.data.get("Role") == "BlackBox"]
    assert box.master == "Text" and box.text == "u_event : pulse_sync\nSTAGES=2"
    assert box.link == "pulse_sync"
    assert box.size == pytest.approx((2.6, 2.8)) and box.pin == pytest.approx((4.8, 4.6))
    ports = {s.data.get("Port", s.data.get("port")): s for s in pg.shapes.values() if s.data.get("Box") == "u_event"}  # Visio row: `port`
    assert set(ports) == {"pulse_s", "clk_s", "rst_s_n", "clk_d", "rst_d_n", "pulse_d"}
    x0, y0, x1, y1 = box.bbox()
    for s in ports.values():                     # every port inside the box, on its edge
        a, b, c, d = s.bbox()
        assert x0 - 1e-6 <= a and c <= x1 + 1e-6 and y0 <= b and d <= y1
        assert a == pytest.approx(x0) or c == pytest.approx(x1)
    glued = {}
    for c in pg.connects:
        if c.to_id in {s.id for s in ports.values()}:
            glued[next(p for p, s in ports.items() if s.id == c.to_id)] = (pg.shapes[c.connector_id].data["Net"], c.to_cp)
    assert glued == {"pulse_s": ("load", "x"), "clk_s": ("clk_s", "x"), "rst_s_n": ("rst_s_n", "x"), "clk_d": ("clk_d", "x"),
                     "rst_d_n": ("rst_d_n", "x"), "pulse_d": ("pulse_d", "x")}
    parent = next(s for s in pg.shapes.values() if s.master == "Module")
    assert box.id in pg.containers[parent.id].members
    # the box is a container nested in the parent and holds its ports: one drag of the box moves them (and their wires)
    assert box.id in pg.containers and {s.id for s in ports.values()} <= set(pg.containers[box.id].members)
    assert box.user.get("msvStructureType") == "Container"
    import xml.etree.ElementTree as ET
    from visiowork.vsdx.xml import V
    with zipfile.ZipFile(doc) as z:
        root = ET.fromstring(z.read("visio/pages/page2.xml"))
    el = next(e for e in root.iter(V + "Shape") if e.get("ID") == str(box.id))
    f = next(c.get("F") for c in el.findall(V + "Cell") if c.get("N") == "Relationships")
    assert f.startswith(f"SUM(DEPENDSON(4,Sheet.{parent.id}!SheetRef()),DEPENDSON(1,")     # member of the parent first, then its ports (Visio order)


def test_generated_page_without_the_link_target_skips_the_hyperlink(vsdx_env, capsys):
    from visiowork.vsdx.read import read
    doc = str(vsdx_env / "bb.vsdx")
    assert cli.main(["page", "add", "--doc", doc, "--name", "data_sync", "--width", "11.5", "--height", "7"]) == 0
    assert cli.main(["schem", "build", "--doc", doc, "--spec", str(EXAMPLE), "--page", "1"]) == 0
    assert "pulse_sync" in capsys.readouterr().out          # a note names the missing link target
    (box,) = [s for s in read(doc).pages[0].shapes.values() if s.data.get("Role") == "BlackBox"]
    assert box.link is None and box.data["Link"] == "pulse_sync"


def test_generated_link_to_another_file(vsdx_env, tmp_path):
    from visiowork.vsdx.interp import Backend
    from visiowork.vsdx.package import Doc
    d = bb()
    d["submodules"][0]["link"] = "leaf.vsdx#leaf top"
    be = Backend(Doc())
    be.apply([{"kind": "add_page", "ref": "r0", "name": "top", "width": 11.0, "height": 7.0}], 1)
    be.apply(build.schem_ops(SchemSpec.from_dict(d), link_pages=set()).ops, 1)
    out = tmp_path / "x.vsdx"
    be.finish().save(out)
    with zipfile.ZipFile(out) as z:
        page = z.read("visio/pages/page1.xml").decode()
    assert "leaf.vsdx" in page and "leaf top" in page


# ---------------- yosys cross-check of the example (needs yosys)
@pytest.mark.yosys
def test_yosys_cross_check_of_the_example(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path))
    rtl = ["--rtl-files", str(RTL)]
    rc = cli.main(["schem", "build", "--spec", str(EXAMPLE), "--dry-run", *rtl, "--top", "data_sync"])
    out = capsys.readouterr().out
    rep = yaml.safe_load(out[out.index("status:"):])
    assert rc == 0 and rep["errors"] == 0, rep
    assert not {v["rule"] for v in rep["violations"]} & {"S007", "S009", "S016"}, rep
    rc = cli.main(["schem", "build", "--spec", str(INSIDE), "--dry-run", *rtl, "--top", "pulse_sync"])
    out = capsys.readouterr().out
    rep = yaml.safe_load(out[out.index("status:"):])
    assert rc == 0 and rep["errors"] == 0 and not {v["rule"] for v in rep["violations"]} & {"S007", "S008", "S009"}, rep


@pytest.mark.yosys
def test_yosys_catches_a_wrong_box_port_and_a_missing_box(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path))
    d = yaml.safe_load(EXAMPLE.read_text())
    d["submodules"][0]["ports"][0]["port"] = "pulse_x"
    for n in d["nets"]:
        n["sinks"] = ["u_event.pulse_x" if s == "u_event.pulse_s" else s for s in n["sinks"]]
    p = tmp_path / "bad.yaml"
    p.write_text(yaml.safe_dump(d))
    assert cli.main(["schem", "build", "--spec", str(p), "--dry-run", "--rtl-files", str(RTL), "--top", "data_sync"]) == 1
    out = capsys.readouterr().out
    rep = yaml.safe_load(out[out.index("status:"):])
    assert any(v["rule"] == "S007" and "pulse_x" in v["message"] for v in rep["violations"])
    # the sub-IP neither drawn as a box nor expanded: a warning names it
    d = yaml.safe_load(EXAMPLE.read_text())
    del d["submodules"]
    d["nets"] = [n for n in d["nets"] if not any(x.startswith("u_event.") for x in [n["driver"], *n["sinks"]])]
    p.write_text(yaml.safe_dump(d))
    cli.main(["schem", "build", "--spec", str(p), "--dry-run", "--rtl-files", str(RTL), "--top", "data_sync"])
    out = capsys.readouterr().out
    rep = yaml.safe_load(out[out.index("status:"):])
    assert any(v["rule"] == "S016" and "u_event" in v["message"] for v in rep["violations"])


def test_module_expand_lists_sub_ips_drawn_flattened():
    """`expand:` on a module = RTL sub-module instances whose contents are drawn in this module (S016 then does not warn)."""
    d = bb()
    d["modules"][0]["expand"] = ["u_x", "u_y"]
    assert SchemSpec.from_dict(d).modules[0].expand == ["u_x", "u_y"]
    ops = ops_of(d)
    parent = next(o for o in ops if o["kind"] == "drop" and o["master"].endswith("!Module"))
    assert any(o["kind"] == "set_data" and o["shape"] == parent["ref"] and o["data"] == {"Expand": "u_x,u_y"} for o in ops)
    d["modules"][0]["expand"] = ["u_sub"]                # a sub-IP is either a black box or expanded, not both
    with pytest.raises(SpecError, match="expand"):
        SchemSpec.from_dict(d)
