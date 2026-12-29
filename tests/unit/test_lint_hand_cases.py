"""More of visiowork/lint/hand.py: whose page it is when marks are lost or shared, blocks and frames, texts outside their shapes, type of every
size, the limits of each rule from both sides."""
import io
import pathlib
import zipfile
import xml.etree.ElementTree as ET

import pytest
from hand_page import MASTERS, HandDoc

from visiowork.lint import hand
from visiowork.vsdx import read
from visiowork.vsdx.xml import V

ROOT = pathlib.Path(__file__).resolve().parents[2]
ONE = '<Section N="User"><Row N="One"><Cell N="Value" V="1"/></Row></Section>'


def found(d, tmp_path):
    from visiowork.check import check
    return sorted((v.rule, v.severity, *sorted(v.shape_ids)) for v in check(d.save(tmp_path / "d.vsdx")).violations)


def start(**kw):
    d = HandDoc()
    p = d.page(**kw)
    return d, p, p.box(2, 5, 1, 0.8, "pipe_core"), p.box(6, 5, 1, 0.8, "check_unit")


def label(p, a, b, text, at, **kw):
    """A line between the boxes, whose text stands at `at`."""
    return p.line((2.5, 5), (5.5, 5), text, begin=(a, 2), end=(b, 1), txt=at, **kw)


# ---------------------------------------------------------------- whose page
def renamed(d, tmp_path, name, one=False):
    """The document with its master Box under another name, with the cell User.One or without."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(d.data())) as z, zipfile.ZipFile(out, "w") as o:
        for n in z.namelist():
            t = z.read(n).decode("utf-8")
            if n.endswith("masters/masters.xml"):
                t = t.replace('NameU="Box" Name="Box"', f'NameU="{name}" Name="{name}"')
            if n.endswith("masters/master1.xml") and one:
                t = t.replace('<Section N="Geometry"', ONE + '<Section N="Geometry"', 1)
            o.writestr(n, t)
    f = tmp_path / "n.vsdx"
    f.write_bytes(out.getvalue())
    return str(f)


@pytest.mark.parametrize("name", sorted(hand.PLAIN_MASTERS) + ["INV.35"])
def test_a_persons_own_stencil_may_use_the_names_of_gates(tmp_path, name):
    from visiowork.check import check
    d, p, a, b = start()
    label(p, a, b, "data", (4, 5.1))
    r = check(renamed(d, tmp_path, name))
    assert r.hand_drawn == [(1, "Overview")] and r.violations == []
    assert check(renamed(d, tmp_path, name, one=True)).hand_drawn == []


def test_a_name_only_visiowork_uses_counts_by_itself(tmp_path):
    d, *_ = start()
    for name in sorted(hand.OWN_MASTERS):
        assert not hand.is_foreign(read.read(renamed(d, tmp_path, name)).pages[0]), name
    assert "Box" in MASTERS


def without(path, what) -> bytes:
    """A generated file whose every shape lost its link to a master, its Shape Data ("Property") or its User cells, the masters' too."""
    out = io.BytesIO()
    with zipfile.ZipFile(path) as z, zipfile.ZipFile(out, "w") as o:
        for n in z.namelist():
            data = z.read(n)
            if n.endswith(".xml") and ("/pages/page" in n or "/masters/master" in n) and not n.endswith(("pages.xml", "masters.xml")):
                root = ET.fromstring(data)
                for s in root.iter(V + "Shape"):
                    if what == "Master":
                        s.attrib.pop("Master", None), s.attrib.pop("MasterShape", None)
                    for sec in [x for x in s.findall(V + "Section") if x.get("N") == what]:
                        s.remove(sec)
                data = ET.tostring(root)
            o.writestr(n, data)
    return out.getvalue()


GENERATED = sorted((ROOT / "tests/fixtures").rglob("*.vsdx"))


@pytest.mark.parametrize("what", ["Master", "Property", "User"])
@pytest.mark.parametrize("path", GENERATED, ids=lambda f: "-".join(f.relative_to(ROOT / "tests/fixtures").parts))
def test_a_generated_page_that_lost_one_kind_of_mark_keeps_its_rules(path, what):
    pages = read.read(without(path, what)).pages
    assert any(p.shapes for p in pages)
    for pg in pages:
        assert not hand.is_foreign(pg), pg.name


def alone(path, keep) -> list:
    """[(page model, what it is)]: every top-level shape `keep(element, name, user cells)` takes, alone on a page and without a master."""
    out = []
    with zipfile.ZipFile(path) as z:
        parts = {n: z.read(n) for n in z.namelist()}
    page = next(n for n in sorted(parts) if n.startswith("visio/pages/page") and n != "visio/pages/pages.xml" and b"<Shape " in parts[n])
    seen = set()
    for s in ET.fromstring(parts[page]).findall(V + "Shapes/" + V + "Shape"):
        user = frozenset(r.get("N") for x in s.findall(V + "Section") if x.get("N") == "User" for r in x.findall(V + "Row"))
        name = (s.get("NameU") or "").split(".")[0]
        if (name, user) in seen or not keep(s, name, user):
            continue
        seen.add((name, user))
        s.attrib.pop("Master", None)
        root = ET.Element(V + "PageContents")
        ET.SubElement(root, V + "Shapes").append(s)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as o:
            for n, b in parts.items():
                o.writestr(n, ET.tostring(root) if n == page else b)
        out += [(p, name or sorted(user)) for p in read.read(buf.getvalue()).pages if p.shapes and str(next(iter(p.shapes))) == s.get("ID")]
    return out


@pytest.mark.parametrize("path", [f for f in GENERATED if "wave" in f.parent.name], ids=lambda f: "-".join(f.relative_to(ROOT / "tests/fixtures").parts))
def test_a_waveform_cell_stored_without_a_master_is_ours_when_it_is_alone(path):
    """By its name, and by its cells TL, Go and PX when it has none."""
    for by_name in (True, False):
        pages = alone(path, lambda s, name, user: name in hand.OWN_MASTERS if by_name else {"TL", "Go", "PX"} <= user)
        for p, what in pages:
            assert not hand.is_foreign(p), what
            if not by_name:
                for s in p.shapes.values():
                    s.name = "Sheet.1"
                assert not hand.is_foreign(p), what


@pytest.mark.parametrize("nested", [False, True])
def test_only_the_cells_of_a_waveform_together_are_a_mark(tmp_path, nested):
    def rows(*names):
        return '<Section N="User">' + "".join(f'<Row N="{n}"><Cell N="Value" V="1"/></Row>' for n in names) + "</Section>"
    for names, mine in ((("One",), False), (("TL", "Go"), False), (("PX", "One"), False), (("TL", "Go", "PX"), True)):
        d = HandDoc()
        p = d.page()
        p.box(1, 1, 1, 0.5, "s0", master=None, extra=rows(*names), into=p.group(4, 4, 2, 2) if nested else None)
        assert hand.is_foreign(read.read(d.save(tmp_path / "d.vsdx")).pages[0]) is not mine, names


@pytest.mark.parametrize("nested", [False, True])
def test_a_shape_with_a_name_only_visiowork_uses_is_ours_without_a_master(tmp_path, nested):
    for name, mine in (("WaveBlock.35", True), ("WaveName", True), ("DFF", False), ("Wave", False)):
        d = HandDoc()
        p = d.page()
        n = p.box(1, 1, 1, 0.5, "s0", master=None, into=p.group(4, 4, 2, 2) if nested else None)
        p.xml[n][0] += f' NameU="{name}"'
        assert hand.is_foreign(read.read(d.save(tmp_path / "d.vsdx")).pages[0]) is not mine, name


def test_the_shape_data_of_block_figures_is_listed():
    import re
    said = set()
    for f in (ROOT / "visiowork" / "block").glob("*.py"):
        said |= set(re.findall(r'"(Bk[A-Z]\w*)"\s*:', f.read_text(encoding="utf-8")))
    assert said and said <= hand.MARK_BLOCK


# ---------------------------------------------------------------- C008: blocks, icons, frames
def grouped(p, x, y, w, h):
    """A group with an outline and a fill of its own."""
    g = p.group(x, y, w, h)
    pts = [(0, 0), (w, 0), (w, h), (0, h), (0, 0)]
    from hand_page import geometry
    p.xml[g][1] += geometry(pts)
    return g


@pytest.mark.parametrize("small", [None, 0.2, 0.4])
@pytest.mark.parametrize("group", [False, True])
def test_c008_a_block_with_an_icon_in_it_is_a_block(tmp_path, small, group):
    d, p, a, b = start()
    q = grouped(p, 4, 6, 2, 1) if group else p.box(4, 6, 2, 1, "xfer_a")
    if small:
        p.box(*((1.6, 0.6) if group else (4.6, 6.1)), small, small, "", into=q if group else None)
    n = label(p, a, b, "data", (3.4, 6))
    assert found(d, tmp_path) == [("C008", "error", q, n)]


def test_c008_a_label_on_the_icon_is_one_finding(tmp_path):
    d, p, a, b = start()
    q = p.box(4, 6, 2, 1, "xfer_a")
    p.box(4.7, 6, 0.3, 0.3, "")
    n = label(p, a, b, "data", (4.7, 6))
    assert found(d, tmp_path) == [("C008", "error", q, n)]


@pytest.mark.parametrize("inner", [[(3.2, 7, 1.2, 0.6), (4.8, 7, 1.2, 0.6)], [(2, 7.6, 0.8, 0.4)]])
def test_c008_a_label_inside_a_container_is_clean(tmp_path, inner):
    """Round two blocks, or round a small one in a corner; the label's own line runs elsewhere. On a block in it, it is reported."""
    d, p, a, b = start()
    p.box(4, 6.8, 5.6, 2.4, "chip_top", valign=0)
    ids = [p.box(*r, "s0") for r in inner]
    label(p, a, b, "data", (4, 6.2))
    assert found(d, tmp_path) == []
    n = label(p, a, b, "req", inner[0][:2])
    assert [f for f in found(d, tmp_path) if f[0] == "C008"] == [("C008", "error", ids[0], n)]


def test_c008_a_container_at_half_scale(tmp_path):
    """The block in it is 0.45 x 0.25 in on paper; the label stands half on the container's border."""
    d, p, a, b = start(scale=0.5)
    p.box(4, 7, 3, 2, "", points=())
    p.box(4, 7, 0.9, 0.5, "s0", size=4)
    label(p, a, b, "data", (5.5, 6.4), size=4)
    assert found(d, tmp_path) == []


def test_c008_a_line_that_runs_in_a_box_with_small_ones_makes_it_a_frame(tmp_path):
    for y, want in ((5, 0), (7, 1)):
        d, p, a, b = start()
        q = p.box(4, y, 2, 1, "")
        p.box(4.8, y + 0.3, 0.2, 0.2, "")
        n = label(p, a, b, "data", (4, y + 0.1))
        assert found(d, tmp_path) == [("C008", "error", q, n)] * want


@pytest.mark.parametrize("via", [False, True])
def test_c008_a_line_from_the_frames_own_border(tmp_path, via):
    """From the left border of the frame to a block outside it on the right, through the frame. From a block's border outwards it is on the block."""
    d, p, a, b = start()
    q = p.box(4, 2, 3, 1.4, "chip_top", valign=0)
    n = p.line((2.5, 2), (5.5, 4.6), "data", begin=(q, 1), end=(b, 4), via=((5.5, 2),) if via else (), txt=(3.4, 2.1) if via else (3, 2.3))
    p.connects[-1] = p.connects[-1].replace('ToCell="Connections.X4" ToPart="103"', 'ToCell="PinX" ToPart="3"')
    assert found(d, tmp_path) == []
    d, p, a, b = start()
    n = label(p, a, b, "data", (2.3, 5.25))
    assert found(d, tmp_path) == [("C008", "error", a, n)]


def test_c008_a_background_is_behind_the_line_and_holds_the_whole_label(tmp_path):
    for x, first, want in ((4, True, 0), (4, False, 1), (3.2, True, 1)):
        d = HandDoc()
        p = d.page()
        bg = p.box(4, 5, 1.6, 0.9, "") if first else None
        a, b = p.box(2, 5, 1, 0.8, "pipe_core"), p.box(6, 5, 1, 0.8, "check_unit")
        n = label(p, a, b, "data", (x, 5.1))
        bg = bg or p.box(4, 5, 1.6, 0.9, "")
        assert found(d, tmp_path) == [("C008", "error", *sorted((bg, n)))] * want


def test_c008_a_block_a_line_crosses_is_no_background(tmp_path):
    """Its text stands in the middle of it; the label lies beside that text."""
    d = HandDoc()
    p = d.page()
    q = p.box(4, 5, 2, 1, "s0")
    a, b = p.box(2, 5, 1, 0.8, "pipe_core"), p.box(6, 5, 1, 0.8, "check_unit")
    n = label(p, a, b, "data", (4.6, 5.3))
    assert found(d, tmp_path) == [("C008", "error", q, n), ("D004", "warn", q, n)]            # the line runs through its text, too


def test_c008_a_box_full_of_small_ones_is_a_frame(tmp_path):
    for n_small, want in ((2, 1), (4, 0)):
        d, p, a, b = start()
        q = p.box(4, 7, 2, 1, "")
        for i in range(n_small):
            p.box(3.3 + 0.45 * i, 7.25, 0.4, 0.4, "")
        n = label(p, a, b, "data", (4, 6.7))
        assert found(d, tmp_path) == [("C008", "error", q, n)] * want


@pytest.mark.parametrize("w,h,sub", [(3, 2, (0.4, 0.2, "cfg")), (3, 2, (0.42, 0.22, "cfg")), (3, 2, (0.39, 0.2, "cfg")), (2.4, 1.4, (0.45, 0.22, "cfg")), (3, 2, (0.42, 0.22, ""))])
@pytest.mark.parametrize("group", [False, True])
@pytest.mark.parametrize("angle", [0.0, 1.5707963])
def test_c008_a_block_with_its_own_text_in_it_is_no_frame(tmp_path, w, h, sub, group, angle):
    """A sub-box with a text, or a port box with a line glued to it, in its corner; the label lies on its blank body."""
    d, p, a, b = start(h=11)
    if angle:                                                       # turned: its text runs up, still in the middle
        w, h = h, w
    x, y = 4, 8
    if group:
        q = grouped(p, x, y, w, h)
        p.xml[q][2] = "xfer_a"
        p.xml[q][1] = p.xml[q][1].replace('<Cell N="VerticalAlign" V="0"/>', f'<Cell N="VerticalAlign" V="1"/><Cell N="TxtAngle" V="{angle}"/>')
        s = p.box(w - 0.3, h - 0.2, *sub, into=q)
    else:
        q = p.box(x, y, w, h, "xfer_a", more=dict(TxtAngle=angle))
        s = p.box(x + w / 2 - 0.3, y + h / 2 - 0.2, *sub)
    if not sub[2]:
        p.line((x + w / 2 - 0.1, y + h / 2 - 0.2), (x + w / 2 + 1, y + h / 2 - 0.2), "", begin=(s, 2), end=(b, "pin"))
    n = label(p, a, b, "data", (x - w / 2 + 0.35, y - h / 2 + 0.3))
    assert found(d, tmp_path) == [("C008", "error", q, n)]


def test_c008_a_line_through_a_block_with_a_pin_square_makes_no_frame_of_it(tmp_path):
    """The label's own line runs through it, below its text; and another line does, while the label's runs elsewhere."""
    for own in (True, False):
        d, p, a, b = start()
        q = p.box(4, 5, 2.4, 1.4, "xfer_a")
        p.box(5.1, 5.6, 0.2, 0.2, "")
        lines = [p.line((2.5, 4.6), (5.5, 4.6), t, begin=(a, "pin"), end=(b, "pin"), txt=(3.3, 4.7)) for t in ([] if own else [""])]
        n = p.line((2.5, y := 4.6 if own else 7), (5.5, y), "data", begin=(a, "pin"), end=(b, "pin"), txt=(3.3, 4.75))
        assert found(d, tmp_path) == [("C008", "error", q, n)] and len(lines) == (not own)


@pytest.mark.parametrize("scale", [1.0, 0.5])
@pytest.mark.parametrize("head", ["top", "bottom", "corner", "beside", "none"])
def test_c008_a_container_with_a_heading_and_one_small_block_is_a_frame(tmp_path, scale, head):
    """The heading stands at its top, its bottom, in a corner, or turned at its left side."""
    d, p, a, b = start(scale=scale)
    kw = {"top": dict(valign=0), "bottom": dict(valign=2), "corner": dict(valign=0, halign=0), "none": {},
          "beside": dict(more=dict(TxtPinX=0.15, TxtPinY=1.2, TxtWidth=2.4, TxtHeight=0.3, TxtLocPinX=1.2, TxtLocPinY=0.15, TxtAngle=1.5707963))}[head]
    p.box(4, 6.8, 5.6, 2.4, "" if head == "none" else "chip_top", size=8 * scale, **kw)
    p.box(3, 7.2, 0.8 / scale, 0.4 / scale, "s0", size=8 * scale)
    label(p, a, b, "data", (5.4, 6.4), size=8 * scale)
    assert found(d, tmp_path) == []


def test_c008_a_container_whose_caption_is_in_the_middle_is_a_frame_by_its_blocks(tmp_path):
    """They take a quarter of it: a label beside the caption is clean. One small block does not make it one."""
    for w, want in ((1.6, 0), (0.6, 1)):
        d, p, a, b = start()
        q = p.box(4, 6.8, 5, 2, "chip_top")
        for x in (2.5, 5.5):
            p.box(x, 7.3, w, 0.9 * w / 1.6 + 0.02, "s0")
        n = label(p, a, b, "data", (4, 6.2))
        assert found(d, tmp_path) == [("C008", "error", q, n)] * want


# ---------------------------------------------------------------- C008: texts outside their shape
BELOW = dict(TxtPinX=0.3, TxtPinY=-0.15, TxtWidth=1.2, TxtHeight=0.2, TxtLocPinX=0.6, TxtLocPinY=0.1)


def test_c008_the_caption_under_an_icon_is_an_obstacle(tmp_path):
    for y, want in ((1.55, 1), (1.2, 0)):
        d, p, a, b = start()
        q = p.box(4, 2, 0.6, 0.6, "icon caption", more=BELOW)
        n = p.line((2.5, 1.0), (5.5, 1.0), "req", begin=(a, "pin"), end=(b, "pin"), txt=(4, y))
        assert found(d, tmp_path) == [("C008", "error", q, n)] * want


def test_c008_the_caption_of_a_group_is_an_obstacle(tmp_path):
    d, p, a, b = start()
    g = p.group(4, 2, 0.6, 0.6, text="icon caption")
    p.xml[g][1] += "".join(f'<Cell N="{k}" V="{v}"/>' for k, v in BELOW.items())
    p.box(0.3, 0.3, 0.6, 0.6, "", into=g)
    n = p.line((2.5, 1.0), (5.5, 1.0), "req", begin=(a, "pin"), end=(b, "pin"), txt=(4, 1.57))
    assert found(d, tmp_path) == [("C008", "error", g, n)]


# ---------------------------------------------------------------- the letters, not the line spacing
@pytest.mark.parametrize("size", [3, 4, 8, 20, 40, 72])
@pytest.mark.parametrize("side", [1, -1])
def test_letters_on_a_box_are_found_at_every_size_and_line_spacing_is_not(tmp_path, size, side):
    """The box covers a third of the letters' height, or only spacing above (below) them."""
    line = size * 1.2 / 72
    edge = line * (0.3 if side > 0 else 0.25)                       # from the middle of the line to the end of the letters
    for into, want in ((edge - line * 0.18, 1), (edge + 0.002, 0)):
        d, p, a, b = start(h=14)
        q = p.box(4, 9 + side * (into + 1), 2, 2, "")
        n = p.line((2.5, 5), (5.5, 5), "no", begin=(a, 2), end=(b, 1), txt=(4, 9), size=size)
        assert found(d, tmp_path) == [("C008", "error", q, n)] * want
        d, p, a, b = start(h=14)
        t, s = p.note(4, 9, 4, 1.4, "no", size=size), p.note(4, 9 + side * (into + line * (0.25 if side > 0 else 0.3)), 4, 1.4, "no", size=size)
        assert found(d, tmp_path) == [("D004", "error", t, s)] * want


@pytest.mark.parametrize("size", [4, 8, 24])
def test_d004_a_text_between_two_lines_of_another(tmp_path, size):
    d = HandDoc()
    p = d.page()
    a, b = p.note(4, 4, 4, 1, "every sample\nexcept last", size=size), p.note(4, 4, 4, 1, "remark", size=size)
    assert found(d, tmp_path) == [("D004", "error", a, b)]


# ---------------------------------------------------------------- C004 / D004, C009
@pytest.mark.parametrize("fill", [0, 1])
def test_a_copy_left_on_its_original_is_one_finding(tmp_path, fill):
    d = HandDoc()
    p = d.page()
    a, b = p.box(3, 3, 1, 0.8, "pulse_a", fill=fill), p.box(3, 3, 1, 0.8, "pulse_a", fill=fill)
    x, y = p.note(6, 3, 1, 0.3, "remark"), p.note(6, 3, 1, 0.3, "remark")                     # texts without a box: no C004
    assert found(d, tmp_path) == [("C004", "warn", a, b), ("D004", "error", x, y)]


@pytest.mark.parametrize("share", [0.0, 0.5, 1.0])
def test_c009_a_shape_whose_ends_lie_on_one_of_its_edges(tmp_path, share):
    """0.4 in high, its ends at the bottom, in the middle or at the top of it."""
    for off, want in ((0.0, 0), (0.05, 1)):
        d, p, a, b = start()
        n = p.line((3, 2), (5, 2), "", geo=[(0, 0.4 * share), (1, 0), (1.1, 0.4), (2, 0.4 * share)], master=None, begin=(a, "pin"), end=(b, "pin"),
                   shift=(0.0, 0.2 - 0.4 * share + off))
        assert found(d, tmp_path) == [("C009", "error", n)] * want


# ---------------------------------------------------------------- the limits, from both sides
def test_c009_pin_tol(tmp_path):
    for off, want in ((0.009, 0), (0.011, 1)):
        d, p, a, b = start()
        n = p.line((3, 2), (5, 2), "", begin=(a, "pin"), end=(b, "pin"), shift=(0, off))
        assert found(d, tmp_path) == [("C009", "error", n)] * want


def test_c010_glue_tol(tmp_path):
    for off, want in ((0.019, 0), (0.021, 1)):
        d, p, a, b = start()
        n = p.line((2.5, 5), (5.5, 5 + off), "", begin=(a, 2), end=(b, 1))
        assert found(d, tmp_path) == [("C010", "error", b, n)] * want


def test_c011_gap(tmp_path):
    for gap, want in ((0.199, 1), (0.201, 0)):
        d, p, a, b = start()
        n, m = (p.line((3, y), (5, y), "", begin=(a, "pin"), end=(b, "pin")) for y in (2, 2 + gap))
        assert found(d, tmp_path) == [("C011", "warn", n, m)] * want


def test_c013_off_page(tmp_path):
    for off, want in ((0.049, 0), (0.051, 1)):
        d, p, a, b = start()
        n = p.line((3, 1), (5, 1), "", begin=(a, "pin"), end=(b, "pin"), via=((3, -off), (5, -off)))
        assert found(d, tmp_path) == [("C013", "warn", n)] * want


# ---------------------------------------------------------------- what is not judged
def test_a_connector_visio_has_yet_to_walk_is_not_judged_by_its_stored_route(tmp_path):
    for walking, want in ((True, []), (False, ["C009", "C010", "C013"])):
        d, p, a, b = start()
        f = {"BeginX": (3, "_WALKGLUE(BegTrigger,EndTrigger,WalkPreference)")} if walking else {}
        p.line((3, 1), (5, 1), "", begin=(a, 2), end=(b, "pin"), via=((3, -1), (5, -1)), shift=(0.3, 0), more=f)
        assert [x[0] for x in found(d, tmp_path)] == want


def test_the_inside_of_one_symbol_is_not_judged(tmp_path):
    """Two texts, and a line's text on a box, inside one instance of a master; the same in a plain group are findings."""
    for master, want in (("", ["C008", "D004"]), (' Master="2"', [])):
        d, p, a, b = start()
        g = p.group(4, 2, 2, 1)
        p.xml[g][0] += master
        p.note(0.5, 0.25, 0.8, 0.3, "one remark", into=g)
        p.note(0.5, 0.27, 0.8, 0.3, "two remarks", into=g)
        p.box(1.5, 0.75, 0.6, 0.3, "", into=g)
        p.line((1, 0.4), (1.9, 0.4), "req", into=g, txt=(1.5, 0.75))
        assert [x[0] for x in found(d, tmp_path)] == want
