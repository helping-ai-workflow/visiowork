"""The stored route of a connector glued to a whole shape on a `layout: grid` page: where it runs (visiowork.vsdx.walk), and that no rule
judges it before Visio has replaced it by its own."""
import contextlib
import io
import pathlib
import random
import re
import shutil
import xml.etree.ElementTree as ET
import zipfile

import pytest

from visiowork import __main__ as cli
from visiowork import audit
from visiowork import check as C
from visiowork import preview as pv
from visiowork.lint import runner
from visiowork.lint.block_rules import _hits
from visiowork.vsdx import read as vread
from visiowork.vsdx import route
from visiowork.vsdx.evaluate import EvalError, evaluate
from visiowork.vsdx.recalc import _local_cell
from visiowork.vsdx.walk import _scorer, middle, walk
from visiowork.vsdx.xml import V, find_cell, section

ROOT = pathlib.Path(__file__).resolve().parents[2]
REF = ROOT / "tests" / "fixtures" / "vsdx_ref"
CELLS = [(r, c) for r in range(3) for c in range(3)]
FRAME, CHILD = (0, 0, 6, 5), (2, 1.5, 4, 2.5)
ROUTE_RULES = {"B004", "B005", "D004", "D011"}


def spec(cells, edges):
    out = ["kind: small", "layout: grid", "title: pipe_core", "frame: {id: fr, name: pipe_core}", "blocks:"]
    out += [f"  - {{id: b{r}{c}, name: unit_{r}{c}, role: datapath, cell: [{r}, {c}]}}" for r, c in cells]
    out += ["edges:"] + [f"  - {{from: {a}, to: {z}, label: {lab}, bus: true}}" for a, z, lab in edges]
    return "\n".join(out) + "\n"


def cli_run(*args):
    b = io.StringIO()
    with contextlib.redirect_stdout(b), contextlib.redirect_stderr(b):
        try:
            rc = cli.main([str(a) for a in args])
        except SystemExit as e:
            rc = e.code
    return rc, b.getvalue()


def build(tmp_path, cells, edges, name="g", page=1, doc=None):
    """(path, exit code, output) of `block build` with its default check on a new page."""
    doc = doc or tmp_path / f"{name}.vsdx"
    y = tmp_path / f"{name}.yaml"
    y.write_text(spec(cells, edges), encoding="utf-8")
    assert cli_run("page", "add", "--doc", doc, "--name", name, "--width", 16, "--height", 11)[0] == 0
    return (doc, *cli_run("block", "build", "--doc", doc, "--spec", y, "--page", page))


def edges_of(path, page=1):
    """[(connector, begin box, end box, boxes of the other blocks, stored route)] of the block edges of a page."""
    p = next(p for p in vread.read(str(path)).pages if p.index == page)
    ends: dict = {}
    for c in p.connects:
        ends.setdefault(c.connector_id, {})[c.end] = c.to_id
    blocks = {i: s.bbox() for i, s in p.shapes.items() if s.data.get("BkKind") == "block"}
    out = []
    for i, s in sorted(p.shapes.items()):
        if s.data.get("BkEdge"):
            a, z = ends[i]["begin"], ends[i]["end"]
            out.append((s, p.shapes[a].bbox(), p.shapes[z].bbox(), [b for k, b in sorted(blocks.items()) if k not in (a, z)], s.verts or s.walk))
    return out


def on_outline(p, b, tol=1e-3):
    return (b[0] - tol <= p[0] <= b[2] + tol and b[1] - tol <= p[1] <= b[3] + tol
            and min(abs(p[0] - b[0]), abs(p[0] - b[2]), abs(p[1] - b[1]), abs(p[1] - b[3])) <= tol)


def assert_clean(pts, a, z, others=()):
    assert len(pts) >= 2 and on_outline(pts[0], a) and on_outline(pts[-1], z), pts
    for p, q in zip(pts, pts[1:]):
        assert abs(p[0] - q[0]) < 1e-3 or abs(p[1] - q[1]) < 1e-3, pts
        assert [b for b in others if _hits(p, q, b)] == [], pts


def findings(path, pages=None):
    """{rule id: severity} of the whole check and of the block rules (their info findings too) on a document."""
    doc = vread.read(str(path))
    doc.pages = [p for p in doc.pages if pages is None or p.index in pages]
    vs = list(C.check(path, pages=pages).violations)
    vs += runner.run(doc, audit.default_rules("block"), runner.LintCtx(kind="block", page_names={p.name for p in doc.pages})).violations
    return {v.rule: v.severity for v in vs if v.rule in ROUTE_RULES | {"B014"}}


def rewrite(src, dst, change):
    """src with every page's XML passed through `change`."""
    with zipfile.ZipFile(src) as z, zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as out:
        for i in z.infolist():
            data = z.read(i.filename)
            if re.fullmatch(r"visio/pages/page\d+\.xml", i.filename):
                root = ET.fromstring(data)
                for s in root.iter(V + "Shape"):
                    c = find_cell(s, "BeginX")
                    if c is not None and "_WALKGLUE" in (c.get("F") or ""):
                        change(s)
                data = ET.tostring(root)
            out.writestr(i, data)
    return dst


# ---- A. a route Visio will replace is not judged
def test_a_route_visio_will_replace_is_not_judged(tmp_path):
    doc, rc, out = build(tmp_path, CELLS, [("b00", "b22", "s0")])
    assert rc == 0, out
    assert findings(doc) == {"B014": "info"}
    [(s, a, z, others, pts)] = edges_of(doc)
    assert not s.verts and s.walk == pts
    assert_clean(pts, a, z, others)


@pytest.mark.parametrize("name", ["block_small", "block_large"])
def test_a_page_visio_saved_is_judged_as_before(name):
    doc = REF / name / "ref.vsdx"
    n = 0
    for p in vread.read(str(doc)).pages:
        for s in p.shapes.values():
            if s.data.get("BkEdge"):
                n += 1
                assert len(s.verts) >= 2 and s.walk is None
    assert n and "B014" not in findings(doc)


@pytest.mark.parametrize("sign", ["label", "frame"])
def test_each_sign_visio_leaves_makes_the_route_final(tmp_path, sign):
    """The same page once Visio has walked the connector through a block: B005 again."""
    doc, _rc, _out = build(tmp_path, CELLS, [("b00", "b22", "s0")])

    def walked(s):
        if sign == "label":
            r = ET.SubElement(section(s, "Control"), V + "Row", {"N": "TextPosition"})
            ET.SubElement(r, V + "Cell", {"N": "Y", "V": "0.1"})
        else:
            find_cell(s, "Height").set("F", "GUARD(EndY-BeginY)")
        rows = next(x for x in s.findall(V + "Section") if x.get("N") == "Geometry").findall(V + "Row")
        x, y = (max((float(find_cell(r, n).get("V")) for r in rows if r.get("Del") != "1"), key=abs) for n in "XY")
        pts = [(0, 0), (x, 0), (x, y)]                       # along the first row of blocks
        for i, r in enumerate(rows):
            if r.get("Del") != "1":
                for n, v in zip("XY", pts[min(i, 2)]):
                    find_cell(r, n).set("V", str(v))
    got = findings(rewrite(doc, tmp_path / "saved.vsdx", walked))
    assert got["B005"] == "error" and "B014" not in got


def test_the_commands_that_write_without_visio_keep_the_two_apart(tmp_path):
    """`page add` and `block build` on a document that has pages: ours stays provisional, Visio's stays Visio's."""
    doc, *_ = build(tmp_path, CELLS, [("b00", "b22", "s0")])
    _, rc, out = build(tmp_path, [(0, 0), (0, 1)], [("b00", "b01", "req")], name="second", page=2, doc=doc)
    assert rc == 0, out
    assert findings(doc, {1}) == findings(doc, {2}) == {"B014": "info"}
    saved = tmp_path / "saved.vsdx"
    shutil.copy(REF / "block_small" / "ref.vsdx", saved)
    before, n = findings(saved), len(vread.read(str(saved)).pages)
    _, rc, out = build(tmp_path, CELLS, [("b00", "b22", "s0")], name="ours", page=n + 1, doc=saved)
    assert rc == 0, out
    assert findings(saved, set(range(1, n + 1))) == before and "B014" not in before
    assert findings(saved, {n + 1}) == {"B014": "info"}


def test_a_file_without_a_stored_route_reads_as_it_did(tmp_path):
    """0.11.0 and earlier wrote no Geometry for a walking connector."""
    doc, *_ = build(tmp_path, CELLS, [("b00", "b22", "s0")])

    def strip(s):
        for sec in [x for x in s.findall(V + "Section") if x.get("N") == "Geometry"]:
            s.remove(sec)
    old = rewrite(doc, tmp_path / "old.vsdx", strip)
    [(s, *_)] = edges_of(old)
    assert s.verts == [] and s.walk is None and findings(old) == {"B014": "info"}


# ---- a straight hop is where Visio puts it too: D004 judges it, and nothing else does
TITLE = "inner_module_with_a_long_name"


def stacked(tmp_path, a, z, title=TITLE):
    """Two containers above each other, the lower one with a long title; one edge a -> z from the upper to the lower."""
    y, doc = tmp_path / "s.yaml", tmp_path / "s.vsdx"
    y.write_text("kind: large\nlayout: grid\ntitle: chip_top\ncontainers:\n"
                 f"  - {{id: g0, name: outer_unit, cell: [0, 0]}}\n  - {{id: h0, name: {title}, cell: [1, 0]}}\nblocks:\n"
                 + "".join(f"  - {{id: {n}, name: unit_{n}, role: datapath, parent: {g}, cell: [0, {c}]}}\n"
                           for n, g, c in (("a", "g0", 0), ("a2", "g0", 1), ("b", "h0", 0), ("b2", "h0", 1)))
                 + f"edges:\n  - {{from: {a}, to: {z}, label: s0, bus: true}}\n", encoding="utf-8")
    assert cli_run("page", "add", "--doc", doc, "--name", "P", "--width", 16, "--height", 11)[0] == 0
    rc, out = cli_run("block", "build", "--doc", doc, "--spec", y, "--page", 1)
    assert rc == 0, out
    return doc


def through_title(doc, title=TITLE):
    """(stored route, whether it runs through the long title)"""
    [(*_, pts)] = edges_of(doc)
    [t] = [t for t in pv.shared_scene(str(doc), 1).items if t.get("k") == "text" and t.get("s") == title]
    return pts, any(_hits(p, q, C._text_box(t)) for p, q in zip(pts, pts[1:]))


def test_a_straight_provisional_hop_through_a_title_is_reported(tmp_path):
    doc = stacked(tmp_path, "a", "b")
    pts, hit = through_title(doc)
    assert len(pts) == 2 and hit
    [v] = [v for v in C.check(doc).violations if v.rule == "D004"]
    assert v.severity == "warn" and TITLE in v.message
    assert f"({pts[0][0]:.2f}, {pts[0][1]:.2f})-({pts[1][0]:.2f}, {pts[1][1]:.2f})" in v.message       # the stored points
    assert findings(doc) == {"D004": "warn", "B014": "info"}


def test_a_bent_provisional_route_through_a_title_is_not_reported(tmp_path):
    title = TITLE + "_that_reaches_the_next_column"
    doc = stacked(tmp_path, "a2", "b", title)
    pts, hit = through_title(doc, title)
    assert len(pts) > 2 and hit
    assert findings(doc) == {"B014": "info"}


# ---- B. a block joined to itself
def test_a_self_edge_is_a_loop_beside_its_block(tmp_path):
    doc, rc, out = build(tmp_path, [(0, 0), (0, 1)], [("b00", "b01", "s0"), ("b00", "b00", "loop")])
    assert rc == 0 and findings(doc) == {"B014": "info"}, out
    s, a, z, others, pts = edges_of(doc)[1]
    assert a == z and len(pts) == 4 and pts[0] != pts[-1]
    assert_clean(pts, a, z, [a, *others])
    [label] = [t for t in pv.shared_scene(str(doc), 1).items if t.get("k") == "text" and t.get("label") == "loop"]
    x0, y0, x1, y1 = label["box"]
    assert y0 >= a[3] or y1 <= a[1] or x0 >= a[2] or x1 <= a[0]


@pytest.mark.parametrize("blocked", [0, 1, 2, 3])
def test_a_loop_takes_the_first_free_side(blocked):
    b = (2, 2, 4, 3)
    near = [(2, 3.1, 4, 4), (2, 1, 4, 1.9), (4.1, 2, 5, 3)][:blocked]
    pts = walk(b, b, near)
    assert_clean(pts, b, b, [b, *near])
    assert [middle(pts)[1] > 3, middle(pts)[1] < 2, middle(pts)[0] > 4, middle(pts)[0] < 2].index(True) == blocked


# ---- C. round the blocks
@pytest.mark.parametrize("a, z", [("b00", "b22"), ("b22", "b00"), ("b02", "b20"), ("b00", "b02"), ("b01", "b21"), ("b10", "b12")])
def test_a_connector_goes_round_the_blocks_of_a_full_grid(tmp_path, a, z):
    doc, rc, out = build(tmp_path, CELLS, [(a, z, "s0")])
    assert rc == 0, out
    [(_s, ba, bz, others, pts)] = edges_of(doc)
    assert_clean(pts, ba, bz, others)


def test_a_walled_in_box_still_gets_a_path_and_the_same_one():
    a, z = (0, 0, 1, 1), (4, 4, 5, 5)
    wall = [(3.5, 3.5, 5.5, 3.9), (3.5, 5.1, 5.5, 5.5), (3.5, 3.5, 3.9, 5.5), (5.1, 3.5, 5.5, 5.5)]
    pts = walk(a, z, wall)
    assert pts == walk(a, z, wall) and on_outline(pts[0], a) and on_outline(pts[-1], z)


def test_a_piece_is_scored_as_the_router_counts_its_faults():
    r = random.Random(7)

    def piece():
        x, y, d = r.randint(0, 12) / 4, r.randint(0, 12) / 4, r.randint(1, 8) / 4
        return ((x, y), (x + d, y)) if r.random() < 0.5 else ((x, y), (x, y - d))
    for _ in range(300):
        boxes = [(x, y, x + 0.75, y + 0.5) for x, y in ((r.randint(0, 9) / 3, r.randint(0, 9) / 3) for _ in range(4))]
        others, (p, q) = [piece() for _ in range(5)], piece()
        through, faults, cross = _scorer(boxes, others)(p, q)
        assert through == route._faults([p, q], boxes, ())
        assert faults == route._faults([p, q], (), (), others)
        assert cross == sum(1 for u, v in others if route._touch(p, q, u, v) is not None)


# ---- D. a container and something inside it
def test_a_frame_is_joined_to_its_child_from_the_inside():
    assert walk(FRAME, CHILD) == [(3, 0), (3, 1.5)]
    assert walk(CHILD, FRAME) == [(3, 1.5), (3, 0)]
    grand = (30, 20, 32, 21)
    pts = walk((0, 0, 60, 40), grand)
    assert len(pts) == 2 and on_outline(pts[0], (0, 0, 60, 40)) and on_outline(pts[1], grand)


@pytest.mark.parametrize("a, z", [(FRAME, CHILD), (CHILD, FRAME)])
def test_a_frame_is_joined_to_its_child_round_a_sibling_without_leaving(a, z):
    near = [(1.8, 0.2, 4.2, 1.2), (4.3, 1.4, 5.5, 2.6)]
    pts = walk(a, z, near)
    assert_clean(pts, a, z, near)
    assert all(0 <= x <= 6 and 0 <= y <= 5 for x, y in pts)


def test_an_edge_from_the_frame_to_a_block_on_a_page(tmp_path):
    doc, rc, out = build(tmp_path, CELLS[:3], [("fr", "b01", "cfg"), ("b02", "fr", "done")])
    if "error:" in out and "fr" in out:
        pytest.fail(out)
    assert rc == 0, out
    p = vread.read(str(doc)).pages[0]
    boxes = {s.data.get("BkId"): s.bbox() for s in p.shapes.values()}
    for s, (a, z) in zip([s for _i, s in sorted(p.shapes.items()) if s.data.get("BkEdge")], [("fr", "b01"), ("b02", "fr")]):
        f = boxes["fr"]
        assert_clean(s.walk, boxes[a], boxes[z])
        assert all(f[0] - 1e-3 <= x <= f[2] + 1e-3 and f[1] - 1e-3 <= y <= f[3] + 1e-3 for x, y in s.walk)


# ---- E. two edges between the same two blocks
@pytest.mark.parametrize("second", [("b01", "b00"), ("b00", "b01")])
def test_two_edges_between_two_blocks_are_drawn_where_they_are_stored(tmp_path, second):
    doc, rc, out = build(tmp_path, [(0, 0), (0, 1)], [("b00", "b01", "req"), (*second, "ack")])
    assert rc == 0 and findings(doc) == {"B014": "info"}, out
    one, two = (e[-1] for e in edges_of(doc))
    assert abs(one[0][1] - two[0][1]) > route.NET_GAP
    drawn = {i["edge"]: i["pts"] for i in pv.shared_scene(str(doc), 1).items if i.get("tag") == "wire"}
    assert drawn == {"req": one, "ack": two}


def test_the_preview_draws_a_saved_route_where_visio_put_it():
    doc = REF / "block_small" / "ref.vsdx"
    drawn = {i["sid"]: i for i in pv.shared_scene(str(doc), 1).items if i.get("tag") == "wire"}
    for s, _a, _z, _o, pts in edges_of(doc):
        assert drawn[s.id]["routed"] and [tuple(p) for p in drawn[s.id]["pts"]] == [pytest.approx(p, abs=1e-3) for p in pts]


# ---- F. any grid page
@pytest.mark.parametrize("seed", range(12))
def test_a_random_grid_page_builds_clean(tmp_path, seed):
    """Every one of these builds with exit 0 and without a route finding on 0.11.0 (D004 about a guessed straight run aside)."""
    r = random.Random(seed)
    cells = sorted(r.sample(CELLS, r.randint(3, 9)))
    ids = [f"b{a}{b}" for a, b in cells]
    edges = [(r.choice(ids), r.choice(ids), f"s{i}") for i in range(r.randint(2, len(ids) + 2))]
    doc, rc, out = build(tmp_path, cells, edges)
    assert rc == 0 and findings(doc) == {"B014": "info"}, out
    for _s, a, z, others, pts in edges_of(doc):
        assert_clean(pts, a, z, others)


# ---- G, H. the evaluator and the rows it stores
@pytest.mark.parametrize("formula, value", [("BOUND(5,2,FALSE,0,3)", 5.0), ("BOUND(5,0,FALSE,0,3)", 3.0)])
def test_bound_type_2_is_off(formula, value):
    assert evaluate(formula, None) == value


def test_bound_type_1_is_not_supported():
    with pytest.raises(EvalError):
        evaluate("BOUND(5,1,FALSE,0,3)", None)


@pytest.mark.parametrize("sec, cell", [("Character", "Char.Size"), ("Paragraph", "Para.HorzAlign")])
def test_the_first_text_row_is_stored_before_the_second(sec, cell):
    s = ET.fromstring(f'<Shape xmlns="{V[1:-1]}" ID="1"><Section N="{sec}"><Row IX="1"/></Section></Shape>')
    _local_cell(s, cell, ET.Element(V + "Cell", {"N": cell.split(".")[1], "V": "1"}), None)
    _local_cell(s, cell, ET.Element(V + "Cell", {"N": cell.split(".")[1], "V": "2"}), None)
    assert [(r.get("IX"), len(r)) for r in s.iter(V + "Row")] == [("0", 1), ("1", 0)]
