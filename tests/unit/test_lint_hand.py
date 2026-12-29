"""`check` / `audit --via xml` on pages a person drew (visiowork/lint/hand.py). Every document is written by hand_page.HandDoc from raw XML.
A finding is compared as (rule, severity, shape ids)."""
import math
import pathlib
import re
import xml.etree.ElementTree as ET
import zipfile

import pytest
import yaml
from hand_page import MASTERS, HandDoc

import hand_random
from visiowork import audit
from visiowork.__main__ import main
from visiowork.check import check
from visiowork.lint import hand, runner
from visiowork.vsdx import read
from visiowork.vsdx.drawn import drawn
from visiowork.vsdx.xml import V

ROOT = pathlib.Path(__file__).resolve().parents[2]
TNR = "Times New Roman"


def rep_of(d, tmp_path, **kw):
    return check(d.save(tmp_path / "d.vsdx"), **kw)


def found(d, tmp_path, **kw):
    return sorted((v.rule, v.severity, *sorted(v.shape_ids)) for v in rep_of(d, tmp_path, **kw).violations)


def pair(d=None, **kw):
    """(doc, page, left box, right box): two boxes with a gap of 3 in between them at y = 5."""
    d = d or HandDoc()
    p = d.page(**kw)
    return d, p, p.box(2, 5, 1, 0.8, "pipe_core"), p.box(6, 5, 1, 0.8, "check_unit")


NET = '<Section N="Property"><Row N="Net"><Cell N="Value" V="data" U="STR"/></Row></Section>'
ONE = '<Section N="User"><Row N="One"><Cell N="Value" V="1"/></Row></Section>'


# ---------------------------------------------------------------- whose page
def test_a_clean_hand_drawn_page_has_no_finding_and_is_named(tmp_path):
    d, p, a, b = pair()
    p.line((2.5, 5), (5.5, 5), "data", begin=(a, 2), end=(b, 1))
    r = rep_of(d, tmp_path)
    assert r.violations == [] and r.hand_drawn == [(1, "Overview")] and r.to_dict()["hand_drawn_pages"] == [1]


@pytest.mark.parametrize("mark", [NET, NET.replace('"Net"', '"BkRole"'), NET.replace('"Net"', '"Scope"'), ONE.replace('"One"', '"IsWD"')])
@pytest.mark.parametrize("nested", [False, True])
def test_one_visiowork_shape_makes_it_an_ordinary_page(tmp_path, mark, nested):
    d, p, a, b = pair()
    g = p.group(4, 2, 2, 1) if nested else None
    p.box(1 if nested else 4, 0.5 if nested else 2, 1, 0.5, "", extra=mark, into=g)
    r = rep_of(d, tmp_path)
    assert r.hand_drawn == [] and "hand_drawn_pages" not in r.to_dict()
    assert {v.rule for v in r.violations} >= {"C003", "D005"}                 # judged as before


@pytest.mark.parametrize("extra", [ONE, NET.replace('"Net"', '"BkCount"'), NET.replace('"Net"', '"Bkgd"')])
@pytest.mark.parametrize("nested", [False, True])
def test_a_cell_one_or_a_row_that_starts_like_ours_is_no_mark(tmp_path, extra, nested):
    d, p, a, b = pair()
    g = p.group(4, 2, 2, 1) if nested else None
    p.box(1 if nested else 4, 0.5 if nested else 2, 1, 0.5, "", extra=extra, into=g)
    r = rep_of(d, tmp_path)
    assert r.hand_drawn == [(1, "Overview")] and r.violations == []


def test_shape_data_of_somebody_else_is_no_mark(tmp_path):
    d, p, a, b = pair()
    p.box(4, 2, 1, 0.5, "", extra=NET.replace('"Net"', '"Owner"') + NET.replace('"Net"', '"Lane"') + NET.replace('"Net"', '"role"') + ONE.replace('"One"', '"visVersion"'))
    assert rep_of(d, tmp_path).hand_drawn == [(1, "Overview")]


def test_the_list_of_visiowork_masters_is_that_of_the_stencil():
    with zipfile.ZipFile(ROOT / "stencil" / "visiowork.vssx") as z:
        names = {m.get("NameU") for m in ET.fromstring(z.read("visio/masters/masters.xml")).iter(V + "Master")}
    assert names - {"Dynamic connector"} == hand.OWN_MASTERS | hand.PLAIN_MASTERS
    assert not (hand.OWN_MASTERS | hand.PLAIN_MASTERS) & set(MASTERS)


def test_the_pages_visiowork_ships_are_not_foreign():
    for f in sorted((ROOT / "tests/fixtures").rglob("*.vsdx")):
        for pg in read.read(str(f)).pages:
            assert not hand.is_foreign(pg), (f, pg.name)


def test_an_empty_page_is_not_hand_drawn_and_asks_for_no_stencil(tmp_path):
    d = HandDoc()
    d.page("Empty")
    assert rep_of(d, tmp_path).hand_drawn == []
    d, p, a, b = pair(name="Overview")
    d.page("Spare")
    r = rep_of(d, tmp_path)
    assert r.hand_drawn == [(1, "Overview")] and r.violations == []


def test_a_document_with_a_hand_drawn_and_a_marked_page(tmp_path):
    d, p, a, b = pair(name="Overview")
    p.box(8, 1, 0.5, 0.5)
    q = d.page("Marked")
    q.box(3, 3, 1, 1, "", extra=NET)
    r = rep_of(d, tmp_path)
    assert r.hand_drawn == [(1, "Overview")]
    assert {(v.rule, v.page) for v in r.violations if v.rule in ("C003", "D005")} == {("C003", 2), ("D005", 1)}               # D005 is about the document: always page 1
    assert not [v for v in r.violations if v.page == 1 and v.rule != "D005"]
    assert rep_of(d, tmp_path, pages=[1]).hand_drawn == [(1, "Overview")] and rep_of(d, tmp_path, pages=[2]).hand_drawn == []


def test_check_and_audit_say_which_pages_were_hand_drawn(tmp_path, capsys):
    d, p, a, b = pair(name="總覽")
    p.line((3, 2), (5, 2))
    f = d.save(tmp_path / "d.vsdx")
    assert main(["check", "--doc", f]) == 0
    assert "hand-drawn page(s), judged by the rules for pages visiowork did not draw: 1 '總覽'" in capsys.readouterr().out
    out = tmp_path / "r.yaml"
    assert audit.main(["--doc", f, "--via", "xml", "--report", str(out)]) == 0
    assert "hand-drawn page(s)" in capsys.readouterr().out
    r = yaml.safe_load(out.read_text(encoding="utf-8"))
    assert r["hand_drawn_pages"] == [1]
    assert [(v["rule"], v["severity"]) for v in r["violations"]] == [("C012", "warn")]


def test_a_bad_hand_drawn_key_is_refused(tmp_path):
    f = tmp_path / "r.yaml"
    for bad in ("maybe", "{severity: loud}", "{checks: x}"):
        f.write_text(f"- {{id: X1, severity: warn, check: 'visiowork.lint.common:c005', applies: any, auto_fixable: false, message: m, hand_drawn: {bad}}}\n")
        with pytest.raises(ValueError, match="hand_drawn"):
            runner.load_rules([str(f)])


# ---------------------------------------------------------------- the rules that are there already
def test_no_container_title_or_stencil_is_asked_of_a_hand_drawn_page(tmp_path):
    d, p, a, b = pair()
    p.box(4, 2, 1, 0.5, "alarm_hub", master=None)
    p.box(4, 7, 1, 0.5, "")
    assert found(d, tmp_path) == []


def test_c004_nesting_is_no_finding_and_a_partial_overlap_is_a_warning(tmp_path):
    d = HandDoc()
    p = d.page()
    p.box(4, 4, 6, 4)
    p.box(4, 4, 3, 2)
    p.box(2.0, 2.5, 2.02, 0.8, master="Plain")                                  # touches the outer border by 0.01 in
    a, b = p.box(8.5, 1, 1, 1), p.box(9.2, 1.5, 1, 1)
    assert found(d, tmp_path) == [("C004", "warn", a, b)]


def test_an_unglued_end_is_one_warning(tmp_path):
    d, p, a, b = pair()
    n = p.line((2.5, 5), (4, 5), "", begin=(a, 2))
    t = p.line((3, 2), (5, 2), "req")
    r = rep_of(d, tmp_path)
    assert sorted((v.rule, v.severity, v.shape_ids) for v in r.violations) == [("C001", "warn", [n]), ("C001", "warn", [t])]
    m = {v.shape_ids[0]: v.message for v in r.violations}
    assert "'Overview'" in m[n] and "end at (4.00, 5.00)" in m[n] and "'req'" in m[t] and "begin at (3.00, 2.00) and end" in m[t]


def test_d004_two_texts_on_each_other(tmp_path):
    d = HandDoc()
    p = d.page()
    a, b = p.note(3, 3, 2, 0.4, "one remark"), p.note(3.2, 3.05, 2, 0.4, "two remarks")
    p.note(3, 5, 2, 0.4, "far away")
    assert found(d, tmp_path) == [("D004", "error", a, b)]


def test_d004_a_text_is_hidden_only_where_it_is_covered_itself(tmp_path):
    """A small box behind a bigger one, its caption moved below both: seen, and printed over by another caption there. Left in its box it is not."""
    for y, want in ((-0.6, 1), (0.1, 0)):
        d = HandDoc()
        p = d.page()
        below = {"TxtPinX": 0.2, "TxtPinY": y, "TxtWidth": 1, "TxtHeight": 0.2, "TxtLocPinX": 0.5, "TxtLocPinY": 0.1}
        a = p.box(3, 3, 0.4, 0.2, "s0 low", more=below)
        b = p.box(3, 3, 1, 1, "s1 low", more={**below, "TxtPinX": 0.5, "TxtPinY": y + 0.4})
        assert found(d, tmp_path) == [("D004", "error", a, b)] * want


def test_c004_a_copy_left_on_its_original(tmp_path):
    d = HandDoc()
    p = d.page()
    a, b = p.box(3, 3, 1, 0.8, "pulse_a"), p.box(3, 3, 1, 0.8, "pulse_a")
    p.box(6, 3, 1, 0.8, "", line=0)                                             # a fill and a border of one size: a way to draw a box
    p.box(6, 3, 1, 0.8, "pulse_b", fill=0)
    assert found(d, tmp_path) == [("C004", "warn", a, b)]


@pytest.mark.parametrize("l_first", [True, False])
def test_c004_a_box_in_the_notch_of_an_l(tmp_path, l_first):
    ell = [(0, 0), (2, 0), (2, 0.6), (0.6, 0.6), (0.6, 2), (0, 2), (0, 0)]
    for y, want in ((3.3, 0), (2.9, 1)):
        d = HandDoc()
        p = d.page()
        for k in (0, 1) if l_first else (1, 0):
            p.box(8.6, y, 1, 1) if k else p.box(8, 3, 2, 2, geo=ell)
        assert found(d, tmp_path) == [("C004", "warn", 1, 2)] * want


# ---------------------------------------------------------------- lines of other kinds
def test_a_connector_with_many_bends_is_a_line_and_a_grouped_arrow_is_not(tmp_path):
    d, p, a, b = pair()
    via = [(3 + 0.4 * (i // 2 + i % 2), 2 + 0.5 * (i // 2 % 2)) for i in range(12)]
    n = p.line((3, 2), (6, 3), via=via)
    g = p.group(8, 2, 2, 0.4)
    p.xml[g][1] += "".join(f'<Cell N="{c}" V="{v}"/>' for c, v in (("BeginX", 7), ("BeginY", 2), ("EndX", 9), ("EndY", 2)))
    p.box(1, 0.2, 2, 0.4, "", into=g)
    assert found(d, tmp_path) == [("C012", "warn", n)]


def test_a_connector_stored_without_a_route_is_judged_by_its_ends(tmp_path):
    d, p, a, b = pair()
    n = p.line((3, 2), (6, 2))
    p.xml[n][1] = re.sub(r'<Section N="Geometry".*?</Section>', "", p.xml[n][1])
    r = rep_of(d, tmp_path)
    assert [(v.rule, v.shape_ids) for v in r.violations] == [("C012", [n])] and "(3.00, 2.00) to (6.00, 2.00)" in r.violations[0].message


def test_a_page_read_through_visio_leaves_out_plain_texts_and_hidden_layers(tmp_path):
    """The audit model alone, as the COM reader fills it."""
    d, p, a, b = pair()
    p.layers = [("Notes", 0)]
    p.note(2.5, 5, 1, 0.3, "remark")
    p.line((3, 2), (6, 2), more={"LayerMember": "0"})
    n = p.line((3, 1), (6, 1))
    doc = read.read(d.save(tmp_path / "d.vsdx"))
    for pg in doc.pages:
        pg.__dict__.pop("_source")
    rep = runner.run(doc, audit.default_rules(None), runner.LintCtx())
    assert rep.hand_drawn and [(v.rule, v.shape_ids) for v in rep.violations] == [("C012", [n])]


# ---------------------------------------------------------------- C008 (A1)
def test_c008_says_when_a_width_is_an_estimate(tmp_path):
    for font, want in (("Some Font", True), ("Arial", False)):
        d, p, a, b = pair()
        p.line((2.5, 5), (5.5, 5), "data", begin=(a, 2), end=(b, 1), txt=(5.6, 5), font=font)
        (v,) = rep_of(d, tmp_path).violations
        assert v.rule == "C008" and ("no table for the font Some Font" in v.message) is want


def test_c008_a_label_block_widened_by_hand_is_judged_by_its_text(tmp_path):
    """The block is 1.50 in wide, the text in it 0.81 in: the box 0.19 in beside the text is clear, one 0.06 in into it is not."""
    for gap, want in ((0.19, 0), (-0.06, 1)):
        d, p, a, b = pair()
        x = 4 + 0.8105 / 2 + gap
        q = p.box(x + 0.3, 5.5, 0.6, 0.5, "s0")
        n = p.line((2.5, 5), (5.5, 5), "12.3456MHz", begin=(a, 2), end=(b, 1), font=TNR, size=11, txtw=1.5, txt=(4, 5.5))
        assert found(d, tmp_path) == [("C008", "error", q, n)] * want


def test_c008_a_label_is_judged_with_the_lines_it_is_wrapped_into(tmp_path):
    """1.20 in of text in a block of 1.00 in: two lines, which reach a box one line stays clear of."""
    for tw, want in ((1.0, 1), (1.5, 0)):
        d, p, a, b = pair()
        q = p.box(4, 5.77, 0.5, 0.3, "s0")
        n = p.line((2.5, 5), (5.5, 5), "second_a / start_b", begin=(a, 2), end=(b, 1), font=TNR, size=12, txtw=tw, txt=(4, 5.47))
        assert found(d, tmp_path) == [("C008", "error", q, n)] * want
    assert "in 2 lines" in next(iter(rep_of_lines(tmp_path).violations)).message


def rep_of_lines(tmp_path):
    d, p, a, b = pair()
    p.box(4, 5.77, 0.5, 0.3, "s0")
    p.line((2.5, 5), (5.5, 5), "second_a / start_b", begin=(a, 2), end=(b, 1), font=TNR, size=12, txtw=1.0, txt=(4, 5.47))
    return rep_of(d, tmp_path)


def test_c008_two_line_texts_and_a_free_text(tmp_path):
    d, p, a, b = pair()
    n = p.line((2.5, 5), (5.5, 5), "data", begin=(a, 2), end=(b, 1), txt=(4, 6))
    m = p.line((2.5, 4.7), (5.5, 4.7), "req", begin=(a, "pin"), end=(b, "pin"), txt=(4.1, 6.05))
    k = p.line((2.5, 5.3), (5.5, 5.3), "ack", begin=(a, "pin"), end=(b, "pin"), txt=(4, 2))
    t = p.note(4, 2, 1, 0.3, "remark")
    assert found(d, tmp_path) == [("C008", "error", n, m), ("C008", "error", k, t)]


@pytest.mark.parametrize("ang,fx,fy", [(0, 0, 0), (math.pi / 2, 0, 0), (math.pi, 1, 0), (0.6, 0, 1), (-math.pi / 2, 1, 1)])
def test_c008_in_turned_and_flipped_groups(tmp_path, ang, fx, fy):
    """The obstacle is a box in a group in a group; the label stands on it, or 1 in beside it, wherever the group turns it."""
    d, p, a, b = pair()
    g = p.group(4, 7, 2, 2, angle=ang, flipx=fx, flipy=fy)
    k = p.group(1.5, 1, 1, 1, into=g)
    q = p.box(0.5, 0.5, 0.5, 0.5, "s0", into=k)
    lx = 0.5 * (-1 if fx else 1)
    on = (4 + lx * math.cos(ang), 7 + lx * math.sin(ang))
    off = (4 - 2.2 * lx * math.cos(ang), 7 - 2.2 * lx * math.sin(ang))
    s = drawn(read.read(d.save(tmp_path / "g.vsdx")).pages[0]).shapes[q].box
    assert ((s[0] + s[2]) / 2, (s[1] + s[3]) / 2) == pytest.approx(on)
    n = p.line((2.5, 5), (5.5, 5), "data", begin=(a, 2), end=(b, 1), txt=on)
    p.line((2.5, 4.7), (5.5, 4.7), "data", begin=(a, "pin"), end=(b, "pin"), txt=off)
    assert found(d, tmp_path) == [("C008", "error", q, n)]


def test_c008_frames_and_backgrounds_are_no_obstacles(tmp_path):
    d = HandDoc()
    p = d.page()
    p.box(4, 5, 7.6, 4, "chip_top", valign=0)                                      # a frame round everything, with a heading
    p.box(4, 5, 2, 2, "", line=0)                                               # a fill-only background only the line runs over
    a, b = p.box(1, 5, 1, 0.8, "pipe_core"), p.box(7, 5, 1, 0.8, "check_unit")
    p.line((1.5, 5), (6.5, 5), "data", begin=(a, 2), end=(b, 1), txt=(4, 5.1))
    assert found(d, tmp_path) == []
    n = p.line((1.5, 4.8), (6.5, 4.8), "req", begin=(a, "pin"), end=(b, "pin"), txt=(4, 6.88))                 # on the heading
    assert found(d, tmp_path) == [("C008", "error", 1, n)]


def test_c008_follows_a_page_scale(tmp_path):
    """8 pt is 8 pt on paper: at 1 : 2 the same text covers twice as many drawing inches."""
    for scale, want in ((1.0, 0), (0.5, 1)):
        d, p, a, b = pair(scale=scale)
        q = p.box(4.6, 5.5, 0.6, 0.4, "", fill=1)
        n = p.line((2.5, 5), (5.5, 5), "12.3456MHz", begin=(a, 2), end=(b, 1), font=TNR, txtw=1.4, txt=(4, 5.5))
        assert found(d, tmp_path) == [("C008", "error", q, n)] * want


def label_beside(d_x, text, halign, y, font="Arial"):
    """A label (0.111 in high lines of 8 pt x 1.2 = 0.133 in) whose block of 2 in ends at / starts at x = 4, a box from 4 -+ d_x on, 0.5 in high at y."""
    d, p, a, b = pair(w=14)
    sign = -1 if halign == 0 else 1                                               # left-aligned: the box is on the right
    q = p.box(4 - sign * (d_x + 0.5), y, 1, 0.2, "")
    n = p.line((2.5, 8), (5.5, 8), text, begin=(a, "pin"), end=(b, "pin"), txt=(4 - sign * 0.95, 7), txtw=2.0, halign=halign, font=font)
    return d, q, n


@pytest.mark.parametrize("halign", [0, 2])
def test_c008_is_judged_line_by_line(tmp_path, halign):
    """Two short lines, a blank one, two long ones. The box reaches over the block beside the short lines: no letter is near it. Lower it to the
    long lines and the message names the line and what is covered of it, not of the block."""
    text = "s0\nreq\n\nevery sample except last pulse\nnotes"
    d, q, n = label_beside(0.5, text, halign, 7.2)
    assert found(d, tmp_path) == []
    d, q, n = label_beside(0.5, text, halign, 7.0)                                # the blank line
    assert found(d, tmp_path) == []
    d, q, n = label_beside(0.5, text, halign, 7 - 0.1333)
    (v,) = rep_of(d, tmp_path).violations
    assert (v.rule, v.shape_ids) == ("C008", [n, q])
    assert "'every sample except last pulse'" in v.message and " x 0.13 in " in v.message and "notes" not in v.message.split(":", 2)[2]


@pytest.mark.parametrize("font,want", [("Arial", 1), ("Some Font", 0), ("Some Mono", 1)])
def test_c008_an_estimate_reports_only_what_a_narrower_font_would_not_clear(tmp_path, font, want):
    """The text ends 0.05 in inside the box in Arial, 0.1 in before it at 0.85 of Arial's widths."""
    from visiowork import fontw
    text = "valid packet if ok"
    d, p, a, b = pair()
    w = fontw.width(text, 8, "Arial")
    q = p.box(3 + w - 0.05 + 0.5, 7, 1, 0.3, "")
    n = p.line((2.5, 8), (5.5, 8), text, begin=(a, "pin"), end=(b, "pin"), txt=(4 - 4 / 72, 7), txtw=2.0, halign=0, font=font)
    assert found(d, tmp_path) == [("C008", "error", q, n)] * want


def test_d004_texts_are_judged_line_by_line(tmp_path):
    for y, want in ((5.1, 0), (4.95, 1)):
        d = HandDoc()
        p = d.page()
        a = p.note(4, 5, 2, 0.6, "s0\nevery sample except last pulse", halign=0)
        b = p.note(3.6, y, 1, 0.15, "remark")
        assert found(d, tmp_path) == [("D004", "error", a, b)] * want


@pytest.mark.parametrize("font", ["Arial", "Some Font", "Some Mono"])
def test_d004_a_line_beside_a_text_does_not_run_through_it(tmp_path, font):
    """People end a text at a line. Through its middle, or along its letters, is another thing; between two lines of text is not."""
    d, p, a, b = pair(w=14)

    def wire(p1, p2):
        return p.line(p1, p2, begin=(a, "pin"), end=(b, "pin"))
    for k, gap in enumerate((0.0, 0.02, 0.05, -0.05)):                           # the last letter ends so far before the line (after it)
        p.note(9 - 0.5 - gap + 4 / 72, 1 + k, 1, 0.2, "bus-a (128b)", halign=2, font=font)
        p.note(9 + 0.5 + gap - 4 / 72, 1.5 + k, 1, 0.2, "bus-b (128b)", halign=0, font=font)
    wire((9, 0.2), (9, 5.5))
    p.note(4, 2, 3, 0.4, "every sample\nexcept last pulse", font=font)
    wire((2.5, 2.0), (5.5, 2.0))                                                 # between its two lines
    p.note(4, 3, 3, 0.4, "sample tick", font=font)
    wire((2.5, 2.945), (5.5, 2.945))                                             # an underline
    assert found(d, tmp_path) == []
    t = p.note(12, 5, 1, 0.3, "alarm_hub", font=font)
    m = p.note(12, 3, 1.5, 0.3, "pipe_core", font=font)
    s = p.note(12, 1, 0.5, 0.3, "s0", font=font)
    v = wire((12, 0.5), (12, 5.5))
    h = wire((10.5, 3.01), (13.5, 3.01))
    assert found(d, tmp_path) == sorted([("D004", "warn", t, v), ("D004", "warn", m, v), ("D004", "warn", s, v), ("D004", "warn", m, h)])


# ---------------------------------------------------------------- C009 (A2)
@pytest.mark.parametrize("a,b,kw", [((2.5, 5), (5.5, 5), {}), ((5.5, 6), (3, 2), {}), ((2.5, 5), (5.5, 5), {"loc": 0.25}), ((3, 2), (4, 6), {"loc": 0.0}),
                                    ((2.5, 5), (5.5, 2), {"via": ((4, 5), (4, 2))}), ((3, 2), (3, 6), {"via": ((3.5, 2), (3.5, 6))})])
def test_c009_a_line_away_from_its_ends(tmp_path, a, b, kw):
    for shift, want in (((0.0, 0.0), 0), ((0.005, 0.0), 0), ((0.0, 0.03), 1), ((0.75, -0.4), 1)):
        d, p, x, y = pair()
        n = p.line(a, b, begin=(x, "pin"), end=(y, "pin"), shift=shift, **kw)
        assert [f for f in found(d, tmp_path) if f[0] == "C009"] == [("C009", "error", n)] * want


def test_c009_an_off_centre_pin_moved_to_the_middle(tmp_path):
    d, p, a, b = pair()
    n = p.line((2.5, 5), (5.5, 5), begin=(a, 2), end=(b, 1), loc=0.25, shift=(0.75, 0.0))
    assert found(d, tmp_path) == [("C009", "error", n)]


def test_c009_inside_a_group_and_a_block_arrow(tmp_path):
    d, p, a, b = pair()
    p.arrow((3, 2), (5, 2.5))
    n = p.arrow((3, 1), (5, 1.5), shift=(0.2, 0))
    g = p.group(8, 5, 2, 2, angle=0.5, flipx=1)
    p.line((0.2, 1), (1.8, 1.5), into=g)
    m = p.line((0.2, 0.2), (1.8, 0.7), into=g, shift=(0, 0.1))
    assert found(d, tmp_path) == [("C009", "error", n), ("C009", "error", m)]


# ---------------------------------------------------------------- C010 (A3)
@pytest.mark.parametrize("names", [None, ("west", "east", "north", "south")])
@pytest.mark.parametrize("ang,fx,fy", [(0, 0, 0), (math.pi / 2, 0, 0), (0.4, 1, 0), (math.pi, 0, 1)])
def test_c010_glued_ends_off_their_connection_point(tmp_path, names, ang, fx, fy):
    """The point is the target's, in a flipped group in a turned group; numbered and named rows."""
    d, p, a, b = pair()
    g = p.group(8, 3, 2, 2, angle=ang)
    k = p.group(1.5, 1, 1, 1, into=g, flipx=fx, flipy=fy, angle=0.3)
    t = p.box(0.5, 0.5, 0.6, 0.4, "", into=k, names=names)
    m = drawn(read.read(d.save(tmp_path / "g.vsdx")).pages[0]).shapes[t].m
    q = (m[2] * 0.2 + m[4], m[3] * 0.2 + m[5])                                    # its left point (0, 0.2) on the page
    cp = "west" if names else 1
    p.line((2, 2), q, "x", begin=(a, "pin"), end=(t, cp))
    p.line((2.3, 2.5), (q[0] + 0.015, q[1]), "x", begin=(a, "pin"), end=(t, cp))
    p.line((2.5, 1), (q[0] + 0.5, q[1]), "", begin=(a, "pin"), end=(t, "pin"))    # glued to the whole shape: walks round it
    n = p.line((2.5, 0.5), (q[0], q[1] - 0.03), "", begin=(a, "pin"), end=(t, cp))
    assert [f for f in found(d, tmp_path) if f[0] == "C010"] == [("C010", "error", t, n)]


def test_c010_says_where_both_stand(tmp_path):
    d, p, a, b = pair()
    n = p.line((2.5, 5), (5.4, 5.2), "data", begin=(a, 2), end=(b, 1))
    (v,) = [v for v in rep_of(d, tmp_path).violations if v.rule == "C010"]
    assert v.shape_ids == [n, b]
    for w in ("'Overview'", "'data'", "(5.40, 5.20)", "'check_unit'", "(5.50, 5.00)", "0.22 in"):
        assert w in v.message


# ---------------------------------------------------------------- C011 (A4)
def test_c011_lines_side_by_side(tmp_path):
    d, p, a, b = pair()

    def two(y, dy, **kw):
        return [p.line((2.5, v), (5.5, v), begin=(a, "pin"), end=(b, "pin")) for v in (y, y + dy)]
    n, m = two(1, 0.15)
    two(2, 0.25)
    v1, v2 = (p.line((x, 6), (x, 8), begin=(a, "pin"), end=(b, "pin")) for x in (8, 8.1))
    assert found(d, tmp_path) == [("C011", "warn", n, m), ("C011", "warn", v1, v2)]


def test_c011_a_trunk_is_one_line_on_purpose(tmp_path):
    """Two lines on each other: a trunk when they share a shape, a defect when they do not."""
    d, p, a, b = pair()
    c = p.box(6, 2, 1, 0.8, "xfer_a")
    e = p.box(2, 2, 1, 0.8, "xfer_b")
    p.line((2.5, 5), (5.5, 5), begin=(a, 2), end=(b, 1))
    p.line((2.5, 5), (5.5, 2), begin=(a, 2), end=(c, 1), via=((4, 5), (4, 2)))
    assert found(d, tmp_path) == []
    n = p.line((2.5, 2), (5.5, 2), begin=(e, 2), end=(b, "pin"))
    assert found(d, tmp_path) == [("C011", "warn", 6, n)]


# ---------------------------------------------------------------- C012, C013 (A6, A7)
def test_c012_a_stray_line_is_one_finding(tmp_path):
    d, p, a, b = pair()
    n = p.line((3, 2), (5, 3))
    p.arrow((3, 1), (5, 1))
    p.line((7, 1), (9, 1), geo=[(0.02 * i, 0.05 * (i % 2)) for i in range(12)], master=None)
    r = rep_of(d, tmp_path)
    assert [(v.rule, v.severity, v.shape_ids) for v in r.violations] == [("C012", "warn", [n])]
    assert "(3.00, 2.00)" in r.violations[0].message and "(5.00, 3.00)" in r.violations[0].message


def test_c013_a_line_drawn_off_the_page(tmp_path):
    d, p, a, b = pair()
    n = p.line((2, 5.4), (6, 5.4), begin=(a, 3), end=(b, 3), via=((2, 8.7), (6, 8.7)))
    p.line((2.2, 8.3), (6.2, 8.3), begin=(a, "pin"), end=(b, "pin"), via=((2.2, 8.54), (6.2, 8.54)))                 # 0.04 in: within the tolerance
    r = rep_of(d, tmp_path)
    assert [(v.rule, v.severity, v.shape_ids) for v in r.violations if v.rule == "C013"] == [("C013", "warn", [n])]


# ---------------------------------------------------------------- everything at once
def everything(faults: bool):
    """(doc, expected findings). The clean twin holds the same shapes, each fault put right."""
    f = 1 if faults else 0
    d = HandDoc()
    p = d.page("Overview", 20, 12)
    want = []

    def expect(rule, sev, *ids):
        want.append((rule, sev, *sorted(ids)))
    frame = p.box(10, 6.5, 19, 10, "chip_top", valign=0)
    p.box(4, 9, 6, 3, "", line=0)
    a, b = p.box(2, 9, 1, 0.8, "pipe_core"), p.box(6, 9, 1, 0.8, "check_unit")
    g = p.group(12, 9, 3, 2, angle=math.pi / 2)
    c = p.box(1.5, 1, 1, 0.8, "alarm_hub", into=g, flipx=1)
    p.line((2.5, 9), (5.5, 9), "12.3456MHz", begin=(a, 2), end=(b, 1), font=TNR, size=11, txtw=1.5, txt=(4, 9.2))
    # C001 / C012 / C013: ends and lines
    x = p.line((6.5, 9), (8, 9), "", begin=(b, 2), end=None if f else (g, "pin"))
    expect("C001", "warn", x)
    x = p.line((14, 11), (15, 11), "", **({} if f else dict(begin=(a, "pin"), end=(b, "pin"))))
    expect("C012", "warn", x)
    x = p.line((19, 9), (19, 7), "", begin=(a, "pin"), end=(b, "pin"), via=((20.3 if f else 19.8, 9), (20.3 if f else 19.8, 7)))
    expect("C013", "warn", x)
    p.arrow((15, 9), (17, 9), "bus")
    # C004 / C005: boxes
    u, v = p.box(3, 6, 1, 0.6, "pulse_a"), p.box(3.7 if f else 4.5, 6.3, 1, 0.6, "pulse_b", halign=2)
    expect("C004", "warn", u, v)
    x = p.box(19.8 if f else 19.75, 0.5, 0.45, 0.3, "s0")
    expect("C005", "error", x)
    # C008: a line's text on a box, a line's text on a line's text
    q = p.box(8, 6, 1, 0.6, "xfer_a")
    x = p.line((6.6, 4.8), (9.4, 4.8), "second_a / start_b", begin=(a, "pin"), end=(b, "pin"), font=TNR, size=12, txtw=1.0 if f else 1.5, txt=(8, 5.56))
    expect("C008", "error", q, x)
    x = p.line((11, 5), (13, 5), "req", begin=(a, "pin"), end=(b, "pin"), txt=(12, 5.2))
    y = p.line((11, 5.6), (13, 5.6), "ack", begin=(a, "pin"), end=(b, "pin"), txt=(12.05, 5.22 if f else 5.8))
    expect("C008", "error", x, y)
    # C009, C010, C011
    x = p.line((11, 3), (13, 4), "", begin=(a, "pin"), end=(b, "pin"), loc=0.25, shift=(0.1 * f, 0))
    expect("C009", "error", x)
    x = p.line((12, 10.8), (12, 9.5 + 0.05 * f), "", begin=(b, "pin"), end=(c, 1))
    expect("C010", "error", c, x)
    x = p.line((15, 3), (17, 3), "", begin=(a, "pin"), end=(b, "pin"))
    y = p.line((15, 3.1 if f else 3.3), (17, 3.1 if f else 3.3), "", begin=(a, "pin"), end=(b, "pin"))
    expect("C011", "warn", x, y)
    # D004: texts of boxes
    x, y = p.note(3, 3, 1.5, 0.3, "one remark"), p.note(3.1, 3.05 if f else 3.5, 1.5, 0.3, "two remarks")
    expect("D004", "error", x, y)
    assert frame == 1
    return d, sorted(want) if f else []


@pytest.mark.parametrize("faults", [True, False])
def test_every_fault_at_once_and_its_clean_twin(tmp_path, faults):
    d, want = everything(faults)
    assert found(d, tmp_path) == want
    assert len({w[0] for w in want}) == (10 if faults else 0)


# ---------------------------------------------------------------- random pages (hand_random.py runs any number of them)
@pytest.mark.parametrize("seed", range(40))
def test_a_random_clean_page_has_no_finding(seed):
    assert hand_random.judge(seed) == []


@pytest.mark.parametrize("fault", hand_random.FAULTS)
def test_a_planted_fault_is_found_and_nothing_else(fault):
    for seed in range(4):
        assert hand_random.judge(1000 + seed, fault) == []
