"""What a reader that never recalculates (draw.io's importer, LibreOffice, converters) finds in a generated file: the STORED values
of a page built from the ops of a tests/fixtures/vsdx_ref document against the values Visio stored in that document."""
import json
import math
import pathlib
import re
import xml.etree.ElementTree as ET
import zipfile

import pytest

from visiowork import __main__ as cli
from visiowork import check as C
from visiowork.vsdx import read as vread
from visiowork.vsdx.effective import Package, raw_cells
from visiowork.vsdx.interp import generate_from_ops_json
from visiowork.vsdx.read import _values
from visiowork.vsdx.recalc import recalc
from visiowork.vsdx.xml import V, find_cell

ROOT = pathlib.Path(__file__).resolve().parents[2]
REF = ROOT / "tests" / "fixtures" / "vsdx_ref"
BLOCK = ROOT / "skills" / "drawing-block-diagram"
# sections whose rows Visio identifies by index, not by name (every row of them in the Visio-saved fixtures carries IX and no N)
INDEXED = ("Field", "Character", "Paragraph", "Tabs", "Scratch", "Layer", "Geometry")


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    """name -> path of the document generated from the fixture's ops (built once)."""
    d, done = tmp_path_factory.mktemp("built"), {}

    def get(name):
        if name not in done:
            doc = generate_from_ops_json(str(REF / name / "ops.json"))
            recalc(doc)
            done[name] = str(d / f"{name}.vsdx")
            doc.save(done[name])
        return done[name]
    return get


def stored(path, page=1):
    """{shape id: {cell: stored V}} of a page: the shape's own V, else the one its master stores (no formula is evaluated)."""
    pkg = Package(str(path))
    return {s.get("ID"): _values(pkg, s, mid) for s, _p, mid in pkg.page_shapes(page)}


def master_of(path, page=1):
    pkg = Package(str(path))
    return {s.get("ID"): pkg.masters[s.get("Master")][0] for s, _p, _m in pkg.page_shapes(page) if s.get("Master")}


def rows(path):
    """(section, row element) of every page row of a package."""
    with zipfile.ZipFile(path) as z:
        for n in z.namelist():
            if re.fullmatch(r"visio/pages/page\d+\.xml", n):
                for sec in ET.fromstring(z.read(n)).iter(V + "Section"):
                    for r in sec.findall(V + "Row"):
                        yield sec.get("N"), r


# ---- 1. rows are keyed the way Visio keys them
@pytest.mark.parametrize("name", ["schem_sync2", "wave_small", "wave_two", "block_small"])
def test_visio_keys_these_sections_by_index(name):
    """The authority: what Visio wrote."""
    assert [(s, r.attrib) for s, r in rows(REF / name / "ref.vsdx") if s in INDEXED and (r.get("N") or r.get("IX") is None)] == []


@pytest.mark.parametrize("name", ["schem_sync2", "wave_small", "wave_two", "block_small"])
def test_generated_rows_of_an_indexed_section_carry_ix(built, name):
    assert [(s, r.attrib) for s, r in rows(built(name)) if s in INDEXED and (r.get("N") or r.get("IX") is None)] == []


def test_port_field_row_is_stored_as_visio_stores_it(built):
    def fields(path):
        with zipfile.ZipFile(path) as z:
            root = ET.fromstring(z.read("visio/pages/page1.xml"))
        return {s.get("ID"): [(r.attrib, find_cell(r, "Value").get("V")) for sec in s.findall(V + "Section") if sec.get("N") == "Field"
                              for r in sec.findall(V + "Row")] for s in root.iter(V + "Shape") if s.get("Master")}
    ref, gen = fields(REF / "schem_sync2" / "ref.vsdx"), fields(built("schem_sync2"))
    ports = [i for i, m in master_of(built("schem_sync2")).items() if m.startswith("Port")]
    assert len(ports) == 5
    for i in ports:
        assert gen[i] == ref[i] and gen[i][0][0] == {"IX": "0"}


def test_an_unnamed_connection_row_of_the_master_keeps_its_index(built):
    """A Module's connection points have no name in the master (Row_1, Row_2 are only how a formula spells them)."""
    assert [r.attrib for s, r in rows(built("schem_sync2")) if s == "Connection" and re.fullmatch(r"Row_\d+", r.get("N") or "")] == []
    ref, gen = stored(REF / "schem_sync2" / "ref.vsdx")["1"], stored(built("schem_sync2"))["1"]
    keys = [k for k in ref if re.fullmatch(r"Connection/\d+/[XY]", k)]
    assert keys and all(float(gen[k]) == pytest.approx(float(ref[k]), abs=1e-3) for k in keys)


def _as_0_11_0(src, dst):
    """The same document with its inherited Field rows keyed <Row N="0">, as 0.11.0 and earlier wrote them."""
    n = 0
    with zipfile.ZipFile(src) as z, zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as out:
        for i in z.infolist():
            data = z.read(i.filename)
            if re.fullmatch(r"visio/pages/page\d+\.xml", i.filename):
                text, k = re.subn(r'(<Section N="Field"><Row) IX="(\d+)"', r'\1 N="\2"', data.decode("utf-8"))
                n, data = n + k, text.encode("utf-8")
            out.writestr(i, data)
    return n


def test_a_document_with_named_field_rows_still_reads_checks_and_grows(tmp_path):
    """Made by 0.11.0 or earlier: the readers, `check` and a further page on the same document work as on a new one."""
    new, old = str(tmp_path / "new.vsdx"), str(tmp_path / "old.vsdx")
    spec = ROOT / "skills" / "drawing-logic-schematic" / "example-sync2.yaml"
    assert cli.main(["page", "add", "--doc", new, "--name", "S", "--width", "12", "--height", "7"]) == 0
    assert cli.main(["schem", "build", "--doc", new, "--spec", str(spec), "--page", "1"]) == 0
    assert _as_0_11_0(new, old) > 0
    a, b = vread.read(new).pages[0], vread.read(old).pages[0]
    assert {i: (s.text, s.data, s.bbox()) for i, s in a.shapes.items()} == {i: (s.text, s.data, s.bbox()) for i, s in b.shapes.items()}

    def found(p):
        return sorted((v.rule, v.severity, v.message) for v in C.check(p).violations)
    assert found(old) == found(new)
    assert cli.main(["page", "add", "--doc", old, "--name", "T", "--width", "12", "--height", "7"]) == 0
    assert cli.main(["schem", "build", "--doc", old, "--spec", str(spec), "--page", "2"]) == 0
    assert [len(p.shapes) for p in vread.read(old).pages] == [len(a.shapes)] * 2


def test_the_evaluator_finds_a_field_row_keyed_either_way():
    from visiowork.vsdx.recalc import _Eval, _Page, Stats, _fields
    for key in ("IX", "N"):
        doc = generate_from_ops_json(str(REF / "schem_sync2" / "ops.json"))
        pg = doc.pages[0]
        s = next(x for x in pg.shapes if doc.master_by_id(x.get("Master"))[0] == "PortIn")
        for x in [x for x in s if x.tag == V + "Text" or (x.tag == V + "Section" and x.get("N") == "Field")]:
            s.remove(x)
        sec = ET.SubElement(s, V + "Section", {"N": "Field"})
        ET.SubElement(ET.SubElement(sec, V + "Row", {key: "0"}), V + "Cell", {"N": "Value", "V": "", "F": '"own"&" field"'})
        ev = _Eval(_Page(doc, pg, pg.sheet), Stats())
        assert ev.cell(s.get("ID"), "Fields.0") == "own field"
        _fields(ev, s.get("ID"), s, Stats())
        assert s.find(V + "Text").find(V + "fld").text == "own field"


# ---- 2. values of the Character / Paragraph rows
@pytest.mark.parametrize("name", ["wave_small", "wave_two", "wave_p2ph1"])
def test_a_data_label_is_stored_opaque(built, name):
    """A cell that shows its label (User.Show = 1) stores ColorTrans 0; the master's own value is 1, fully transparent."""
    gen, seen = stored(built(name)), 0
    for sid, v in gen.items():
        if v.get("User/Show/Value") == "1" and v.get("User/FLab/Value"):
            seen += 1
            assert float(v["Character/0/ColorTrans"]) == 0, f"label {v['User/FLab/Value']!r} of shape {sid} is stored invisible"
    assert seen


def test_a_part_label_is_stored_in_its_domain_colour(built):
    for page in (1, 2):
        ref, gen = stored(REF / "schem_sync2" / "ref.vsdx", page), stored(built("schem_sync2"), page)
        cols = {i: v["Character/0/Color"].lower() for i, v in ref.items() if v.get("Character/0/Color", "").startswith("#")}
        assert {"#1450be", "#14823c"} <= set(cols.values())
        assert {i: gen[i]["Character/0/Color"].lower() for i in cols} == cols


# ---- 3. connectors glued to a whole shape
def _box(v):
    x0, y0 = float(v["PinX"]) - float(v["LocPinX"]), float(v["PinY"]) - float(v["LocPinY"])
    return x0, y0, x0 + float(v["Width"]), y0 + float(v["Height"])


def _on_edge(p, b, tol=1e-6):
    x, y = p
    inside = b[0] - tol <= x <= b[2] + tol and b[1] - tol <= y <= b[3] + tol
    return inside and min(abs(x - b[0]), abs(x - b[2]), abs(y - b[1]), abs(y - b[3])) <= tol


def _walkers(path, page=1):
    """[(connector id, its shape, its stored cells, begin box, end box, walking ends)] of a page."""
    pkg, vals = Package(path), stored(path, page)
    ends: dict = {}
    for c in pkg.pages[page - 1][1].iter(V + "Connect"):
        ends.setdefault(c.get("FromSheet"), {})[c.get("FromCell")] = (c.get("ToSheet"), c.get("ToCell"))
    shapes = {s.get("ID"): s for s, _p, _m in pkg.page_shapes(page)}
    out = []
    for cid, e in ends.items():
        walking = [k for k, (_t, cell) in e.items() if cell == "PinX"]
        if walking:
            out.append((cid, shapes[cid], vals[cid], _box(vals[e["BeginX"][0]]), _box(vals[e["EndX"][0]]), walking))
    return out


def _path(v):
    ox, oy = float(v["PinX"]) - float(v["LocPinX"]), float(v["PinY"]) - float(v["LocPinY"])
    n = sorted({int(k.split("/")[1]) for k in v if re.fullmatch(r"Geometry\[0\]/\d+/X", k)})
    return [(ox + float(v[f"Geometry[0]/{i}/X"]), oy + float(v[f"Geometry[0]/{i}/Y"])) for i in n]


def assert_joins(doc, page=1, count=None):
    found = _walkers(doc, page)
    assert found and (count is None or len(found) == count)
    for cid, _el, v, a, z, _w in found:
        b, e = (float(v["BeginX"]), float(v["BeginY"])), (float(v["EndX"]), float(v["EndY"]))
        assert _on_edge(b, a) and _on_edge(e, z), f"connector {cid}: {b} -> {e} does not join {a} and {z}"
        assert float(v["Width"]) == pytest.approx(e[0] - b[0]) and float(v["Height"]) == pytest.approx(e[1] - b[1])
        assert (float(v["PinX"]), float(v["PinY"])) == pytest.approx(((b[0] + e[0]) / 2, (b[1] + e[1]) / 2))
        assert (float(v["LocPinX"]), float(v["LocPinY"])) == pytest.approx((float(v["Width"]) / 2, float(v["Height"]) / 2))
        pts = _path(v)
        assert pts[0] == pytest.approx(b, abs=1e-5) and pts[-1] == pytest.approx(e, abs=1e-5)
        for p, q in zip(pts, pts[1:]):
            assert abs(p[0] - q[0]) < 1e-5 or abs(p[1] - q[1]) < 1e-5
            m = ((p[0] + q[0]) / 2, (p[1] + q[1]) / 2)
            assert not any(r[0] + 1e-3 < m[0] < r[2] - 1e-3 and r[1] + 1e-3 < m[1] < r[3] - 1e-3 for r in (a, z))
        ox, oy = float(v["PinX"]) - float(v["LocPinX"]), float(v["PinY"]) - float(v["LocPinY"])
        t = (ox + float(v["TxtPinX"]), oy + float(v["TxtPinY"]))
        assert min(math.dist(t, (min(max(t[0], min(p[0], q[0])), max(p[0], q[0])), min(max(t[1], min(p[1], q[1])), max(p[1], q[1]))))
                   for p, q in zip(pts, pts[1:])) < 1e-4, f"connector {cid}: its label is not on its line"
    return found


@pytest.mark.parametrize("name,page,count", [("block_large", 1, 4), ("block_large", 2, 9), ("block_small", 1, 9)])
def test_a_grid_page_stores_its_connectors_between_the_boxes(built, name, page, count):
    for cid, el, _v, _a, _z, walking in assert_joins(built(name), page, count):
        for end in walking:                             # Visio keeps walking: the glue formulas stay as they were
            for ax in "XY":
                f = find_cell(el, end[:-1] + ax).get("F")
                assert f.startswith("_WALKGLUE("), (cid, end, f)
        assert find_cell(el, "ConFixedCode") is None    # no stored-route page: Visio routes the connector as before
        assert all(find_cell(el, k).get("F") == "Inh" for k in ("Width", "PinX", "PinY", "TxtPinX", "TxtPinY"))
        assert not [k for k in raw_cells(el) if re.fullmatch(r"Control/TextPosition/[XY]", k)]     # nor is its label pinned


@pytest.mark.parametrize("name,page", [("block_large", 1), ("block_large", 2), ("block_small", 1)])
def test_a_straight_hop_is_stored_where_visio_puts_it(built, name, page):
    """Two boxes level with each other: the same two sides, and the same line, as Visio's own walking glue chose."""
    ref, seen = stored(REF / name / "ref.vsdx", page), 0
    for cid, _el, v, _a, _z, walking in _walkers(built(name), page):
        r = ref[cid]
        if len(walking) < 2 or len(_path(r)) != 2:
            continue
        seen += 1
        horizontal = abs(float(r["BeginY"]) - float(r["EndY"])) < 1e-3
        for k in ("BeginX", "EndX") if horizontal else ("BeginY", "EndY"):
            assert float(v[k]) == pytest.approx(float(r[k]), abs=1e-3), (cid, k)
        assert len(_path(v)) == 2
    assert seen


def test_block_build_with_the_grid_layout_stores_its_connectors(tmp_path):
    doc = str(tmp_path / "b.vsdx")
    spec = str(BLOCK / "example-large.yaml")
    assert cli.main(["page", "add", "--doc", doc, "--name", "alarm_hub", "--width", "11", "--height", "8.5"]) == 0
    assert cli.main(["page", "add", "--doc", doc, "--name", "L", "--width", "17", "--height", "14"]) == 0
    assert cli.main(["block", "build", "--doc", doc, "--spec", spec, "--page", "2"]) == 0
    assert_joins(doc, 2, 4)


# ---- 4. cells that depend on a theme value
def test_a_module_title_is_stored_inside_its_frame(built):
    for page in (1, 2):
        ref, gen = stored(REF / "schem_sync2" / "ref.vsdx", page), stored(built("schem_sync2"), page)
        with_title = [i for i, m in master_of(built("schem_sync2"), page).items() if m == "Module"]
        assert with_title
        pkg = Package(built("schem_sync2"))
        for mod in with_title:
            head = next(s.get("ID") for s, p, _m in pkg.page_shapes(page) if p == mod and "sync2_top" in pkg.shape_text(s, _m)
                        or p == mod and s.get("MasterShape") == "8")
            v, w = gen[head], float(gen[mod]["Width"])
            left = float(v["PinX"]) - float(v["LocPinX"]) + float(v["TxtPinX"]) - float(v["TxtLocPinX"])
            assert left >= -1e-6 and left + float(v["TxtWidth"]) <= w + 1e-6, (left, float(v["TxtWidth"]), w)
            for k in ("PinX", "TxtPinX", "TxtLocPinX", "TxtWidth", "User/HRight/Value", "User/HTxtWidth/Value"):
                assert float(v[k]) == pytest.approx(float(ref[head][k]), abs=1e-3), k


def test_a_theme_value_itself_keeps_what_the_master_stores(built):
    """Its value is Visio's to give: it is never replaced by a guess (0 painted a black box behind connector labels)."""
    pkg = Package(built("schem_sync2"))
    for s, _p, mid in pkg.page_shapes(1):
        if mid is None or not (s.get("Master") or s.get("MasterShape")):
            continue
        m = raw_cells(pkg.masters[mid][2] if s.get("Master") else pkg.masters[mid][1][s.get("MasterShape")])
        own = raw_cells(s)
        for k, c in m.items():
            if re.match(r"\s*(THEMEVAL|THEMEPROP|ISTHEMED)\([^()]*\)\s*$", c.get("F") or "") and k in own and own[k].get("F") == "Inh":
                assert own[k].get("V") == c.get("V"), (s.get("ID"), k)


# ---- the audit, kept: every stored value that places, sizes or shows something equals Visio's
ALLOWED = {
    # Visio's own router and text metrics: the exact bend, the exact label height, its 0.1969 in wide straight connector
    "Dynamic connector": r"(Begin|End|Pin|LocPin)[XY]$|Width$|Height$|Geometry|Control/|Txt|ConFixedCode$",
    # the slots the COM build left stale (tests/fixtures/vsdx_ref/README.md): the generated value is the right one
    "stale": r"Geometry\[\d+\]/|Character/0/ColorTrans$",
    # an instance name moved clear of the reset wire, by the generator
    "DFF-CLR": r"Txt(PinX|Width)$|Paragraph/0/HorzAlign$",
}


@pytest.mark.parametrize("name", ["schem_sync2", "wave_small", "wave_two", "wave_p2ph1", "block_small", "block_large"])
def test_no_other_visible_value_differs_from_visios(built, name):
    stale = {k.split(":lane")[1] for k, v in (json.loads((REF / name / "slots.json").read_text()) if (REF / name / "slots.json").exists()
                                              else {}).items() if isinstance(v, dict) and v.get("stale")}
    n_pages, left = len(Package(built(name)).pages), []
    for page in range(1, n_pages + 1):
        ref, gen, masters = stored(REF / name / "ref.vsdx", page), stored(built(name), page), master_of(built(name), page)
        assert set(ref) == set(gen)
        for sid, r in ref.items():
            for k in set(r) & set(gen[sid]):
                if k.startswith(("User/", "Actions/", "Property/")):
                    continue                             # no reader draws these
                g = re.match(r"Geometry\[\d+\]/", k)
                if g and r.get(g.group(0) + "/NoShow") == "1" and gen[sid].get(g.group(0) + "/NoShow") == "1":
                    continue                             # a hidden outline (a Module's heading styles that are not chosen)
                a, b = r[k] or "", gen[sid][k] or ""
                try:
                    same = abs(float(a) - float(b)) < 1.5e-3
                except ValueError:
                    same = a.lower() == b.lower()
                if same or re.match(ALLOWED.get(masters.get(sid, ""), r"$^"), k) or (stale and re.match(ALLOWED["stale"], k)):
                    continue
                left.append((page, sid, masters.get(sid), k, a, b))
    # known, reported in the CHANGELOG: RGB() truncates in Visio (one level of 255), an arrow head Visio stores at the drawn end
    left = [x for x in left if not (x[2] == "WaveSpan" and x[3] == "LineColor") and not (x[2] == "WaveEdge" and x[3] == "BeginArrow")]
    assert left == []
