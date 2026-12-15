"""visiowork.vsdx core (C1): package I/O on stencil/template.vsdx, ids, master instancing, cell writing, formula constants, the
evaluator and the effective-cell comparison. No Visio."""
import re
import zipfile
import xml.etree.ElementTree as ET

import pytest

from visiowork import vsdxdump
from visiowork.vsdx import compare, formula
from visiowork.vsdx.effective import Package
from visiowork.vsdx.evaluate import EvalError, evaluate
from visiowork.vsdx.interp import Backend
from visiowork.vsdx.package import CONNECTOR, Doc
from visiowork.vsdx.xml import V, find_cell, num, set_cell


def test_template_opens_with_one_empty_page_and_every_master():
    d = Doc()
    assert len(d.pages) == 1 and d.pages[0].shapes == []
    for name in ("WaveDiagram", "Module", "Text", "PortIn", "WaveEdge"):
        mid, top, flat = d.master(name)
        assert top.tag == V + "Shape" and mid


def test_blank_document_round_trips_through_vsdxdump(tmp_path):
    d = Doc()
    out = tmp_path / "blank.vsdx"
    d.save(out)
    dd = vsdxdump.dump_vsdx(str(out))
    assert [p["shapes"] for p in dd["pages"]] == [[]]
    with zipfile.ZipFile(out) as z:
        names = z.namelist()
        assert names[0] == "[Content_Types].xml"
        # no master used, yet the document stencil holds every master of visiowork.vssx (the Shapes pane offers all of them)
        assert len([n for n in names if re.fullmatch(r"visio/masters/master\d+\.xml", n)]) == len(_vssx_masters())
        assert 'name="RecalcDocument"' in z.read("docProps/custom.xml").decode()


def test_add_page_and_size(tmp_path):
    d = Doc()
    d.page(1).set_size(24, 4.5)
    pg = d.add_page("two", 11, 8.5)
    assert pg.name == "two" and len(d.pages) == 2
    out = tmp_path / "p.vsdx"
    d.save(out)
    m = Package(str(out)).model()
    assert [p["name"] for p in m] == ["Page-1", "two"]
    assert m[0]["sheet"]["PageWidth"] == ("V", "24") and m[1]["sheet"]["PageHeight"] == ("V", "8.5")
    with zipfile.ZipFile(out) as z:
        ct = z.read("[Content_Types].xml").decode()
        assert "/visio/pages/page2.xml" in ct


def test_ids_are_per_page_and_nested_shapes_follow_their_parent():
    be = Backend()
    r = be.apply([{"kind": "drop", "ref": "r1", "master": "@S@!DFF-CLR", "page": 1, "x": 1, "y": 2},
                  {"kind": "drop", "ref": "r2", "master": "@S@!PortIn", "page": 1, "x": 3, "y": 4},
                  {"kind": "drop", "ref": "r3", "master": "@S@!PortIn", "page": 1, "x": 3, "y": 5}])
    assert r == {"r1": 1, "r2": 9, "r3": 10}            # DFF-CLR has 7 sub-shapes: ids 2..8
    pg = be.doc.page(1)
    dff, p1, p2 = pg.shapes
    assert dff.get("NameU") == "DFF-CLR" and [s.get("MasterShape") for s in dff.find(V + "Shapes")] == [str(i) for i in range(6, 13)]
    # the first instance of a master on a page carries the name, later ones inherit it
    assert p1.get("NameU") == "PortIn" and p2.get("NameU") is None
    assert find_cell(p1, "PinX").get("V") == "3" and find_cell(p1, "PinY").get("V") == "4"


def test_data_rows_follow_set_data_cell_semantics():
    be = Backend()
    be.apply([{"kind": "drop", "ref": "r1", "master": "@S@!PortIn", "page": 1, "x": 1, "y": 1,
               "data": {"Port": "din", "BkNew": 1}}])
    s = be.doc.page(1).shapes[0]
    rows = {r.get("N"): r for r in s.find(V + "Section").findall(V + "Row")}
    assert find_cell(rows["port"], "Value").get("V") == "din"          # existing master row matched case-insensitively
    new = rows["BkNew"]
    assert find_cell(new, "Value").get("V") == "1" and find_cell(new, "Value").get("U") == "STR"   # a new row is a string row
    assert find_cell(new, "Type").get("V") == "0" and find_cell(new, "LangID") is not None


@pytest.mark.parametrize("f,v,fo,u", [
    ('"abc"', "abc", None, "STR"), ('"a""b"', 'a"b', None, "STR"), ("18.4 in", 18.4, None, "IN"), ("15 pt", 15 / 72, None, "PT"),
    ("RGB(20,80,190)", "#1450be", None, None), ("1", 1, None, None), ("60%", 0.6, None, None),
    ("Width*0.5", None, "Width*0.5", None)])
def test_constant_formulas_become_values(f, v, fo, u):
    c = formula.parse(f)
    assert (c.v if not isinstance(c.v, float) else pytest.approx(c.v)) == v and c.f == fo and c.u == u


def test_evaluator():
    cells = {"Prop.port": "clk_s", "User.IsNC": 0.0, "Width": 2.0}
    r = lambda n: cells[n]
    assert evaluate('GUARD(MAX(0.7,LEN(Prop.port&IF(User.IsNC," NC",""))*0.09+0.3))', r) == pytest.approx(0.75)
    assert evaluate("3MM*2", r) == pytest.approx(6 / 25.4)
    assert evaluate("Width*0.5+1", r) == 2.0
    assert evaluate('IFERROR(Sheet.9!X,4)', lambda n: (_ for _ in ()).throw(EvalError(n))) == 4
    assert evaluate('STRSAME("a","A")', r) == 1.0
    with pytest.raises(EvalError):
        evaluate("FOO(1)", r)


def test_set_cell_keeps_schema_order_and_number_format():
    s = ET.Element(V + "Shape")
    ET.SubElement(s, V + "Text")
    set_cell(s, "PinX", 1.5)
    assert [c.tag for c in s] == [V + "Cell", V + "Text"]
    assert num(2.0) == "2" and num(0.1) == "0.1" and num(True) == "1"


def test_connector_master_is_added_on_first_connect(tmp_path):
    be = Backend()
    be.apply([{"kind": "drop", "ref": "r1", "master": "@S@!Text", "page": 1, "x": 1, "y": 1},
              {"kind": "drop", "ref": "r2", "master": "@S@!Text", "page": 1, "x": 4, "y": 1},
              {"kind": "connect", "ref": "r3", "from_shape": "r1", "from_cp": None, "to_shape": "r2", "to_cp": None}])
    out = tmp_path / "c.vsdx"
    be.finish().save(out)
    m = Package(str(out)).model()[0]
    conn = m["shapes"]["3"]
    assert conn["master"] == CONNECTOR
    assert conn["cells"]["BeginX"] == ("F", "_WALKGLUE(BegTrigger,EndTrigger,WalkPreference)")
    assert ("3", "BeginX", "9", "1", "PinX", "3") in m["connects"]
    with zipfile.ZipFile(out) as z:
        assert "NameU='Connector'" in z.read("visio/document.xml").decode().replace('"', "'")


def test_compare_sees_formula_and_value_differences(tmp_path):
    a, b = Doc(), Doc()
    for d, w in ((a, "Width*0.5"), (b, "Width*0.25")):
        be = Backend(d)
        be.apply([{"kind": "drop", "ref": "r1", "master": "@S@!Text", "page": 1, "x": 1, "y": 1, "cells": {"TxtPinX": w}}])
    b.page(1).shapes[0].find(V + "Cell").set("V", "1.5")      # PinX 1 -> 1.5 (a constant: compared by value)
    a.save(tmp_path / "a.vsdx")
    b.save(tmp_path / "b.vsdx")
    ds = compare.diff_files(str(tmp_path / "a.vsdx"), str(tmp_path / "b.vsdx"))
    assert sorted(d.cell for d in ds) == ["PinX", "TxtPinX"] and all(d.category == "unexplained" for d in ds)


def test_compare_puts_every_page_size_difference_in_the_page_category(tmp_path):
    """Pinned (generated) or not (a page no op sized, which Visio sizes when it opens the file): page size is category "page"."""
    a, b = Doc(), Doc()
    for c, v in (("PageWidth", "16.04"), ("PageHeight", "9")):
        set_cell(a.page(1).sheet, c, v)
    a.save(tmp_path / "a.vsdx")
    b.save(tmp_path / "b.vsdx")
    ds = compare.diff_files(str(tmp_path / "a.vsdx"), str(tmp_path / "b.vsdx"))
    assert sorted(d.cell for d in ds) == ["PageHeight", "PageWidth"] and {d.category for d in ds} == {"page"}


def test_evaluator_lookup():
    """Visio LOOKUP(key, list[, delimiter]): 0-based index of key in the list, -1 when it is missing, default delimiter ";",
    case-insensitive (the gate and sync-cell masters size themselves with it). Cases from Visio's documented examples."""
    cells = {"Prop.Inputs": "3", "Prop.Inputs.Format": "2;3;4;5;6;7;8"}
    r = lambda n: cells[n]
    assert evaluate("LOOKUP(Prop.Inputs,Prop.Inputs.Format)+2", r) == 3.0
    assert evaluate('LOOKUP("rat","cat;rat;;goat")', r) == 1.0
    assert evaluate('LOOKUP("","cat;rat;;goat")', r) == 2.0          # consecutive delimiters hold a null string
    assert evaluate('LOOKUP("x","a;b")', r) == -1.0
    assert evaluate('LOOKUP("a;b","a;b")', r) == -1.0                # a key holding the delimiter never matches
    assert evaluate('LOOKUP("b","a|b","|")', r) == 1.0
    assert evaluate('LOOKUP("t","cat;rat;;goat","a")', r) == 3.0      # Visio's own example
    assert evaluate('LOOKUP("b","a::b","::")', r) == 1.0             # multi-character delimiter
    assert evaluate('LOOKUP("GOAT","cat;rat;;goat")', r) == 3.0


def test_a_gate_inside_a_module_generates(tmp_path):
    """Container growth evaluates the members' sizes: a gate's height formula uses LOOKUP (schem build --via vsdx failed on it)."""
    from tests.unit.test_schem_spec import base
    from visiowork.schem import build
    from visiowork.schem.spec import SchemSpec
    from visiowork.vsdx.interp import Backend
    be = Backend(Doc())
    be.apply([{"kind": "add_page", "ref": "r0", "name": "p", "width": 11.0, "height": 8.5}], 1)
    be.apply(build.schem_ops(SchemSpec.from_dict(base())).ops, 1)
    be.finish().save(tmp_path / "g.vsdx")


def test_nested_container_keeps_both_relationships():
    """A container that is itself a member (a black box in a module) lists its members AND its own container in Relationships."""
    import xml.etree.ElementTree as ET
    be = Backend(Doc())
    be.apply([{"kind": "add_page", "ref": "r0", "name": "p", "width": 11.0, "height": 8.5}], 1)
    ops = [{"kind": "drop", "ref": "r1", "master": "visiowork.vssx!Module", "page": 1, "x": 5.0, "y": 4.0, "w": 8.0, "h": 6.0},
           {"kind": "drop", "ref": "r2", "master": "visiowork.vssx!Text", "page": 1, "x": 5.0, "y": 4.0, "w": 3.0, "h": 3.0},
           {"kind": "set_user", "ref": "r3", "shape": "r2", "user": {"msvStructureType": "Container"}},
           {"kind": "drop", "ref": "r4", "master": "visiowork.vssx!PortIn", "page": 1, "x": 4.0, "y": 4.0},
           {"kind": "container_add", "ref": "r5", "container": "r1", "shape": "r2"},
           {"kind": "container_add", "ref": "r6", "container": "r2", "shape": "r4"}]
    ids = be.apply(ops, 1)
    be.finish()
    rel = {s.get("ID"): find_cell(s, "Relationships").get("F") for s in be.doc.page(1).shapes if find_cell(s, "Relationships") is not None}
    m, b, p = str(ids["r1"]), str(ids["r2"]), str(ids["r4"])
    assert rel[m] == f"SUM(DEPENDSON(1,Sheet.{b}!SheetRef()))"
    assert rel[b] == f"SUM(DEPENDSON(4,Sheet.{m}!SheetRef()),DEPENDSON(1,Sheet.{p}!SheetRef()))"   # membership first, as Visio writes it
    assert rel[p] == f"SUM(DEPENDSON(4,Sheet.{b}!SheetRef()))"


# ---- the document stencil is complete and the visiowork stencil is docked in the Shapes pane
ROOT = __import__("pathlib").Path(__file__).resolve().parents[2]


def _vssx_masters():
    with zipfile.ZipFile(ROOT / "stencil" / "visiowork.vssx") as z:
        return {m.get("NameU") for m in ET.fromstring(z.read("visio/masters/masters.xml")).findall(V + "Master")}


def _masters(path):
    with zipfile.ZipFile(path) as z:
        return {m.get("NameU"): m.get("ID") for m in ET.fromstring(z.read("visio/masters/masters.xml")).findall(V + "Master")}


def _stencil_windows(path):
    with zipfile.ZipFile(path) as z:
        root = ET.fromstring(z.read("visio/windows.xml"))
    return root, [w for w in root.findall(V + "Window") if w.get("WindowType") == "Stencil"]


def test_generated_document_embeds_every_stencil_master_with_stable_ids(tmp_path):
    be = Backend()
    be.apply([{"kind": "drop", "ref": "r1", "master": "@S@!DFF", "page": 1, "x": 1, "y": 2}])
    out = tmp_path / "g.vsdx"
    be.doc.save(out)
    got = _masters(out)
    assert _vssx_masters() <= set(got)
    assert got == {k: v for k, v in _masters(ROOT / "stencil" / "template.vsdx").items()}     # the template's ids, unchanged
    with zipfile.ZipFile(out) as z:
        page = z.read("visio/pages/page1.xml").decode()
    assert f"Master='{got['DFF']}'" in page or f'Master="{got["DFF"]}"' in page


def test_windows_xml_docks_the_visiowork_stencil(tmp_path):
    out = tmp_path / "w.vsdx"
    Doc().save(out)
    root, st = _stencil_windows(out)
    wins = root.findall(V + "Window")
    assert wins[0].get("WindowType") == "Drawing" and wins[1] is st[0] and len(st) == 1
    w = st[0]
    assert w.get("Document") == "visiowork.vssx"                    # a bare file name, never a build-machine path
    assert w.get("ParentWindow") == wins[0].get("ID") and w.get("WindowState") == "67109889"
    assert w.find(V + "StencilGroup").text == "10" and w.find(V + "StencilGroupPos").text == "1"
    assert len({x.get("ID") for x in wins}) == len(wins)


def test_reopened_document_keeps_one_stencil_window_and_drops_absolute_paths(tmp_path):
    from visiowork.vsdx import deliver
    from visiowork.vsdx.package import with_stencil_window
    out = tmp_path / "w.vsdx"
    Doc().save(out)
    with zipfile.ZipFile(out) as z:
        xml = z.read("visio/windows.xml")
    # what a Visio SaveAs may write: the absolute path of the machine that saved it
    xml = xml.replace(b"Document='visiowork.vssx'", b"Document='C:\\Users\\me\\Downloads\\visiowork.vssx'")
    xml = xml.replace(b'Document="visiowork.vssx"', b'Document="C:\\Users\\me\\Downloads\\visiowork.vssx"')
    assert b"Downloads" in xml
    fixed = with_stencil_window(xml)
    assert b"Downloads" not in fixed and fixed.count(b"visiowork.vssx") == 1
    Doc(out, existing=True).save(out)                              # page add on an existing file
    assert len(_stencil_windows(out)[1]) == 1
    deliver.dock_stencil(out)
    assert len(_stencil_windows(out)[1]) == 1


def test_opened_pruned_document_gets_the_missing_masters(tmp_path):
    out = tmp_path / "old.vsdx"
    d = Doc()
    d.prune_masters = True                                          # a file written by an older visiowork
    Backend(d).apply([{"kind": "drop", "ref": "r1", "master": "@S@!PortIn", "page": 1, "x": 1, "y": 2}])
    d.save(out)
    assert set(_masters(out)) == {"PortIn"}
    Doc(out, existing=True).save(out)
    m = _masters(out)
    assert _vssx_masters() <= set(m) and m["PortIn"] == _masters(ROOT / "stencil" / "template.vsdx")["PortIn"]


def test_deliver_places_the_stencil_next_to_the_drawing(tmp_path, monkeypatch):
    from visiowork.vsdx import deliver
    monkeypatch.setenv("VISIOWORK_NO_VISIO", "1")
    out = tmp_path / "x.vsdx"
    deliver.write(Doc(), out)
    copy = tmp_path / "visiowork.vssx"
    assert copy.read_bytes() == (ROOT / "stencil" / "visiowork.vssx").read_bytes()
    copy.write_bytes(b"mine")                                       # the user's own copy is never overwritten
    deliver.write(Doc(), out)
    assert copy.read_bytes() == b"mine"
