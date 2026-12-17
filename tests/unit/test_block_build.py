import pathlib

import pytest
import yaml

from visiowork.block import build as B
from visiowork.block import spec as S
from visiowork.block.layout import place
from visiowork.sim import FakeVisio

EX = pathlib.Path(__file__).resolve().parents[2] / "skills" / "drawing-block-diagram"
PALETTE = {"datapath": "#f39e87", "control": "#ece6db", "safety": "#e1eee8", "neighbour": "#f9cec3",
           "service": "#c8b593", "frame": "#dacdb7"}


def rgb(h):
    h = h.lstrip("#")
    return f"RGB({int(h[0:2], 16)},{int(h[2:4], 16)},{int(h[4:6], 16)})"


def draw(name_or_sp, **kw):
    sp = S.load(EX / f"example-{name_or_sp}.yaml") if isinstance(name_or_sp, str) else name_or_sp
    kw.setdefault("link_pages", set())
    ops = B.block_ops(sp, **kw)
    v = FakeVisio()
    v.apply(ops, 1)
    return v.doc.pages[0], sp


def spec_of(d):
    sp = S.from_dict(d)
    S.validate(sp)
    return sp


def bk(pg, kind=None):
    return [s for s in pg.shapes.values() if "BkKind" in s.data and (kind is None or s.data["BkKind"] == kind)]


def test_every_shape_has_bk_data():
    for ex in ("small", "large"):
        pg, sp = draw(ex, scope="top")
        for s in pg.shapes.values():
            if s.one_d:
                assert s.data["BkEdge"] == "1" and s.data["BkLabel"] and s.data["BkFlow"] in ("data", "control")
                assert s.data["BkBus"] in ("0", "1")
            else:
                assert s.data["BkKind"] in ("block", "outside", "frame", "container", "band", "legend", "note")
                assert s.data["BkId"] and s.data["BkDiagram"] == sp.kind
            assert s.data["Scope"] == "top"
        for s in bk(pg, "block"):
            assert s.data["BkRole"] in ("datapath", "control", "safety")
            assert set(("BkShared", "BkGated", "BkLink")) <= set(s.data)
        assert all(s.data["BkRole"] in PALETTE for s in bk(pg, "outside") + bk(pg, "frame") + bk(pg, "container"))
        assert len(bk(pg, "block")) == len(sp.blocks)
        assert len([s for s in pg.shapes.values() if s.one_d]) == len(sp.edges)


def test_role_fill_matches_palette():
    for ex in ("small", "large"):
        pg, _ = draw(ex)
        for s in bk(pg, "block") + bk(pg, "outside") + bk(pg, "frame") + bk(pg, "container"):
            assert s.style["FillForegnd"] == rgb(PALETTE[s.data["BkRole"]])
    small, _ = draw("small")
    assert {s.data["BkId"]: s.size for s in bk(small, "block")}["check_unit"] == (2.1, 1.25)
    assert {s.data["BkId"]: s.size for s in bk(small, "outside")}["up_src"] == (2.2, 0.7)
    assert {s.data["BkId"]: s.style["LineColor"] for s in bk(small, "block")}["err_merge"] == rgb("#4a856a")


def test_edge_style_by_flow_and_bus():
    pg, sp = draw("small")
    by = {s.data["BkLabel"]: s for s in pg.shapes.values() if s.one_d}
    assert by["stage_data"].line == {"weight_pt": 1.5, "pattern": 1, "color": "#000000", "end_arrow": 13}
    assert by["chk_start"].line == {"weight_pt": 0.75, "pattern": 2, "color": "#7f7f7f", "end_arrow": 13}
    assert by["chk_start"].text == "chk_start"            # R3 label on the connector itself
    assert sum(c.to_cp is not None for c in pg.connects) == 3     # only the 3 frame edges use named points; the rest are dynamic
    sp2 = spec_of({"kind": "small", "blocks": [{"id": "a", "cell": [1, 0], "role": "datapath"}, {"id": "b", "cell": [1, 1], "role": "datapath"}],
                   "edges": [{"from": "a", "to": "b", "label": "x"}]})
    pg2, _ = draw(sp2)
    [e] = [s for s in pg2.shapes.values() if s.one_d]
    assert e.line["weight_pt"] == 0.75 and e.line["pattern"] == 1


def test_control_layer_hidden_on_large_only():
    small, _ = draw("small")
    large, _ = draw("large")
    assert small.layers == {"data": {"visible": True, "printable": True}, "control": {"visible": True, "printable": True},
                            "review": {"visible": False, "printable": False}}
    assert large.layers["data"]["visible"] and not large.layers["control"]["visible"] and not large.layers["review"]["visible"]
    for pg in (small, large):
        for s in pg.shapes.values():
            if s.one_d:
                assert s.layers == [s.data["BkFlow"]]
    # an explicit layer override wins
    sp = spec_of({"kind": "small", "blocks": [{"id": "a", "cell": [1, 0], "role": "datapath"}, {"id": "b", "cell": [1, 1], "role": "datapath"}],
                  "edges": [{"from": "a", "to": "b", "label": "x", "layer": "review"}]})
    pg, _ = draw(sp)
    assert [s.layers for s in pg.shapes.values() if s.one_d] == [["review"]]


def test_legend_lists_used_only():
    pg, _ = draw("small")
    keys = {s.data["BkId"] for s in bk(pg, "legend") if s.text}
    assert keys == {"legend", "legend.datapath", "legend.control", "legend.safety", "legend.neighbour", "legend.service",
                    "legend.frame", "legend.line.data.bus", "legend.line.control", "legend.shared", "legend.gated"}
    sp = spec_of({"kind": "small", "blocks": [{"id": "a", "cell": [1, 0], "role": "datapath"}, {"id": "b", "cell": [1, 1], "role": "datapath"}],
                  "edges": [{"from": "a", "to": "b", "label": "x"}]})
    pg, _ = draw(sp)
    keys = {s.data["BkId"] for s in bk(pg, "legend") if s.text}
    assert keys == {"legend", "legend.datapath", "legend.frame", "legend.line.data"}
    # the legend sits inside its rect and the page
    lay = place(sp)
    x, y, w, h = lay.legend_rect
    for s in bk(pg, "legend"):
        x0, y0, x1, y1 = s.bbox()
        assert x - 1e-6 <= x0 and x1 <= x + w + 1e-6 and y - 1e-6 <= y0 and y1 <= y + h + 1e-6


def test_gated_and_shared_outline():
    pg, _ = draw("small")
    blocks = {s.data["BkId"]: s for s in bk(pg, "block")}
    assert blocks["fill_unit"].style["LinePattern"] == "2" and blocks["fill_unit"].data["BkGated"] == "FILL_EN=1"
    assert blocks["stage_in"].style["LinePattern"] == "2" and blocks["stage_in"].style["LineWeight"] == "0.5 pt"
    assert blocks["stage_in"].data["BkShared"] == "1"
    assert blocks["check_unit"].style["LinePattern"] == "1" and blocks["check_unit"].data["BkShared"] == "0"
    tags = [s for s in bk(pg, "note") if s.data["BkId"] == "fill_unit.gate"]
    assert [t.text for t in tags] == ["[FILL_EN=1]"]
    assert blocks["check_unit"].text == "check_unit\nCheck unit"
    assert blocks["stage_in"].text.count("\n") == 2           # id + name + note = 3 lines (R2)


def test_domain_tint_and_cdc_marker():
    pg, sp = draw("large")
    tints = [s for s in bk(pg, "note") if s.data["BkId"].startswith("domain.")]
    assert len(tints) == 2
    z = list(pg.shapes)
    blk = {s.data["BkId"]: s for s in bk(pg, "block")}
    for t in tints:
        assert z.index(t.id) < min(z.index(s.id) for s in blk.values())           # behind the blocks
    cdc = [s for s in bk(pg, "note") if s.data["BkId"].startswith("cdc.")]
    assert {s.data["BkId"] for s in cdc} == {"cdc.err_merge.alarm_hub"}
    [m] = cdc
    assert m.text == "CDC" and m.layers == ["control"]
    # one domain (or none) -> no tint, no marker
    d = yaml.safe_load((EX / "example-large.yaml").read_text())
    d["domains"] = d["domains"][:1]
    pg1, _ = draw(spec_of(d))
    assert not [s for s in bk(pg1, "note") if s.data["BkId"].startswith(("domain.", "cdc."))]


def test_domains_validated():
    d = yaml.safe_load((EX / "example-large.yaml").read_text())
    d["domains"][0]["blocks"].append("nope")
    with pytest.raises(S.SpecError, match="nope"):
        spec_of(d)
    d = yaml.safe_load((EX / "example-large.yaml").read_text())
    d["domains"][1]["blocks"].append("check_unit")
    with pytest.raises(S.SpecError, match="two clock domains"):
        spec_of(d)


def test_block_role_restricted():
    for role in ("frame", "neighbour", "service"):
        with pytest.raises(S.SpecError, match="role"):
            spec_of({"kind": "small", "blocks": [{"id": "a", "cell": [1, 0], "role": role}]})


def test_hyperlink_only_when_target_exists():
    sp = S.load(EX / "example-large.yaml")
    assert '"hyperlink"' not in B.block_ops(sp, link_pages=set()).to_json()
    assert '"hyperlink"' in B.block_ops(sp, link_pages={"alarm_hub"}).to_json()
    pg, _ = draw(sp, link_pages=set())
    assert [s.data["BkLink"] for s in bk(pg, "block") if s.data["BkLink"]] == ["alarm_hub"]    # data kept: the B-rule warns
    assert all(s.link is None for s in pg.shapes.values())


def test_build_refuses_nonempty_page():
    pg, _ = draw("small", scope="a")
    from visiowork.model import Document
    doc = Document("x.vsdx", [pg])
    with pytest.raises(S.SpecError, match="page already has a block diagram; use the edit commands"):
        B.check_page_empty(doc, 1)
    with pytest.raises(S.SpecError, match="edit commands"):
        B.check_page_empty(doc, 1, "a")
    B.check_page_empty(doc, 1, "b")                      # another scope may share the page
    empty = Document("x.vsdx", [FakeVisio().doc.pages[0]])
    B.check_page_empty(empty, 1)


def test_offset_and_scope_page_untouched():
    sp = S.load(EX / "example-small.yaml")
    ops = B.block_ops(sp, scope="s", offset=(10, 2))
    assert "set_page_size" not in ops.to_json()          # a scoped diagram shares the page: never resize it
    a, _ = draw(sp)
    b, _ = draw(sp, scope="s", offset=(10, 2))
    xa = {s.data["BkId"]: s.pin for s in bk(a, "block")}
    xb = {s.data["BkId"]: s.pin for s in bk(b, "block")}
    assert all(abs(xb[k][0] - xa[k][0] - 10) < 1e-6 and abs(xb[k][1] - xa[k][1] - 2) < 1e-6 for k in xa)


def test_label_no_text_background_and_tint_transparency():
    pg, _ = draw("large")
    edges = [s for s in pg.shapes.values() if s.one_d]
    assert edges and all(e.style.get("TextBkgnd") == "0" for e in edges)     # no label box (0.6.11; Visio's default box before)
    assert all(t.style["FillForegndTrans"] == "60%" for t in bk(pg, "note") if t.data["BkId"].startswith("domain."))


def drawn(name, **kw):
    kw.setdefault("link_pages", set())
    sp = S.load(EX / f"example-{name}.yaml")
    v = FakeVisio()
    v.apply(B.block_ops(sp, **kw), 1)
    return v, v.doc.pages[0], sp


def test_frame_edges_glue_to_spread_connection_points():
    v, pg, sp = drawn("small")
    frame = next(s for s in bk(pg, "frame"))
    cps = v.cps[frame.id]
    fx0, fy0, fx1, fy1 = frame.bbox()
    main = [s for s in bk(pg, "block") if s.data["BkId"] in ("stage_in", "check_unit", "fill_unit")]
    my0, my1 = min(s.bbox()[1] for s in main), max(s.bbox()[3] for s in main)
    ends = {}
    for e in [s for s in pg.shapes.values() if s.one_d]:
        for c in pg.connects:
            if c.connector_id == e.id and c.to_id == frame.id:
                ends[e.data["BkLabel"]] = c.to_cp
    assert set(ends) == {"clk_rst", "alarm_req", "reg_if"}
    assert len(set(ends.values())) == 3                        # a distinct point per edge
    assert ends["clk_rst"].startswith("left_above") and ends["alarm_req"].startswith("right_below") and ends["reg_if"].startswith("right_below")

    def ypage(n):
        return fy0 + cps[n][1] * (fy1 - fy0)
    assert ypage(ends["clk_rst"]) > my1                        # above the main row, left side
    assert cps[ends["clk_rst"]][0] == 0.0 and cps[ends["clk_rst"]][2:] == (-1, 0)
    below = [ends["alarm_req"], ends["reg_if"]]
    assert all(ypage(n) < my0 for n in below)                  # below the main row: never straddling it
    assert all(cps[n][0] == 1.0 and cps[n][2:] == (1, 0) for n in below)
    lo, hi = fy0, my0                                          # evenly spaced inside the part below the row, in target order
    assert [ypage(n) for n in below] == pytest.approx([hi - (hi - lo) / 3, hi - 2 * (hi - lo) / 3], abs=1e-3)
    assert not any(my0 <= ypage(n) <= my1 for n in ends.values())
    # non-frame edges keep dynamic glue
    assert any(c.to_cp is None for c in pg.connects)


def test_frame_cp_directions_top_bottom_row():
    sp = spec_of({"kind": "small", "blocks": [{"id": "a", "cell": [0, 0], "role": "datapath"}, {"id": "b", "cell": [1, 0], "role": "datapath"},
                                              {"id": "c", "cell": [2, 0], "role": "datapath"}],
                  "outside": [{"id": "up", "role": "neighbour", "side": "upstream"}, {"id": "dn", "role": "neighbour", "side": "downstream"}],
                  "edges": [{"from": "up", "to": "frame", "label": "x"}, {"from": "frame", "to": "dn", "label": "y"}]})
    v = FakeVisio()
    v.apply(B.block_ops(sp, link_pages=set()), 1)
    pg = v.doc.pages[0]
    f = next(s for s in bk(pg, "frame"))
    got = v.cps[f.id]
    assert {n: (c[0], c[2:]) for n, c in got.items()} == {"left_row_1": (0.0, (-1, 0)), "right_row_1": (1.0, (1, 0))}
    assert all(0 < c[1] < 1 for c in got.values())


def test_two_scopes_share_page_layers():
    sp = S.load(EX / "example-small.yaml")
    v = FakeVisio()
    v.apply(B.block_ops(sp, scope="a", link_pages=set()), 1)
    ops2 = B.block_ops(sp, scope="b", offset=(0, 12), link_pages=set(), layers=set(v.doc.pages[0].layers))
    assert '"layer_add"' not in ops2.to_json()
    v.apply(ops2, 1)                                             # would raise "layer already exists" otherwise
    pg = v.doc.pages[0]
    assert len(pg.layers) == 3
    assert {s.data["Scope"] for s in pg.shapes.values()} == {"a", "b"}
    with pytest.raises(ValueError, match="already exists"):
        v.apply(B.block_ops(sp, scope="c", link_pages=set()), 1)


def test_tint_encloses_member_containers_and_z_order():
    v, pg, sp = drawn("large")
    z = list(pg.shapes)
    ids = {s.data["BkId"]: s for s in pg.shapes.values() if "BkId" in s.data}
    for d in sp.domains:
        t = ids[f"domain.{d['id']}"]
        tx0, ty0, tx1, ty1 = t.bbox()
        for bid in d["blocks"]:
            par = {blk.id: blk.parent for blk in sp.blocks}[bid]
            cmap = {c.id: c.parent for c in sp.containers}
            while par:
                x0, y0, x1, y1 = ids[par].bbox()
                assert tx0 <= x0 and ty0 <= y0 and x1 <= tx1 and y1 <= ty1, (d["id"], par)
                assert z.index(t.id) < z.index(ids[par].id)             # tint behind the container
                par = cmap[par]
            assert z.index(t.id) < z.index(ids[bid].id)
        for band in sp.bands:
            assert z.index(ids[band.id].id) < z.index(t.id)             # band behind the tint


def test_tint_non_contiguous_domain_keeps_nonmember_distinct():
    d = yaml.safe_load((EX / "example-large.yaml").read_text())
    # clk_a = stage_in (PART_A) + alarm_hub (PART_B): the bbox spans the other members' stuff
    d["domains"] = [{"id": "clk_a", "name": "clk_a", "blocks": ["stage_in", "alarm_hub"]},
                    {"id": "clk_b", "name": "clk_b", "blocks": ["fill_unit", "check_unit", "err_merge", "ctrl_fsm"]}]
    sp = spec_of(d)
    pg, _ = draw(sp)
    z = list(pg.shapes)
    ids = {s.data["BkId"]: s for s in pg.shapes.values() if "BkId" in s.data}
    t = ids["domain.clk_a"]
    tx0, ty0, tx1, ty1 = t.bbox()
    for nm in ("fill_unit", "check_unit", "ctrl_fsm"):             # a non-member inside the bbox is drawn above the tint
        x0, y0, x1, y1 = ids[nm].bbox()
        assert tx0 <= x0 and x1 <= tx1 and ty0 <= y0 and y1 <= ty1
        assert z.index(ids[nm].id) > z.index(t.id)
    for bid in ("stage_in", "alarm_hub"):
        assert z.index(ids[bid].id) > z.index(t.id)
    assert ids["alarm_grp"].bbox()[3] <= ty1 and tx0 <= ids["pipe_core"].bbox()[0]


def test_every_note_like_shape_on_exactly_one_layer():
    for ex in ("small", "large"):
        v, pg, sp = drawn(ex)
        for s in pg.shapes.values():
            if s.data.get("BkKind") in ("note", "legend"):
                if s.data["BkId"].startswith("cdc."):
                    continue
                if s.data["BkId"].startswith("legend.line.control"):       # I2: a control line-style row lives on the control layer
                    assert s.layers == ["control"]
                    continue
                assert s.layers == ["data"], (ex, s.data["BkId"], s.layers)
    v, pg, sp = drawn("large")
    cdc = [s for s in pg.shapes.values() if s.data.get("BkId", "").startswith("cdc.")]
    assert [s.layers for s in cdc] == [["control"]]
    assert {s.data["BkId"] for s in pg.shapes.values() if s.layers == ["data"] and "BkId" in s.data} >= {"title", "PART_A.label", "legend", "domain.clk_core"}


def test_scope_build_refuses_unscoped_diagram():
    from visiowork.model import Document
    pg, _ = draw("small")                    # unscoped diagram owns the page
    doc = Document("x.vsdx", [pg])
    with pytest.raises(S.SpecError, match="edit commands"):
        B.check_page_empty(doc, 1, "x")
    with pytest.raises(S.SpecError, match="edit commands"):
        B.check_page_empty(doc, 1)
    pg2, _ = draw("small", scope="a")
    doc2 = Document("x.vsdx", [pg2])
    with pytest.raises(S.SpecError):
        B.check_page_empty(doc2, 1, "a")
    B.check_page_empty(doc2, 1, "b")


def test_large_legend_control_rows_are_on_the_control_layer_after_the_visible_rows():
    v = FakeVisio()
    v.apply(B.block_ops(S.load(EX / "example-large.yaml"), link_pages=set()), 1)
    pg = v.doc.pages[0]
    rows = {s.data["BkId"]: s for s in pg.shapes.values() if s.data.get("BkKind") == "legend" and s.data["BkId"].startswith("legend.")}
    ctl = [s for k, s in rows.items() if k.startswith("legend.line.control")]
    assert ctl and all(s.layers == ["control"] for s in ctl)
    vis = [s for k, s in rows.items() if not k.startswith("legend.line.control") and k.split(".")[1] in ("shared", "gated", "line")]
    cy = lambda t: (t.bbox()[1] + t.bbox()[3]) / 2
    assert all(cy(c) < cy(t) for c in ctl for t in vis)


def test_unscoped_build_refuses_a_page_with_any_user_shape_and_finds_the_page_by_index():
    from visiowork.model import Document, Page, Shape
    pg = Page(2, "p2", 10, 10)               # a one-page read (-OnlyPage 2): the list holds just that page
    pg.shapes[1] = Shape(1, "Rectangle", None, "user's", {}, {}, (3, 3), (1, 1), False, 2)
    doc = Document("x.vsdx", [pg])
    with pytest.raises(S.SpecError, match="not a block diagram"):
        B.check_page_empty(doc, 2)
    B.check_page_empty(doc, 2, "a")          # a scoped diagram may share a page with other shapes (and never resizes it)
    with pytest.raises(S.SpecError, match="does not exist"):
        B.check_page_empty(doc, 1)
