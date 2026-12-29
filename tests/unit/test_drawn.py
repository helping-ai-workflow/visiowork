"""What vsdx/drawn.py reads from the XML: cells a shape leaves to its master, its style sheet or the theme, rows of every kind, texts whose
paragraphs differ. Documents as Visio stores them (hand_page.HandDoc(inherit=True)): a shape holds only what differs from its master."""
import math
import pathlib
import zipfile

import pytest
from hand_page import HandDoc

from visiowork import fontw
from visiowork.check import check
from visiowork.vsdx import read
from visiowork.vsdx.drawn import drawn

GAP_M = 4 / 72                   # the text margins of the style sheet


def shapes(d, tmp_path):
    return drawn(read.read(d.save(tmp_path / "d.vsdx")).pages[0]).shapes


def found(d, tmp_path):
    return sorted((v.rule, v.severity, *sorted(v.shape_ids)) for v in check(d.save(tmp_path / "d.vsdx")).violations)


def one_box(tmp_path, *a, doc=None, **kw):
    d = doc or HandDoc()
    n = d.page().box(*a, **kw)
    return shapes(d, tmp_path)[n]


# ---------------------------------------------------------------- what a shape leaves to its master
def test_a_resized_instance_has_its_masters_outline_and_points_in_its_own_size(tmp_path):
    d = HandDoc(inherit=True)
    p = d.page()
    a, b = p.box(2, 5, 1, 1, ""), p.box(6, 5, 2, 0.8, "")
    s = shapes(d, tmp_path)
    assert s[a].box == pytest.approx((1.5, 4.5, 2.5, 5.5)) and s[b].box == pytest.approx((5, 4.6, 7, 5.4))
    assert s[a].filled and s[b].lined and len(s[b].bodies) == 1
    assert [s[b].connection(f"Connections.X{i}") for i in (1, 2, 3, 4)] == [pytest.approx(q) for q in ((5, 5), (7, 5), (6, 5.4), (6, 4.6))]


@pytest.mark.parametrize("inherit", [True, False])
def test_an_inheriting_document_is_judged_like_one_that_stores_everything(tmp_path, inherit):
    d = HandDoc(inherit=inherit)
    p = d.page()
    a, b = p.box(2, 5, 1, 0.8, "pipe_core"), p.box(6, 5, 1.6, 0.8, "check_unit")
    p.line((2.5, 5), (5.2, 5), "data", begin=(a, 2), end=(b, 1))
    assert found(d, tmp_path) == []
    q = p.box(4, 2, 2.4, 1, "xfer_a")
    n = p.line((2.5, 4.7), (5.2, 4.7), "req", begin=(a, "pin"), end=(b, "pin"), txt=(5, 2))           # on it only in its own size
    m = p.line((2, 4.6), (4.5, 1.6), "", begin=(a, 4), end=(q, 3))                                    # that point stands at (4, 2.5)
    assert found(d, tmp_path) == [("C008", "error", q, n), ("C010", "error", q, m)]


def test_rel_rows_are_shares_of_the_size(tmp_path):
    rows = [("RelMoveTo", {"X": 0, "Y": 0}), ("RelLineTo", {"X": 1, "Y": 0}), ("RelLineTo", {"X": 1, "Y": 1}), ("RelLineTo", {"X": 0, "Y": 1}),
            ("RelLineTo", {"X": 0, "Y": 0})]
    assert one_box(tmp_path, 4, 4, 2, 0.8, "", geo=rows, master=None).box == pytest.approx((3, 3.6, 5, 4.4))
    curve = [("RelMoveTo", {"X": 0, "Y": 0}), ("RelCubBezTo", {"X": 1, "Y": 0, "A": 0, "B": 1, "C": 1, "D": 1})]
    assert one_box(tmp_path, 4, 4, 2, 0.8, "", geo=curve, master=None).box == pytest.approx((3, 3.6, 5, 4.2))
    quad = [("RelMoveTo", {"X": 0, "Y": 0}), ("RelQuadBezTo", {"X": 1, "Y": 0, "A": 0.5, "B": 1})]
    assert one_box(tmp_path, 4, 4, 2, 0.8, "", geo=quad, master=None).box == pytest.approx((3, 3.6, 5, 4.0))


@pytest.mark.parametrize("bulge,want", [(0.3, (3, 2.7, 5, 3)), (-0.3, (3, 3, 5, 3.3))])
def test_an_arc_bends_to_the_side_its_bow_says(tmp_path, bulge, want):
    """A positive bow lies on the right of the way from the first point to the second."""
    geo = [(0, 0), ("ArcTo", {"X": 2, "Y": 0, "A": bulge})]
    assert one_box(tmp_path, 4, 3.5, 2, 1, "", geo=geo, master=None).box == pytest.approx(want, abs=0.01)


# ---------------------------------------------------------------- texts
def width_of(s):
    (_, r), = s.text_box.parts
    return math.dist(r[0], r[1])


def test_a_text_without_a_font_of_its_own_takes_the_style_sheets(tmp_path):
    s = one_box(tmp_path, 4, 4, 3, 1, "alarm_hub", font=None, master=None)
    assert s.text_box.font == "Calibri" and width_of(s) == pytest.approx(fontw.width("alarm_hub", 12, "Calibri"))


def test_a_themed_font_is_that_of_the_theme(tmp_path):
    s = one_box(tmp_path, 4, 4, 3, 1, "alarm_hub", font=None, master=None, doc=HandDoc(theme="Courier New"))
    assert s.text_box.font == "Courier New" and width_of(s) == pytest.approx(9 * 0.6 * 12 / 72, abs=0.001)


def test_a_text_shown_in_capitals_is_as_wide_as_its_capitals(tmp_path):
    caps = '<Section N="Character"><Row IX="0"><Cell N="Font" V="Arial"/><Cell N="Size" V="0.125"/><Cell N="Case" V="1"/></Row></Section>'
    s = one_box(tmp_path, 4, 4, 3, 1, "illicit", font=None, master=None, extra=caps)
    assert width_of(s) == pytest.approx(fontw.width("ILLICIT", 9, "Arial")) and width_of(s) > 1.3 * fontw.width("illicit", 9, "Arial")


def test_a_vertical_text_runs_down_its_box(tmp_path):
    s = one_box(tmp_path, 4, 4, 0.4, 2, "alarm_hub", master=None, more={"TextDirection": 1})
    r = s.text_box.rect
    w = fontw.width("alarm_hub", 8, "Arial")
    assert max(q[1] for q in r) - min(q[1] for q in r) == pytest.approx(w)
    assert max(q[0] for q in r) - min(q[0] for q in r) == pytest.approx(8 * 1.2 / 72)


def spans(s):
    return [(t, r[0][0], r[1][0], r[0][1], r[3][1]) for t, r in s.text_box.parts]


def test_every_paragraph_is_aligned_by_its_own_row(tmp_path):
    s = one_box(tmp_path, 4, 4, 2, 1, ("left", "middle", "right one", "right two"), master=None, halign=({"HorzAlign": 0}, {"HorzAlign": 1}, {"HorzAlign": 2}, {"HorzAlign": 2}))
    a, b, c, e = spans(s)
    assert a[1] == pytest.approx(3 + GAP_M) and (b[1] + b[2]) / 2 == pytest.approx(4) and c[2] == e[2] == pytest.approx(5 - GAP_M)


def test_a_wrapped_paragraph_keeps_its_row_and_a_blank_one_has_its_own(tmp_path):
    s = one_box(tmp_path, 4, 4, 1, 2, ("one two three four five six", "", "end"), master=None,
                halign=({"HorzAlign": 2}, {"SpLine": -3}, {"HorzAlign": 0}))
    *first, last = spans(s)
    assert len(first) > 1 and all(x[2] == pytest.approx(4.5 - GAP_M) for x in first) and last[1] == pytest.approx(3.5 + GAP_M)
    assert first[-1][3] - last[4] == pytest.approx(3 * 8 / 72)


def test_line_spacing_and_the_space_round_a_paragraph_are_its_own(tmp_path):
    em = 8 / 72
    s = one_box(tmp_path, 4, 4, 2, 2, ("a", "b", "c"), master=None, valign=0,
                halign=({"SpLine": -1.0, "SpAfter": 0.1}, {"SpLine": -2.0, "SpBefore": 0.05}, {"SpLine": 0.2}))
    a, b, c = spans(s)
    top = 5 - GAP_M
    assert (a[4], a[3]) == pytest.approx((top, top - em))
    assert (b[4], b[3]) == pytest.approx((top - em - 0.15, top - 3 * em - 0.15))
    assert (c[4], c[3]) == pytest.approx((top - 3 * em - 0.15, top - 3 * em - 0.35))


def test_a_finding_follows_the_alignment_of_the_second_paragraph(tmp_path):
    for second, want in ((0, 1), (2, 0)):
        d = HandDoc()
        p = d.page()
        a, b = p.box(2, 5, 1, 0.8, "pipe_core"), p.box(8, 5, 1, 0.8, "check_unit")
        q = p.box(3.7, 6.93, 0.5, 0.1, "")
        n = p.line((2.5, 5), (7.5, 5), ("s0", "alarm"), begin=(a, 2), end=(b, 1), txt=(4.5, 7), txtw=2.0, txth=0.4, halign=({"HorzAlign": 2}, {"HorzAlign": second}))
        assert found(d, tmp_path) == [("C008", "error", q, n)] * want


# ---------------------------------------------------------------- packages other programs write
def rewrite(src, dst, change):
    with zipfile.ZipFile(src) as z, zipfile.ZipFile(dst, "w") as o:
        for n in z.namelist():
            t = change(n, z.read(n).decode("utf-8"))
            if t is not None:
                o.writestr(n, t)
    return str(dst)


def small(tmp_path):
    d = HandDoc()
    p = d.page()
    a, b = p.box(2, 5, 1, 0.8, "pipe_core"), p.box(6, 5, 1, 0.8, "check_unit")
    p.line((2.5, 5), (5.5, 5), "data", begin=(a, 2), end=(b, 1))
    n = p.line((3, 2), (5, 2))
    return d.save(tmp_path / "d.vsdx"), [("C012", "warn", n)]


def results(f, code=0):
    from visiowork import audit
    r = f + ".yaml"
    assert audit.main(["--doc", f, "--via", "xml", "--report", r]) == code and pathlib.Path(r).exists()
    return [(v.rule, v.severity, *v.shape_ids) for v in check(f).violations]


@pytest.mark.parametrize("empty", ["", "<Shapes/>"])
@pytest.mark.parametrize("part", ["master1.xml", "master2.xml"])
def test_a_master_without_a_shape_is_an_error_where_it_is_used(tmp_path, empty, part):
    """master1.xml is that of the two boxes; no shape uses master2.xml."""
    import re
    f, want = small(tmp_path)
    g = rewrite(f, tmp_path / "e.vsdx", lambda n, t: re.sub(r"<Shapes>.*</Shapes>", empty, t) if n.endswith("masters/" + part) else t)
    used = part == "master1.xml"
    assert sorted(results(g, int(used))) == sorted(want + [("C014", "error", 1, 2)] * used)


def test_a_shape_that_names_a_missing_master_is_an_error_and_judged_as_one_without(tmp_path):
    f, want = small(tmp_path)
    g = rewrite(f, tmp_path / "e.vsdx", lambda n, t: t.replace('Master="2"', 'Master="77"') if "pages/page1" in n else t)
    assert sorted(results(g, 1)) == sorted(want + [("C014", "error", 1, 2)])


def test_the_children_of_a_missing_master_do_not_take_another_ones_cells(tmp_path):
    d = HandDoc()
    p = d.page()
    g = p.group(4, 4, 2, 2)
    k = p.group(1, 1, 1, 1, into=g)
    c = p.box(0.5, 0.5, 0.4, 0.2, "", into=k, master=None)
    p.xml[g][0] += ' Master="2"'
    p.xml[k][0] += ' Master="77"'
    p.xml[c][0] += ' MasterShape="5"'
    s = shapes(d, tmp_path)
    assert s[g].mel is not None and s[k].mel is None and s[c].mel is None
    p.xml[k][0] = p.xml[k][0].replace("77", "2")
    p.xml[c][0] = p.xml[c][0].replace('"5"', '"99"')                              # the master is there, that shape of it is not
    assert shapes(d, tmp_path)[c].mel is None
    assert results(d.save(tmp_path / "d.vsdx")) == []


def test_absolute_targets_of_relationships_are_read(tmp_path):
    f, want = small(tmp_path)

    def absolute(n, t):
        if n.endswith("masters.xml.rels"):
            return t.replace('Target="master', 'Target="/visio/masters/master')
        return t.replace('Target="page', 'Target="/visio/pages/page') if n.endswith("pages.xml.rels") else t
    assert results(rewrite(f, tmp_path / "e.vsdx", absolute)) == want
