"""Large block diagrams: nesting deeper than two container levels, partition columns, and visible control edges."""
import pytest
import yaml

from visiowork import audit as audit_mod
from visiowork.block import build as B
from visiowork.block import edit as E
from visiowork.block import layout as L
from visiowork.block import spec as S
from visiowork.lint import runner
from visiowork.sim import FakeVisio

DEEP = """
kind: large
title: chip_top
containers:
  - {id: lvl0, name: lvl0, cell: [0, 0]}
  - {id: lvl1, name: lvl1, parent: lvl0, cell: [0, 0]}
  - {id: lvl2, name: lvl2, parent: lvl1, cell: [0, 0]}
  - {id: lvl3, name: lvl3, parent: lvl2, cell: [0, 0]}
  - {id: side, name: side, parent: lvl1, cell: [0, 1]}
blocks:
  - {id: leaf_a, name: leaf_a, role: datapath, parent: lvl3, cell: [0, 0]}
  - {id: leaf_b, name: leaf_b, role: datapath, parent: lvl3, cell: [0, 1]}
  - {id: leaf_c, name: leaf_c, role: datapath, parent: side, cell: [0, 0]}
edges:
  - {from: leaf_a, to: leaf_b, label: data, bus: true}
  - {from: leaf_b, to: leaf_c, label: hold_req, kind: control}
"""

COLS = """
kind: large
title: chip_top
bands_dir: columns
bands:
  - {id: PART_A, name: PART_A}
  - {id: PART_B, name: PART_B}
  - {id: PART_C, name: PART_C}
containers:
  - {id: core, name: core, band: PART_A, cell: [0, 0]}
  - {id: site, name: site, band: PART_B, cell: [0, 0]}
  - {id: pad, name: pad, band: PART_C, cell: [0, 0]}
blocks:
  - {id: c1, name: c1, role: datapath, parent: core, cell: [0, 0]}
  - {id: c2, name: c2, role: datapath, parent: core, cell: [1, 0]}
  - {id: s1, name: s1, role: datapath, parent: site, cell: [0, 0]}
  - {id: p1, name: p1, role: datapath, parent: pad, cell: [0, 0]}
edges:
  - {from: c1, to: s1, label: tx_data, bus: true}
  - {from: s1, to: p1, label: line, bus: true}
"""


def sp(text, **upd):
    d = yaml.safe_load(text)
    d.update(upd)
    s = S.from_dict(d)
    S.validate(s)
    return s


def inside(o, i, m=0.05):
    return o[0] + m <= i[0] and o[1] + m <= i[1] and i[0] + i[2] + m <= o[0] + o[2] and i[1] + i[3] + m <= o[1] + o[3]


def drawn(s):
    v = FakeVisio()
    v.apply(B.block_ops(s, link_pages=set()), 1)
    return v


def errors(v):
    rep = runner.run(v.doc, audit_mod.default_rules("block"), runner.LintCtx(kind="block", page_names={p.name for p in v.doc.pages}))
    return [(x.rule, x.message) for x in rep.violations if x.severity == "error"]


def by_id(pg, bid):
    return next(s for s in pg.shapes.values() if not s.one_d and s.data.get("BkId") == bid)


# ---------------------------------------------------------------- nesting depth
def test_four_container_levels_are_accepted_and_nest():
    r = L.place(sp(DEEP)).rect
    for o, k in (("lvl0", "lvl1"), ("lvl1", "lvl2"), ("lvl2", "lvl3"), ("lvl3", "leaf_a"), ("lvl3", "leaf_b"),
                 ("lvl1", "side"), ("side", "leaf_c")):
        assert inside(r[o], r[k]), (o, k)
    assert r["leaf_a"][2:] == (L.GRAND_W, L.GRAND_H)          # a block below depth 0 keeps the grandchild size


def test_nesting_has_a_ceiling():
    d = yaml.safe_load(DEEP)
    prev = "lvl3"
    for i in range(4, 4 + S.MAX_CONTAINER_LEVELS - 3):          # lvl4 .. one past the limit
        d["containers"].append({"id": f"lvl{i}", "name": f"lvl{i}", "parent": prev, "cell": [1, 0]})
        prev = f"lvl{i}"
    with pytest.raises(S.SpecError, match="nesting deeper than"):
        S.validate(S.from_dict(d))
    d["containers"].pop()
    S.validate(S.from_dict(d))                                 # exactly at the limit: fine


def test_container_of_containers_sizes_each_column_to_its_own_child():
    """A container holding only containers does not widen a narrow child column to the widest sibling."""
    r = L.place(sp(DEEP)).rect
    lvl1, lvl2, side = r["lvl1"], r["lvl2"], r["side"]
    assert side[2] < lvl2[2]
    gap = side[0] - (lvl2[0] + lvl2[2])
    assert 0 < gap <= L.GAP + 1e-6
    assert lvl1[0] + lvl1[2] - (side[0] + side[2]) <= L.MARGIN + 1e-6


def test_deep_build_draws_parents_behind_children_and_audits_clean():
    v = drawn(sp(DEEP))
    pg = v.doc.pages[0]
    z = list(pg.shapes)
    order = [by_id(pg, i).id for i in ("lvl0", "lvl1", "lvl2", "lvl3", "leaf_a")]
    assert [z.index(i) for i in order] == sorted(z.index(i) for i in order)
    assert errors(v) == []


def test_b009_counts_against_the_new_ceiling():
    v = drawn(sp(DEEP))
    assert not [m for r, m in errors(v) if r == "B009"]


# ---------------------------------------------------------------- partition columns
def test_bands_dir_columns_lays_bands_left_to_right_same_height():
    r = L.place(sp(COLS)).rect
    a, b, c = r["PART_A"], r["PART_B"], r["PART_C"]
    assert a[0] + a[2] <= b[0] and b[0] + b[2] <= c[0]
    assert a[1] == b[1] == c[1] and a[3] == b[3] == c[3]
    for band, cont in (("PART_A", "core"), ("PART_B", "site"), ("PART_C", "pad")):
        assert inside(r[band], r[cont])


def test_bands_dir_columns_label_on_top_and_audits_clean():
    v = drawn(sp(COLS))
    pg = v.doc.pages[0]
    band, lab, core = by_id(pg, "PART_A").bbox(), by_id(pg, "PART_A.label").bbox(), by_id(pg, "core").bbox()
    assert band[0] - 0.02 <= lab[0] and lab[2] <= band[2] + 0.02 and lab[1] >= core[3] - 0.02     # label strip above the container
    assert by_id(pg, "PART_A").data.get("BkBandDir") == "columns"
    assert errors(v) == []


def test_bands_dir_validation():
    with pytest.raises(S.SpecError, match="bands_dir"):
        sp(COLS, bands_dir="diagonal")
    with pytest.raises(S.SpecError, match="bands_dir"):
        sp("kind: small\nblocks: [{id: a, cell: [1, 0], role: datapath}]\n", bands_dir="columns")
    assert sp(COLS.replace("bands_dir: columns\n", "")).bands_dir == "rows"


def test_growing_a_container_in_a_column_band_keeps_it_inside_and_refuses_overlap():
    v = drawn(sp(COLS))
    ed = E.Edit(v.doc.pages[0])
    v.apply(ed.add("c3", "c3", cell=(2, 0), parent="core"), 1)        # grows downwards: every column band keeps the same height
    pg = v.doc.pages[0]
    bands = [by_id(pg, b).bbox() for b in ("PART_A", "PART_B", "PART_C")]
    assert inside(by_id(pg, "PART_A").bbox(), by_id(pg, "core").bbox(), 0)
    assert len({(round(b[1], 4), round(b[3], 4)) for b in bands}) == 1
    lab = by_id(pg, "PART_A.label").bbox()
    assert lab[1] >= by_id(pg, "core").bbox()[3] - 0.02
    assert errors(v) == []
    with pytest.raises(S.SpecError, match="spot is taken"):
        E.Edit(v.doc.pages[0]).add("c9", "c9", cell=(0, 1), parent="core")   # sideways onto PART_B's container
    for i in ("site", "s1"):                                                # clear the spot: only the band is in the way now
        sh = by_id(pg, i)
        sh.pin = (sh.pin[0], sh.pin[1] - 20.0)
    with pytest.raises(S.SpecError, match="would grow into band 'PART_B'"):
        E.Edit(v.doc.pages[0]).add("c9", "c9", cell=(0, 1), parent="core")


# ---------------------------------------------------------------- control edges on large pages
def test_show_control_makes_the_control_layer_visible_on_large():
    hidden = drawn(sp(DEEP)).doc.pages[0]
    assert not hidden.layers["control"]["visible"]
    shown = drawn(sp(DEEP, show_control=True)).doc.pages[0]
    assert shown.layers["control"] == {"visible": True, "printable": True}
    assert shown.layers["review"]["visible"] is False


def test_show_control_validation():
    with pytest.raises(S.SpecError, match="show_control"):
        sp("kind: small\nblocks: [{id: a, cell: [1, 0], role: datapath}]\n", show_control=True)


# ---------------------------------------------------------------- a container holding containers AND blocks
MIXED = """
kind: large
title: chip_top
containers:
  - {id: hub, name: hub, cell: [0, 0]}
  - {id: wide, name: wide, parent: hub, cell: [0, 0]}
  - {id: narrow, name: narrow, parent: hub, cell: [0, 1]}
blocks:
  - {id: w1, name: w1, role: datapath, parent: wide, cell: [0, 0]}
  - {id: w2, name: w2, role: datapath, parent: wide, cell: [0, 1]}
  - {id: w3, name: w3, role: datapath, parent: wide, cell: [0, 2]}
  - {id: w4, name: w4, role: datapath, parent: wide, cell: [1, 0]}
  - {id: n1, name: n1, role: datapath, parent: narrow, cell: [0, 0]}
  - {id: regs, name: regs, role: control, parent: hub, cell: [0, 2]}
  - {id: stat, name: stat, role: control, parent: hub, cell: [1, 0]}
  - {id: intr, name: intr, role: control, parent: hub, cell: [2, 2]}
edges:
  - {from: w3, to: n1, label: data, bus: true}
"""


def test_mixed_holder_sizes_each_column_and_row_to_its_own_children():
    r = L.place(sp(MIXED)).rect
    hub, wide, narrow, regs, stat, intr = (r[i] for i in ("hub", "wide", "narrow", "regs", "stat", "intr"))
    assert narrow[0] - (wide[0] + wide[2]) == pytest.approx(L.GAP)           # column 1 starts right after the wide column
    assert regs[0] - (narrow[0] + narrow[2]) == pytest.approx(L.GAP)         # the block column is not as wide as `wide`
    assert regs[2:] == (L.BLOCK_W, L.BLOCK_H)
    assert wide[1] - (stat[1] + stat[3]) == pytest.approx(L.GAP)             # row 1 starts right under row 0 (as tall as `wide`)
    assert stat[1] - (intr[1] + intr[3]) == pytest.approx(L.GAP)             # row 1 is only a block tall, not as tall as `wide`
    for k in ("wide", "narrow", "regs", "stat", "intr"):
        assert inside(hub, r[k])


def test_mixed_holder_edit_grid_reads_the_drawn_cells_and_relayout_is_noop():
    v = drawn(sp(MIXED))
    assert errors(v) == []
    pg = v.doc.pages[0]
    e = E.Edit(pg)
    grid = e._grid("hub")
    got = {s.data["BkId"]: e.cell_of(grid, s) for _, s in e.members(grid)}
    assert got == {"regs": (0, 2), "stat": (1, 0), "intr": (2, 2)}
    for _, s in e.members(grid):                         # BkCell ignored: the position alone maps to the same cell
        assert e.nearest(grid, e.rect(s)) == got[s.data["BkId"]]
    ops = E.Edit(pg).relayout(1, parent="hub")                   # stat already sits in column 0
    assert [o for o in ops.ops if o["kind"] == "move"] == []
    with pytest.raises(S.SpecError, match="spot is taken"):     # packing regs to column 0 would land on the `wide` container
        E.Edit(pg).relayout(0, parent="hub")


def test_mixed_holder_add_lands_on_the_drawn_column():
    v = drawn(sp(MIXED))
    pg = v.doc.pages[0]
    v.apply(E.Edit(pg).add("dbg", "dbg", cell=(1, 2), parent="hub", role="control"), 1)
    pg = v.doc.pages[0]
    assert by_id(pg, "dbg").bbox()[0] == pytest.approx(by_id(pg, "regs").bbox()[0])
    assert errors(v) == []


# ---------------------------------------------------------------- container link
def test_a_container_links_to_its_own_page():
    s = sp(DEEP.replace("{id: lvl1, name: lvl1, parent: lvl0, cell: [0, 0]}",
                        "{id: lvl1, name: lvl1, parent: lvl0, cell: [0, 0], link: lvl1_page}"))
    assert next(c for c in s.containers if c.id == "lvl1").link == "lvl1_page"
    ops = B.block_ops(s, link_pages={"lvl1_page"}).ops
    lvl1 = next(o for o in ops if o["kind"] == "drop" and o["data"].get("BkId") == "lvl1")
    assert lvl1["data"]["BkLink"] == "lvl1_page"
    assert any(o["kind"] == "hyperlink" and o["page_name"] == "lvl1_page" for o in ops)
    assert not any(o["kind"] == "hyperlink" for o in B.block_ops(s, link_pages=set()).ops)   # missing page: data only
