import pathlib

import pytest

from visiowork import __main__ as cli
from visiowork import audit as audit_mod
from visiowork import com
from visiowork.block import build as B
from visiowork.block import edit as E
from visiowork.block import spec as S
from visiowork.block.layout import BLOCK_H, BLOCK_W, GAP
from visiowork.lint import runner
from visiowork.model import Shape
from visiowork.sim import FakeVisio

EX = pathlib.Path(__file__).resolve().parents[2] / "skills" / "drawing-block-diagram"
DOC = r"C:\x\fig.vsdx"


def built(name="small", scope=""):
    v = FakeVisio()
    v.apply(B.block_ops(S.load(EX / f"example-{name}.yaml"), scope=scope, link_pages=set()), 1)
    return v


def edit(v, **kw):
    return E.Edit(v.doc.pages[0], **kw)


def run(v, ops):
    v.apply(ops, 1)
    return v.doc.pages[0]


def errors(v):
    rep = runner.run(v.doc, audit_mod.default_rules("block"), runner.LintCtx(kind="block", page_names={p.name for p in v.doc.pages}))
    return [(x.rule, x.message) for x in rep.violations if x.severity == "error"]


def by_id(pg, bid):
    return next(s for s in pg.shapes.values() if not s.one_d and s.data.get("BkId") == bid)


def edges(pg):
    return [s for s in pg.shapes.values() if s.one_d]


def legend_keys(pg):
    return {s.data["BkId"] for s in pg.shapes.values() if s.data.get("BkKind") == "legend"}


def test_baseline_clean():
    assert errors(built()) == []


def test_add_block_looks_like_a_built_one_and_audits_clean():
    v = built()
    pg = run(v, edit(v).add("crc_chk", "CRC checker", "check only", "control", cell=(2, 2)))
    s = by_id(pg, "crc_chk")
    ref = by_id(pg, "ctrl_fsm")
    assert s.data["BkKind"] == "block" and s.data["BkRole"] == "control" and s.size == ref.size == (BLOCK_W, BLOCK_H)
    assert s.style["FillForegnd"] == ref.style["FillForegnd"] and s.text == "crc_chk\nCRC checker\ncheck only"
    assert errors(v) == []
    # cell (2, 2) sits on the frame's own grid: same column x as fill_unit, one pitch under the main row
    pad = by_id(pg, "fill_unit")
    assert s.pin[0] == pytest.approx(pad.pin[0]) and s.pin[1] == pytest.approx(pad.pin[1] - (BLOCK_H + GAP))


def test_add_refuses_taken_cell_duplicate_id_and_long_label():
    v = built()
    with pytest.raises(S.SpecError, match="taken"):
        edit(v).add("x1", "X", cell=(1, 1))
    with pytest.raises(S.SpecError, match="already exists"):
        edit(v).add("check_unit", "X", cell=(2, 2))
    with pytest.raises(S.SpecError, match="note longer"):
        edit(v).add("x1", "X", "n" * 25, cell=(2, 2))
    with pytest.raises(S.SpecError, match="say where"):
        edit(v).add("x1", "X")


def test_add_grows_frame_for_a_new_row():
    v = built()
    pg = v.doc.pages[0]
    bottom0 = by_id(pg, "pipe_core").bbox()[1]
    pg = run(v, edit(v).add("tail", "Tail", cell=(3, 1)))
    fr = by_id(pg, "pipe_core")
    assert fr.bbox()[1] < bottom0 and by_id(pg, "tail").bbox()[1] >= fr.bbox()[1]
    assert errors(v) == []


def test_add_into_an_outside_column_is_refused():
    v = built()
    with pytest.raises(S.SpecError, match="taken by 'dn_sink'"):
        edit(v).add("tail", "Tail", cell=(1, 3))


def test_add_gated_shared_updates_legend():
    v = built()
    pg = run(v, edit(v).add("sh", "Shared slice", cell=(0, 2), shared=True, gated="X_EN=1"))
    assert by_id(pg, "sh.gate").text == "[X_EN=1]" and by_id(pg, "sh").data["BkShared"] == "1"
    assert errors(v) == []


def test_add_outside_box_by_side():
    v = built()
    with pytest.raises(S.SpecError, match="taken by 'legend'"):
        edit(v).add("dbg", "Debug", role="service", side="service")          # the right column already runs into the legend
    pg = run(v, edit(v).add("dbg", "Debug", role="service", side="upstream"))
    o = by_id(pg, "dbg")
    assert o.data["BkKind"] == "outside" and o.size == (2.2, 0.7)
    assert errors(v) == []


def test_rm_block_removes_its_edges():
    v = built()
    n = len(edges(v.doc.pages[0]))
    pg = run(v, edit(v).rm("err_merge"))
    assert not [s for s in pg.shapes.values() if s.data.get("BkId") == "err_merge"]
    assert len(edges(pg)) == n - 1                                   # check_unit -> err_merge
    assert errors(v) == []


def test_rm_gated_block_removes_tag_and_legend_row():
    v = built()
    pg = run(v, edit(v).rm("fill_unit"))
    assert not [s for s in pg.shapes.values() if s.data.get("BkId", "").startswith("fill_unit")]
    assert "legend.gated" not in legend_keys(pg)
    assert errors(v) == []


def test_connect_data_and_control_edges_and_legend():
    v = built()
    pg = run(v, edit(v).add("chk", "Checker", cell=(2, 2)))
    pg = run(v, edit(v).connect("fill_unit", "chk", "pad_ok", flow="control"))
    pg = run(v, edit(v).connect("check_unit", "chk", "crc_word", bus=True))
    new = [s for s in edges(pg) if s.data["BkLabel"] in ("pad_ok", "crc_word")]
    assert {s.data["BkFlow"] for s in new} == {"control", "data"} and all(len(s.layers) == 1 for s in new)
    ctl = next(s for s in new if s.data["BkFlow"] == "control")
    assert ctl.line["pattern"] == 2 and ctl.line["color"] == "#7f7f7f" and ctl.layers == ["control"] and ctl.text == "pad_ok"
    assert errors(v) == []


def test_connect_to_frame_adds_outward_cp_by_region():
    v = built()
    run(v, edit(v).connect("pipe_core", "stat_regs", "irq_out", flow="control"))
    assert errors(v) == []
    fid = by_id(v.doc.pages[0], "pipe_core").id
    names = list(v.cps[fid])
    new = [n for n in names if n not in ("left_row_1",) and v.cps[fid][n][2:] == (1, 0)]       # a right-side point facing outward
    assert new


def test_connect_new_style_adds_legend_row_and_review_layer():
    v = built()
    pg = run(v, edit(v).connect("check_unit", "fill_unit", "dbg_sig", flow="control", bus=True, layer="review"))
    assert "legend.line.control.bus" in legend_keys(pg) and errors(v) == []


def test_connect_validations():
    v = built()
    with pytest.raises(S.SpecError, match="label longer"):
        edit(v).connect("check_unit", "fill_unit", "x" * 21)
    with pytest.raises(S.SpecError, match="no "):
        edit(v).connect("check_unit", "nope", "x")
    with pytest.raises(S.SpecError, match="already exists"):
        edit(v).connect("check_unit", "fill_unit", "chk_data")


def test_disconnect_and_ambiguity():
    v = built()
    pg = run(v, edit(v).disconnect("ctrl_fsm", "check_unit"))
    assert "chk_start" not in [s.data["BkLabel"] for s in edges(pg)]
    assert "legend.line.control" in legend_keys(pg)            # other control edges remain
    run(v, edit(v).connect("check_unit", "fill_unit", "second"))
    with pytest.raises(S.SpecError, match="say which"):
        edit(v).disconnect("check_unit", "fill_unit")
    run(v, edit(v).disconnect("check_unit", "fill_unit", "second"))
    assert errors(v) == []


def test_disconnect_last_control_edges_drops_legend_row():
    v = built()
    for a, b, l in (("ctrl_fsm", "check_unit", "chk_start"), ("check_unit", "err_merge", "chk_err"),
                    ("clk_rst", "pipe_core", "clk_rst"), ("pipe_core", "alarm_hub", "alarm_req")):
        run(v, edit(v).disconnect(a, b, l))
    assert "legend.line.control" not in legend_keys(v.doc.pages[0]) and errors(v) == []


def test_label_block_and_edge():
    v = built()
    pg = run(v, edit(v).label("check_unit", name="CRC-32 engine", note="IEEE poly"))
    assert by_id(pg, "check_unit").text == "check_unit\nCRC-32 engine\nIEEE poly"
    pg = run(v, edit(v).label("check_unit", note=""))
    assert by_id(pg, "check_unit").text == "check_unit\nCRC-32 engine"
    pg = run(v, edit(v).label(edge=("check_unit", "fill_unit"), text="crc_word"))
    e = next(s for s in edges(pg) if s.data["BkLabel"] == "crc_word")
    assert e.text == "crc_word"
    with pytest.raises(S.SpecError, match="label longer"):
        edit(v).label(edge=("check_unit", "fill_unit"), text="y" * 21)
    with pytest.raises(S.SpecError, match="lines"):
        edit(v).label("fill_unit", name="a\nb")
    assert errors(v) == []


def test_set_role_recolours_and_keeps_legend_consistent():
    v = built()
    pg = run(v, edit(v).set("ctrl_fsm", role="safety"))
    s, ref = by_id(pg, "ctrl_fsm"), by_id(pg, "err_merge")
    assert s.data["BkRole"] == "safety" and s.style["FillForegnd"] == ref.style["FillForegnd"]
    assert "legend.control" not in legend_keys(pg)               # no control block is left
    assert errors(v) == []


def test_set_gated_shared_link():
    v = built()
    pg = run(v, edit(v).set("check_unit", gated="CRC_EN=1", shared=True))
    assert by_id(pg, "check_unit.gate").text == "[CRC_EN=1]" and by_id(pg, "check_unit").data["BkShared"] == "1"
    pg = run(v, edit(v).set("fill_unit", gated=""))
    assert not [s for s in pg.shapes.values() if s.data.get("BkId") == "fill_unit.gate"]
    assert by_id(pg, "fill_unit").data["BkGated"] == ""
    name = v.doc.pages[0].name
    pg = run(v, edit(v, link_pages={name}).set("check_unit", link=name, pages={name}))
    assert by_id(pg, "check_unit").link == pg.name
    pg = run(v, edit(v).set("check_unit", link=""))
    assert by_id(pg, "check_unit").link is None and by_id(pg, "check_unit").data["BkLink"] == ""
    with pytest.raises(S.SpecError, match="role must be"):
        edit(v).set("check_unit", role="neighbour")
    with pytest.raises(S.SpecError, match="nothing"):
        edit(v).set("check_unit")
    assert errors(v) == []


def test_move_to_cell_and_at():
    v = built()
    pg = run(v, edit(v).move("err_merge", cell=(2, 2)))
    assert by_id(pg, "err_merge").pin[0] == pytest.approx(by_id(pg, "fill_unit").pin[0])
    px, py = by_id(pg, "fill_unit").pin
    pg = run(v, edit(v).move("err_merge", at=(px + 0.25, py - BLOCK_H - GAP - 0.1)))
    assert by_id(pg, "err_merge").pin == (px + 0.25, py - BLOCK_H - GAP - 0.1)
    assert by_id(pg, "err_merge").data["BkCell"] == "2,2"
    with pytest.raises(S.SpecError, match="taken"):
        edit(v).move("err_merge", cell=(1, 1))
    assert errors(v) == []


def test_move_gated_block_takes_its_tag_along():
    v = built()
    pg = v.doc.pages[0]
    p0, g0 = by_id(pg, "fill_unit").pin, by_id(pg, "fill_unit.gate").pin
    pg = run(v, edit(v).move("fill_unit", cell=(2, 2)))
    p1, g1 = by_id(pg, "fill_unit").pin, by_id(pg, "fill_unit.gate").pin
    assert (g1[0] - p1[0], g1[1] - p1[1]) == pytest.approx((g0[0] - p0[0], g0[1] - p0[1]))


def _hand_move(v, bid, dx, dy):
    s = by_id(v.doc.pages[0], bid)
    s.pin = (s.pin[0] + dx, s.pin[1] + dy)


def test_edit_keeps_hand_positions():
    v = built()
    _hand_move(v, "check_unit", 0.33, -0.41)
    _hand_move(v, "up_src", -0.2, 0.17)
    before = {s.id: (s.pin, s.size) for s in v.doc.pages[0].shapes.values() if not s.one_d}
    run(v, edit(v).add("chk", "Checker", cell=(2, 2)))
    run(v, edit(v).connect("check_unit", "fill_unit", "extra"))
    run(v, edit(v).label("fill_unit", note="n"))
    run(v, edit(v).set("ctrl_fsm", role="safety"))
    after = {s.id: (s.pin, s.size) for s in v.doc.pages[0].shapes.values() if not s.one_d}
    assert all(after[k] == before[k] for k in before if k in after)           # nothing that was there moved or resized
    # the grid origin is persisted on the frame (BkGrid): a hand-moved block does not change what a cell means
    pg = run(v, edit(v).add("late", "Late", cell=(0, 2)))
    ref = by_id(pg, "ctrl_fsm")
    assert by_id(pg, "late").pin[1] == pytest.approx(ref.pin[1]) and by_id(pg, "late").data["BkCell"] == "0,2"
    assert errors(v) == []


def test_align_row_and_col():
    v = built()
    _hand_move(v, "check_unit", 0.0, -0.3)
    _hand_move(v, "fill_unit", 0.0, 0.2)
    ys0 = by_id(v.doc.pages[0], "stage_in").pin[1]
    pg = run(v, edit(v).align(row=1))
    assert {round(by_id(pg, b).pin[1], 4) for b in ("stage_in", "check_unit", "fill_unit")} == {round(ys0, 4)}
    _hand_move(v, "err_merge", 0.25, 0.0)
    pg = run(v, edit(v).align(col=1))
    assert by_id(pg, "err_merge").pin[0] == pytest.approx(by_id(pg, "check_unit").pin[0])
    with pytest.raises(S.SpecError, match="no block"):
        edit(v).align(row=5)


def test_relayout_row_closes_gaps():
    v = built()
    run(v, edit(v).rm("check_unit"))
    pg = run(v, edit(v).relayout(1))
    xs = [by_id(pg, b).bbox()[0] for b in ("stage_in", "fill_unit")]
    assert xs[1] - xs[0] == pytest.approx(BLOCK_W + GAP)
    assert errors(v) == []


def _plain_rect(v, x, y, text="drawn"):
    pg = v.doc.pages[0]
    i = max(pg.shapes) + 1
    pg.shapes[i] = Shape(i, "Sheet.9", "Text", text, {}, {}, (x, y), (1.6, 0.8), False, 1, style={"FillForegnd": "RGB(255,255,255)", "LinePattern": "1"})
    return i


def test_adopt_then_audit_clean():
    v = built()
    up = by_id(v.doc.pages[0], "up_src")
    i = _plain_rect(v, up.pin[0], up.pin[1] - 1.7, "hand_blk")
    assert any(r == "B001" for r, _ in errors(v))
    pg = run(v, edit(v).adopt(i, "service", "hand_blk"))
    s = pg.shapes[i]
    assert s.data["BkKind"] == "outside" and s.data["BkRole"] == "service" and s.size == (1.6, 0.8)
    assert errors(v) == []
    ed = edit(v)
    r = ed.cell_rect(ed._grid(None), (2, 2))
    j = _plain_rect(v, r[0] + r[2] / 2, r[1] + r[3] / 2, "hand2")
    run(v, edit(v).adopt(j, "safety"))
    assert pg.shapes[j].data["BkCell"] == "2,2" and pg.shapes[j].data["BkName"] == ""
    assert pg.shapes[j].data["BkId"] == "hand2" and pg.shapes[j].data["BkKind"] == "block" and errors(v) == []
    with pytest.raises(S.SpecError, match="already has"):
        edit(v).adopt(j, "safety")


def test_adopt_connector_covers_b012():
    v = built()
    pg = v.doc.pages[0]
    a, b = by_id(pg, "check_unit"), by_id(pg, "fill_unit")
    i = max(pg.shapes) + 1
    pg.shapes[i] = Shape(i, "Dynamic connector", None, "", {}, {}, (0, 0), (1, 1), True, 1, layers=["Connector"], dynamic=True)
    from visiowork.model import Connect
    pg.connects += [Connect(i, "begin", a.id, None), Connect(i, "end", b.id, None)]
    pg.layers["Connector"] = {"visible": True, "printable": True}
    assert any(r in ("B012", "B003") for r, _ in errors(v))
    with pytest.raises(S.SpecError, match="missing label"):
        edit(v).adopt(i, flow="control")
    pg = run(v, edit(v).adopt(i, flow="control", label="hand_sig"))
    s = pg.shapes[i]
    assert s.layers == ["control"] and s.data["BkFlow"] == "control" and s.line["pattern"] == 2 and s.text == "hand_sig"
    assert [e for e in errors(v) if e[0] in ("B003", "B012", "B006")] == []


def test_large_add_uses_container_grid_and_grows():
    v = built("large")
    pg = v.doc.pages[0]
    with pytest.raises(S.SpecError, match="--parent"):
        edit(v).add("lg", "Large", cell=(0, 5))
    cid = "alarm_grp"
    c0 = by_id(pg, cid).bbox()
    ref = by_id(pg, "ctrl_fsm")
    pg = run(v, edit(v).add("newblk", "New block", cell=(0, 2), parent=cid))
    n = by_id(pg, "newblk")
    assert n.pin[1] == pytest.approx(ref.pin[1]) and n.pin[0] == pytest.approx(ref.pin[0] + ref.size[0] + GAP)
    c = by_id(pg, cid)
    assert c.bbox()[2] > c0[2]
    with pytest.raises(S.SpecError, match="would grow into"):
        edit(v).add("deep", "Deep", cell=(2, 0), parent="pipe_core")
    cx0, cy0, cx1, cy1 = c.bbox()
    x0, y0, x1, y1 = n.bbox()
    assert cx0 <= x0 and x1 <= cx1 and cy0 <= y0 and y1 <= cy1
    assert errors(v) == []


def test_edit_respects_scope():
    v = FakeVisio()
    v.apply(B.block_ops(S.load(EX / "example-small.yaml"), scope="a", link_pages=set()), 1)
    v.apply(B.block_ops(S.load(EX / "example-small.yaml"), scope="b", offset=(0, 12), link_pages=set(), layers=("data", "control", "review")), 1)
    pg = v.doc.pages[0]
    ed = E.Edit(pg, scope="b")
    ops = ed.add("zz", "Z", cell=(2, 2))
    v.apply(ops, 1)
    zz = [s for s in pg.shapes.values() if s.data.get("BkId") == "zz"]
    assert len(zz) == 1 and zz[0].data["Scope"] == "b" and zz[0].pin[1] > 10


# ---- CLI (fake COM)
@pytest.fixture
def fake(monkeypatch, tmp_path):
    f = built()
    log = {"apply": []}
    monkeypatch.setattr(com, "apply", lambda path, ops, page=1: (log["apply"].append(ops), f.apply(ops, page))[1])
    monkeypatch.setattr(com, "read", lambda path, page=None: f.doc)
    monkeypatch.setattr(com, "export_png", lambda path, page, out: out)
    monkeypatch.setattr(com, "page_names", lambda path: [p.name for p in f.doc.pages])
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path))
    f.log = log
    return f


def test_cli_edit_commands(fake, capsys):
    base = ["block"]
    for argv in (
        ["add", "--id", "chk", "--name", "Checker", "--cell", "2,2", "--role", "control"],
        ["connect", "--from", "check_unit", "--to", "chk", "--label", "crc_word", "--bus"],
        ["label", "--id", "chk", "--note", "post check"],
        ["label", "--edge", "check_unit,chk", "--text", "crc_w"],
        ["set", "--id", "chk", "--gated", "CHK_EN=1", "--shared"],
        ["move", "--id", "chk", "--cell", "0,2"],
        ["align", "--row", "1"],
        ["relayout", "--row", "1"],
        ["disconnect", "--from", "check_unit", "--to", "chk"],
        ["rm", "--id", "chk"],
    ):
        assert cli.main(base + argv + ["--doc", DOC]) == 0, argv
    assert "PASS" in capsys.readouterr().out


def test_cli_rejects_bad_input(fake, capsys):
    assert cli.main(["block", "add", "--doc", DOC, "--id", "x", "--name", "X", "--cell", "1,1"]) == 2
    assert "taken" in capsys.readouterr().err
    assert cli.main(["block", "rm", "--doc", DOC, "--id", "nope"]) == 2
    with pytest.raises(SystemExit):
        cli.main(["block", "add", "--doc", DOC, "--id", "x", "--name", "X", "--cell", "a,b"])
    assert cli.main(["block", "adopt", "--doc", DOC, "--shape", "9999", "--role", "datapath"]) == 2


def test_new_ops_validate():
    from visiowork.ops import Ops
    o = Ops()
    o.add("move", shape=3, x=1.0, y=2.0, w=2.0, h=1.0)
    o.add("set_cells", shape=3, cells={"FillForegnd": "RGB(1,2,3)"})
    o.add("set_line", shape=3, line_weight_pt=1.5, line_pattern=2, line_color="#000000", end_arrow=13)
    o.add("unlink", shape=3)
    o.add("layer_set", shape=3, layer="data")
    with pytest.raises(ValueError):
        o.add("set_line", shape=3, line_pattern=7)
    with pytest.raises(ValueError):
        o.add("move", shape=3, x=1.0)


# ---- fix round 1
from visiowork.model import Connect  # noqa: E402


def _small_no_outside(offset=(0.0, 0.0)):
    sp = S.from_dict({"kind": "small", "title": "t", "blocks": [
        {"id": "a", "name": "A", "role": "datapath", "cell": [1, 0]}, {"id": "b", "name": "B", "role": "control", "cell": [1, 1]}]})
    S.validate(sp)
    v = FakeVisio()
    v.apply(B.block_ops(sp, offset=offset, link_pages=set()), 1)
    return v


def test_label_two_line_name_without_note_and_empty_note_keeps_name():
    v = built()
    pg = run(v, edit(v).add("two", "Line one\nLine two", cell=(2, 2)))
    assert by_id(pg, "two").text == "two\nLine one\nLine two"
    assert (by_id(pg, "two").data["BkName"], by_id(pg, "two").data["BkNote"]) == ("Line one\\nLine two", "")
    pg = run(v, edit(v).label("two", note=""))                    # the two-line name is NOT mistaken for name + note
    assert by_id(pg, "two").text == "two\nLine one\nLine two"
    pg = run(v, edit(v).label("two", name="X\nY"))
    assert by_id(pg, "two").text == "two\nX\nY" and by_id(pg, "two").data["BkNote"] == ""
    pg = run(v, edit(v).label("two", name="Z", note="n"))
    assert by_id(pg, "two").text == "two\nZ\nn" and by_id(pg, "two").data["BkNote"] == "n"
    assert errors(v) == []


def test_label_refuses_an_ambiguous_user_edited_label():
    v = built()
    s = by_id(v.doc.pages[0], "check_unit")
    for k in ("BkName", "BkNote"):
        del s.data[k]
    s.text = "check_unit\nfirst\nsecond"
    with pytest.raises(S.SpecError, match="ambiguous"):
        edit(v).label("check_unit", note="n")
    pg = run(v, edit(v).label("check_unit", name="N", note="n"))        # both given: nothing to guess
    assert by_id(pg, "check_unit").text == "check_unit\nN\nn"
    s = by_id(v.doc.pages[0], "ctrl_fsm")
    del s.data["BkName"]
    s.text = "ctrl_fsm\none line"
    run(v, edit(v).label("ctrl_fsm", note="n"))                         # one line after the id is unambiguous: the name


def test_build_and_add_and_adopt_store_name_note_cell_and_grid():
    v = built()
    pg = v.doc.pages[0]
    assert by_id(pg, "fill_unit").data["BkNote"] == "min block length" and by_id(pg, "fill_unit").data["BkCell"] == "1,2"
    assert by_id(pg, "up_src").data["BkName"] == "Upstream source"
    x0, ym, px, py = (float(t) for t in by_id(pg, "pipe_core").data["BkGrid"].split(","))
    assert px == pytest.approx(BLOCK_W + GAP) and py == pytest.approx(BLOCK_H + GAP)
    fl = by_id(pg, "pipe_core").bbox()                              # BkGrid is relative to the frame's lower-left corner
    assert by_id(pg, "check_unit").pin[1] == pytest.approx(fl[1] + ym) and by_id(pg, "check_unit").pin[0] == pytest.approx(fl[0] + x0 + px + BLOCK_W / 2)
    lg = B.block_ops(S.load(EX / "example-large.yaml"), link_pages=set())
    w = FakeVisio()
    w.apply(lg, 1)
    assert all("BkGrid" in by_id(w.doc.pages[0], c).data for c in ("pipe_core", "check_grp", "alarm_grp"))


def test_cell_meaning_does_not_depend_on_which_rows_are_populated():
    v = built()
    y1 = by_id(v.doc.pages[0], "check_unit").pin[1]
    for b in ("stage_in", "check_unit", "fill_unit"):          # the whole main row goes away ...
        run(v, edit(v).rm(b))
    pg = run(v, edit(v).add("again", "Again", cell=(1, 1)))        # ... row 1 is still where it was
    assert by_id(pg, "again").pin[1] == pytest.approx(y1)
    pg = run(v, edit(v).add("below", "Below", cell=(2, 0)))
    assert by_id(pg, "below").pin[1] == pytest.approx(y1 - BLOCK_H - GAP)


def test_frame_growth_leftwards_does_not_shift_columns():
    v = _small_no_outside(offset=(3.0, 0.0))
    ed = edit(v)
    before = ed.cell_rect(ed._grid(None), (1, 1))
    fr = by_id(v.doc.pages[0], "frame")
    pg = run(v, edit(v).add("left", "Left", at=(fr.bbox()[0] - 1.2, by_id(v.doc.pages[0], "a").pin[1])))
    assert by_id(pg, "frame").bbox()[0] < fr.bbox()[0] or by_id(pg, "frame").bbox()[0] < 3.5
    ed = edit(v)
    assert ed.cell_rect(ed._grid(None), (1, 1)) == pytest.approx(before)
    assert by_id(pg, "left").data["BkCell"] == "1,0" or by_id(pg, "left").data["BkCell"] == "1,0"
    assert errors(v) == []


def test_older_document_without_bkgrid_falls_back_and_says_so():
    v = built()
    del by_id(v.doc.pages[0], "pipe_core").data["BkGrid"]
    ed = edit(v)
    y = by_id(v.doc.pages[0], "check_unit").pin[1]
    pg = run(v, ed.add("late", "Late", cell=(1, 3)) if False else ed.add("late", "Late", cell=(2, 2)))
    assert ed.notes and "no BkGrid" in ed.notes[0] and "row 1" in ed.notes[0]
    assert by_id(pg, "late").pin[1] == pytest.approx(y - BLOCK_H - GAP)


def test_at_runs_the_same_free_space_check():
    v = built()
    pg = v.doc.pages[0]
    for what in ("legend", "title", "check_unit"):
        c = by_id(pg, what).pin
        with pytest.raises(S.SpecError, match=f"taken by '{what}'"):
            edit(v).add("zz", "Z", at=c)
    with pytest.raises(S.SpecError, match="taken by"):
        edit(v).move("err_merge", at=by_id(pg, "legend").pin)
    with pytest.raises(S.SpecError, match="taken by"):
        edit(v).move("up_src", at=by_id(pg, "clk_rst").pin)
    i = max(pg.shapes) + 1                                           # a user's own note text
    pg.shapes[i] = Shape(i, "Note", "Text", "remember", {"BkKind": "note", "BkId": "note1"}, {}, (9.0, 0.9), (1.0, 0.3), False, 1)
    with pytest.raises(S.SpecError, match="taken by 'note1'"):
        edit(v).add("zz", "Z", at=(9.0, 0.9))


def test_grow_up_moves_the_title_and_page_top():
    v = built()
    pg = v.doc.pages[0]
    fr, title, ctl = by_id(pg, "pipe_core"), by_id(pg, "title"), by_id(pg, "fill_unit")
    top0, h0, t0 = fr.bbox()[3], pg.height, title.pin[1]
    ft = fr.bbox()[3]
    pg = run(v, edit(v).add("high", "High", at=(ctl.pin[0], ft - 1.0)))
    fr, title = by_id(pg, "pipe_core"), by_id(pg, "title")
    assert fr.bbox()[3] > top0 and title.pin[1] > t0 and title.bbox()[1] >= fr.bbox()[3] and pg.height > h0
    assert errors(v) == []


def test_grow_into_a_neighbour_is_refused():
    v = built("large")
    with pytest.raises(S.SpecError, match="would grow into"):
        edit(v).add("deep", "Deep", cell=(2, 0), parent="pipe_core")


def _b016(v):
    return [m for r, m in errors(v) if r == "B016"]


def test_b016_overlaps_and_containment():
    v = built()
    assert _b016(v) == []
    pg = v.doc.pages[0]
    a, b = by_id(pg, "check_unit"), by_id(pg, "fill_unit")
    b.pin = (a.pin[0] + 0.5, a.pin[1])
    assert any("check_unit" in m and "fill_unit" in m for m in _b016(v))
    b.pin = (a.pin[0] + BLOCK_W + GAP, a.pin[1])
    assert _b016(v) == []
    leg = by_id(pg, "legend")
    by_id(pg, "err_merge").pin = leg.pin
    assert any("legend" in m for m in _b016(v))
    by_id(pg, "err_merge").pin = by_id(pg, "title").pin
    assert any("title" in m for m in _b016(v))
    by_id(pg, "err_merge").pin = (-1.0, 1.0)
    assert any("not inside any frame" in m for m in _b016(v))
    fr = by_id(pg, "pipe_core")
    by_id(pg, "err_merge").pin = (fr.bbox()[2] - 0.5, fr.pin[1])
    assert any("sticks out" in m for m in _b016(v))
    by_id(pg, "err_merge").pin = (fr.bbox()[2] - 0.5, fr.pin[1] - 3.0)
    by_id(pg, "up_src").pin = (fr.pin[0], fr.bbox()[3] - 0.2)
    assert any("up_src" in m and "frame" in m for m in _b016(v))


def test_b016_container_siblings_overlap_but_nesting_is_fine():
    v = built("large")
    assert _b016(v) == []
    pg = v.doc.pages[0]
    a, b = by_id(pg, "pipe_core"), by_id(pg, "alarm_grp")
    b.pin = (a.bbox()[2], a.pin[1])
    assert any("pipe_core" in m and "alarm_grp" in m for m in _b016(v))


def test_rm_refuses_a_user_connector_glued_to_the_block():
    v = built()
    pg = v.doc.pages[0]
    a, b = by_id(pg, "check_unit"), by_id(pg, "err_merge")
    i = max(pg.shapes) + 1
    pg.shapes[i] = Shape(i, "Dynamic connector", None, "", {}, {}, (0, 0), (1, 1), True, 1, layers=["Connector"], dynamic=True)
    pg.connects += [Connect(i, "begin", a.id, None), Connect(i, "end", b.id, None)]
    n = len(pg.shapes)
    with pytest.raises(S.SpecError, match=rf"connector {i} is glued to err_merge: adopt it \(`block adopt --shape {i} \.\.\.`\) or delete it first"):
        edit(v).rm("err_merge")
    assert len(v.doc.pages[0].shapes) == n
    run(v, edit(v).adopt(i, flow="control", label="mine"))
    run(v, edit(v).rm("err_merge"))
    assert not [x for x in v.doc.pages[0].shapes.values() if x.data.get("BkLabel") == "mine"]      # (the simulator reuses ids)


def test_layer_set_keeps_the_users_own_layers():
    v = built()
    pg = v.doc.pages[0]
    a, b = by_id(pg, "check_unit"), by_id(pg, "err_merge")
    i = max(pg.shapes) + 1
    pg.shapes[i] = Shape(i, "Dynamic connector", None, "", {}, {}, (0, 0), (1, 1), True, 1, layers=["Connector", "mine", "data"], dynamic=True)
    pg.layers["mine"] = {"visible": True, "printable": True}
    pg.connects += [Connect(i, "begin", a.id, None), Connect(i, "end", b.id, None)]
    run(v, edit(v).adopt(i, flow="control", label="mine_sig"))
    assert sorted(pg.shapes[i].layers) == ["control", "mine"]


# ---- fix round 2
def _drag_frame(v, ids, dx, dy):
    for bid in ids:
        _hand_move(v, bid, dx, dy)


def test_dragged_frame_carries_its_grid():
    v = built()
    pg = v.doc.pages[0]
    ids = ["pipe_core", "stage_in", "check_unit", "fill_unit", "fill_unit.gate", "ctrl_fsm", "err_merge"]
    fl0 = by_id(pg, "pipe_core").bbox()
    _drag_frame(v, ids, 0.0, 0.0)
    for bid in ids:
        _hand_move(v, bid, 0.0, -0.0)
    d = (0.35, 0.2)
    _drag_frame(v, ids, *d)
    ctl, pad, fr = by_id(pg, "ctrl_fsm"), by_id(pg, "fill_unit"), by_id(pg, "pipe_core")
    pg2 = run(v, edit(v).add("late", "Late", cell=(0, 2)))
    late = by_id(pg2, "late")
    assert late.pin[1] == pytest.approx(ctl.pin[1]) and late.pin[0] == pytest.approx(pad.pin[0])
    assert late.bbox()[0] >= fr.bbox()[0] and late.bbox()[2] <= fr.bbox()[2] and fr.bbox()[:2] == pytest.approx((fl0[0] + d[0], fl0[1] + d[1]))
    assert by_id(pg2, "pipe_core").bbox() == pytest.approx(fr.bbox())          # nothing ballooned back to the old origin


def test_grow_left_and_down_rewrites_bkgrid_and_keeps_cells():
    v = _small_no_outside(offset=(3.0, 3.0))
    ed = edit(v)
    before = ed.cell_rect(ed._grid(None), (1, 1))
    a = by_id(v.doc.pages[0], "a")
    fr0 = by_id(v.doc.pages[0], "frame").bbox()
    fr = by_id(v.doc.pages[0], "frame")
    _hand_move(v, "legend", 20.0, 0.0)                                                    # (the legend would block growing down)
    run(v, edit(v).add("left", "Left", at=(fr.bbox()[0] - 1.2, a.pin[1] - 2.0)))          # grows the frame left AND down
    f2 = by_id(v.doc.pages[0], "frame").bbox()
    assert f2[0] < fr0[0] and f2[1] < fr0[1]
    ed = edit(v)
    assert ed.cell_rect(ed._grid(None), (1, 1)) == pytest.approx(before)
    rx, ry, _, _ = (float(t) for t in by_id(v.doc.pages[0], "frame").data["BkGrid"].split(","))
    assert rx > 0.4 and ry > 0.0


def test_label_after_hand_retype_does_not_revert_the_text():
    v = built()
    s = by_id(v.doc.pages[0], "check_unit")
    s.text = "check_unit\nretyped name"                                  # BkName still says "Check unit"
    pg = run(v, edit(v).label("check_unit", note="n"))
    assert by_id(pg, "check_unit").text == "check_unit\nretyped name\nn" and by_id(pg, "check_unit").data["BkName"] == "retyped name"
    s = by_id(v.doc.pages[0], "ctrl_fsm")
    s.text = "ctrl_fsm\nmy first\nmy second"
    with pytest.raises(S.SpecError, match="edited by hand"):
        edit(v).label("ctrl_fsm", note="n")
    pg = run(v, edit(v).label("ctrl_fsm", name="a", note="b"))
    assert by_id(pg, "ctrl_fsm").text == "ctrl_fsm\na\nb"
    pg = run(v, edit(v).label("fill_unit", note="other"))                  # an untouched label still uses the stored split
    assert by_id(pg, "fill_unit").text == "fill_unit\nFill unit\nother"


def test_stale_bkcell_after_hand_move_does_not_snap_back():
    v = built()
    pg = v.doc.pages[0]
    ed = edit(v)
    g = ed._grid(None)
    crc = by_id(pg, "check_unit")
    y2 = g["cy"](2)
    crc.pin = (crc.pin[0] + 0.2, y2 + 0.1)                                   # the user dragged it to row 2; BkCell still says 1,1
    assert crc.data["BkCell"] == "1,1"
    pg = run(v, edit(v).align(row=2))
    c = by_id(pg, "check_unit")
    assert c.pin[1] == pytest.approx(y2) and c.pin[0] == pytest.approx(crc.pin[0]) and c.data["BkCell"] == "2,1"
    assert edit(v).cell_of(edit(v)._grid(None), c) == (2, 1)
    with pytest.raises(S.SpecError, match="no block in row 7"):
        edit(v).align(row=7)


def test_large_uniform_pitch_cells_match_and_relayout_is_noop():
    v = built("large")
    pg = v.doc.pages[0]
    e = edit(v)
    for cid in [s.data["BkId"] for s in pg.shapes.values() if s.data.get("BkKind") == "container"]:
        grid = e._grid(cid)
        for sid, s in e.members(grid):
            assert e.cell_of(grid, s) == tuple(int(x) for x in s.data["BkCell"].split(",")), (cid, s.data["BkId"])
    for cid in [s.data["BkId"] for s in pg.shapes.values() if s.data.get("BkKind") == "container"]:
        grid = e._grid(cid)
        rows = {e.cell_of(grid, s)[0] for _, s in e.members(grid)}
        for r in rows:
            ed = edit(v)
            ops = ed.relayout(r, parent=cid)
            assert [o for o in ops.ops if o["kind"] == "move"] == [], (cid, r)


def _in_band(pg, cid):
    c = by_id(pg, cid).bbox()
    bands = [s.bbox() for s in pg.shapes.values() if s.data.get("BkKind") == "band"]
    return any(b[0] <= c[0] + 0.02 and b[1] <= c[1] + 0.02 and c[2] <= b[2] + 0.02 and c[3] <= b[3] + 0.02 for b in bands)


@pytest.mark.parametrize("cell", [(0, 2), (1, 0)])
def test_growing_a_container_grows_its_band_and_label(cell):
    v = built("large")
    pg = run(v, edit(v).add("newblk", "New block", cell=cell, parent="alarm_grp"))
    assert _in_band(pg, "alarm_grp")
    band = by_id(pg, "PART_B").bbox()
    lab = by_id(pg, "PART_B.label").bbox()
    assert band[1] - 0.02 <= lab[1] and lab[3] <= band[3] + 0.02
    assert errors(v) == []


def test_b016_container_outside_every_band_is_reported():
    v = built("large")
    assert _b016(v) == []
    pg = v.doc.pages[0]
    c = by_id(pg, "alarm_grp")
    c.pin = (c.pin[0], c.pin[1] - 3.0)
    assert any("band" in m and "alarm_grp" in m for m in _b016(v))
