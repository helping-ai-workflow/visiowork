import pathlib

import pytest

from visiowork import audit as audit_mod
from visiowork.block import build as B
from visiowork.block import spec as S
from visiowork.lint import runner
from visiowork.model import Connect, Document, Page, Shape
from visiowork.sim import FakeVisio

EX = pathlib.Path(__file__).resolve().parents[2] / "skills" / "drawing-block-diagram"
FILL = {"datapath": "RGB(243, 158, 135)", "control": "RGB(236,230,219)", "safety": "#e1eee8", "neighbour": "#f9cec3",
        "service": "#c8b593", "frame": "#dacdb7"}


class P:
    """Hand-built block page."""

    def __init__(self, kind="small", w=20, h=20):
        self.pg = Page(1, "p", w, h)
        self.kind = kind
        self.n = 0

    def _id(self):
        self.n += 1
        return self.n

    def box(self, bk, bid, x, y, w=2.0, h=1.0, role=None, text=None, fill=True, **data):
        i = self._id()
        d = {"BkKind": bk, "BkId": bid, "BkDiagram": self.kind, **data}
        if role:
            d["BkRole"] = role
        st = {"FillForegnd": FILL[role]} if role in FILL and fill else {}
        self.pg.shapes[i] = Shape(i, f"s{i}", "Text", bid if text is None else text, d, {}, (x, y), (w, h), False, 1, style=st)
        return i

    def edge(self, a, b, label="sig", flow="data", bus=False, layers=None, verts=None, glue=True, bk=True, dynamic=True):
        i = self._id()
        d = {"BkEdge": "1", "BkLabel": label, "BkFlow": flow, "BkBus": "1" if bus else "0"} if bk else {}
        self.pg.shapes[i] = Shape(i, f"e{i}", "Connector", label, d, {}, (0, 0), (1, 0), True, 1,
                                  verts=verts, dynamic=dynamic, layers=[flow] if layers is None else layers)
        if glue:
            self.pg.connects += [Connect(i, "begin", a), Connect(i, "end", b)]
        return i

    def legend(self, keys):
        self.box("legend", "legend", 18, 1, 1, 1)
        for k in keys:
            self.box("legend", f"legend.{k}", 18, 1, 1, 1)

    def doc(self, *more):
        return Document("x.vsdx", [self.pg, *more])


def lint(doc, kind="block", scope=None, names=None):
    ctx = runner.LintCtx(kind=kind, scope=scope, page_names=names)
    return runner.run(doc, audit_mod.default_rules(kind), ctx).violations


def ids(vs, rule):
    return [v for v in vs if v.rule == rule]


def two(p=None):
    p = p or P()
    a = p.box("block", "a", 3, 3, role="datapath")
    b = p.box("block", "b", 9, 3, role="datapath")
    return p, a, b


def test_rules_file_loads_every_b_rule():
    """A3 deferred: the block post-audit must run the B-rules, so the rules file must exist and carry B001-B016."""
    assert audit_mod.RULES["block"].exists()
    rules = runner.load_rules(audit_mod.default_rules("block"))
    got = {r["id"] for r in rules if r["applies"] == "block"}
    assert got == {f"B{i:03d}" for i in range(1, 17)}
    sev = {r["id"]: r["severity"] for r in rules}
    assert sev["B016"] == "error" and sev["B010"] == sev["B013"] == "warn" and sev["B014"] == sev["B015"] == "info"


def test_unknown_shape_reported():
    p, a, b = two()
    p.box("block", "c", 5, 5, role=None)                       # Bk kind but no role
    i = p._id()                                               # plain user rectangle inside the diagram
    p.pg.shapes[i] = Shape(i, "Rectangle", None, "mine", {}, {}, (6, 3), (1, 1), False, 1)
    ann = p._id()                                             # text-only annotation inside the diagram: info, not an error
    p.pg.shapes[ann] = Shape(ann, "Text", "Text", "note", {}, {}, (7, 4), (1, 0.3), False, 1,
                             style={"FillPattern": "0", "LinePattern": "0"})
    far = p._id()
    p.pg.shapes[far] = Shape(far, "Rectangle", None, "far", {}, {}, (19, 19), (1, 1), False, 1)
    vs = ids(lint(p.doc()), "B001")
    assert sorted(i for v in vs for i in v.shape_ids) == [3, i]
    assert far not in [i for v in vs for i in v.shape_ids] and ann not in [i for v in vs for i in v.shape_ids]
    assert all("block adopt --shape" in v.message for v in vs if "unlabelled" in v.message)
    [n] = ids(lint(p.doc()), "B015")
    assert n.severity == "info" and n.shape_ids == [ann] and "annotation without BkKind (ok)" in n.message
    filled = p._id()                                          # only a fill (no outline) still looks like a block
    p.pg.shapes[filled] = Shape(filled, "R", None, "", {}, {}, (6, 4), (1, 1), False, 1, style={"FillPattern": "1", "LinePattern": "0"})
    assert filled in [i for v in ids(lint(p.doc()), "B001") for i in v.shape_ids]
    assert all(v.severity == "error" for v in vs)


def test_known_roles_pass_b001():
    p, a, b = two()
    assert not ids(lint(p.doc()), "B001")


def test_label_lines_and_note_length():
    p = P()
    p.box("block", "a", 3, 3, role="datapath", text="a\nname\nshort note")
    p.box("block", "b", 9, 3, role="datapath", text="b\nname\n" + "x" * 25)
    p.box("block", "c", 3, 8, role="datapath", text="c\nn\nnote\nextra")
    vs = ids(lint(p.doc()), "B002")
    assert sorted(v.shape_ids[0] for v in vs) == [2, 3]


def test_two_line_name_without_note_is_not_a_long_note():
    p = P()
    p.box("block", "a", 3, 3, role="datapath", text="a\nFirst name line\n" + "y" * 30, BkNote="")           # 2-line name, no note
    p.box("block", "b", 9, 3, role="datapath", text="b\nname\n" + "x" * 25, BkNote="x" * 25)            # a real, too long note
    assert [v.shape_ids[0] for v in ids(lint(p.doc()), "B002")] == [2]


def test_edge_label_present_and_short():
    p, a, b = two()
    p.edge(a, b, "ok")
    e1 = p.edge(a, b, "")
    p.pg.shapes[e1].data["BkLabel"] = ""
    e2 = p.edge(a, b, "x" * 21)
    assert sorted(v.shape_ids[0] for v in ids(lint(p.doc()), "B003")) == [e1, e2]


def test_orthogonal_routes():
    p, a, b = two()
    ok = p.edge(a, b, "ok", verts=[(4, 3), (4, 5), (9, 5)])
    diag = p.edge(a, b, "diag", verts=[(4, 3), (9, 5)])
    stat = p.edge(a, b, "stat", dynamic=False)
    assert sorted(v.shape_ids[0] for v in ids(lint(p.doc()), "B004")) == [diag, stat]
    assert ok not in [v.shape_ids[0] for v in ids(lint(p.doc()), "B004")]


def test_edge_through_block():
    p, a, b = two()
    m = p.box("block", "mid", 6, 3, role="control")
    through = p.edge(a, b, "thru", verts=[(4, 3), (11, 3)])               # runs across mid (own blocks a / b excluded)
    around = p.edge(a, b, "around", verts=[(4, 3.6), (4, 5), (11, 5), (11, 3.6)])
    touch = p.edge(a, m, "touch", verts=[(4, 3), (5, 3)])                 # ends on its own block
    vs = ids(lint(p.doc()), "B005")
    assert [v.shape_ids for v in vs] == [[through, m]]


def test_missing_verts_info_not_crash():
    p, a, b = two()
    e = p.edge(a, b, "x")
    vs = lint(p.doc())
    assert not ids(vs, "B005") and not ids(vs, "B004")
    [v] = ids(vs, "B014")
    assert v.severity == "info" and v.shape_ids == [e]
    assert runner.Report(vs).to_dict()["infos"] >= 1


def _full_page():
    p = P()
    fr = p.box("frame", "top", 10, 8, 16, 12, role="frame")
    a = p.box("block", "a", 4, 8, role="datapath", BkShared="1")
    b = p.box("block", "b", 8, 8, role="control", BkGated="EN=1")
    p.edge(a, b, "d", bus=True)
    p.edge(a, b, "c", flow="control")
    return p


def test_legend_present_and_exact():
    p = _full_page()
    assert any("no legend" in v.message for v in ids(lint(p.doc()), "B006"))
    p.legend(["datapath", "control", "frame", "line.data.bus", "line.control", "shared", "gated"])
    assert not ids(lint(p.doc()), "B006")
    p.box("legend", "legend.safety", 18, 1, 1, 1)           # a role the page does not use
    [v] = ids(lint(p.doc()), "B006")
    assert "does not use: safety" in v.message
    q = _full_page()
    q.legend(["datapath", "frame", "line.data.bus", "line.control", "shared", "gated"])      # control role missing
    [v] = ids(lint(q.doc()), "B006")
    assert "does not list" in v.message and "control" in v.message


def test_bkid_unique_per_page():
    p, a, b = two()
    p.box("block", "a", 3, 9, role="datapath")
    p.box("note", "x", 1, 1)
    p.box("note", "x", 2, 2)                                # notes (CDC markers) may repeat
    [v] = ids(lint(p.doc()), "B007")
    assert "'a'" in v.message and len(v.shape_ids) == 2


def test_small_limits():
    p = P()
    for i in range(13):
        p.box("block", f"b{i}", 1 + (i % 6) * 2.5, 2 + (i // 6) * 2, 1.0, 1.0, role="datapath")
    assert len(ids(lint(p.doc()), "B008")) == 1
    q = P()
    a, b = q.box("block", "a", 3, 3, role="datapath"), q.box("block", "b", 9, 3, role="datapath")
    for i in range(26):
        q.edge(a, b, f"e{i}")
    [v] = ids(lint(q.doc()), "B008")
    assert "26 edges" in v.message
    big = P("large")                                        # the limits are small-diagram only
    for i in range(13):
        big.box("block", f"b{i}", 1 + i, 2, 0.5, 0.5, role="datapath")
    assert not ids(lint(big.doc()), "B008")


def test_large_nesting_depth():
    from visiowork.block.spec import MAX_CONTAINER_LEVELS as N
    p = P("large")
    for i in range(N):                                              # N nested container levels
        p.box("container", f"c{i}", 20, 20, 30 - 2 * i, 30 - 2 * i, role="frame")
    p.box("block", "ok", 20, 20, 2, 2, role="datapath")             # a block in the innermost one: allowed
    assert not ids(lint(p.doc()), "B009")
    extra = p.box("container", f"c{N}", 20, 20, 30 - 2 * N, 30 - 2 * N, role="frame")    # one level too many
    vs = ids(lint(p.doc()), "B009")
    assert extra in [i for v in vs for i in v.shape_ids]       # the extra container and the block now inside it


def test_missing_link_warns():
    p = P("large")
    a = p.box("block", "a", 3, 3, role="datapath", BkLink="there")
    p.pg.shapes[a].link = "there"
    p.box("block", "b", 8, 3, role="datapath", BkLink="gone")
    other = Page(2, "there", 5, 5)
    vs = ids(lint(p.doc(other)), "B010")
    assert [v.severity for v in vs] == ["warn"] and "gone" in vs[0].message
    for sh in p.pg.shapes.values():           # a one-page read still knows every page name; the links are really there
        sh.link = sh.data["BkLink"]
    assert not ids(lint(p.doc(), names={"there", "gone"}), "B010")


def test_link_set_but_never_drawn_warns_with_the_fix():
    p = P("large")
    p.box("block", "a", 3, 3, role="datapath", BkLink="there")          # BkLink set, the page exists now, the shape has no hyperlink
    vs = ids(lint(p.doc(Page(2, "there", 5, 5))), "B010")
    assert [v.severity for v in vs] == ["warn"] and "block set --id a --link there" in vs[0].message
    next(iter(p.pg.shapes.values())).link = "there"
    assert not ids(lint(p.doc(Page(2, "there", 5, 5))), "B010")


def test_fill_matches_palette():
    p = P()
    p.box("block", "a", 3, 3, role="datapath")
    bad = p.box("block", "b", 8, 3, role="control")
    p.pg.shapes[bad].style["FillForegnd"] = "RGB(243, 158, 135)"
    unread = p.box("block", "c", 3, 8, role="control", fill=False)       # no fill cell read back: not judged
    assert [v.shape_ids for v in ids(lint(p.doc()), "B011")] == [[bad]]


def test_edge_exactly_one_layer():
    p, a, b = two()
    p.edge(a, b, "ok")
    none = p.edge(a, b, "none", layers=[])
    both = p.edge(a, b, "both", layers=["data", "review"])
    assert sorted(v.shape_ids[0] for v in ids(lint(p.doc()), "B012")) == [none, both]


def test_plain_connector_on_blocks_reported():
    p, a, b = two()
    c = p.edge(a, b, bk=False, layers=[])
    free = p.edge(0, 0, bk=False, glue=False)                # glued to nothing of ours: C001's business
    vs = ids(lint(p.doc()), "B012")
    assert [v.shape_ids for v in vs] == [[c]]


def test_service_edge_ends_on_frame():
    p = P()
    fr = p.box("frame", "top", 10, 8, 16, 12, role="frame")
    svc = p.box("outside", "stat_regs", 3, 3, role="service")
    blk = p.box("block", "a", 10, 8, role="datapath")
    ok = p.edge(svc, fr, "reg_if")
    bad = p.edge(svc, blk, "reg_cfg")
    nb = p.box("outside", "up", 3, 15, role="neighbour")
    p.edge(nb, blk, "s_axis")                                # a neighbour may feed a sub-block
    [v] = ids(lint(p.doc()), "B013")
    assert v.severity == "warn" and v.shape_ids[0] == bad


def test_scope_aware():
    p = P()
    a1 = p.box("block", "a", 3, 3, role="datapath", Scope="s1")
    p.box("block", "a", 9, 3, role="datapath", Scope="s2")          # same id, other scope: no clash
    p.box("block", "a", 3, 9, role="datapath", Scope="s2")          # clash inside s2
    assert len(ids(lint(p.doc()), "B007")) == 1
    assert not ids(lint(p.doc(), scope="s1"), "B007")
    assert len(ids(lint(p.doc(), scope="s2"), "B007")) == 1
    q = P()
    q.box("block", "x", 3, 3, role=None, Scope="s1")
    assert ids(lint(q.doc(), scope="s1"), "B001") and not ids(lint(q.doc(), scope="s2"), "B001")


def test_non_block_page_untouched():
    pg = Page(1, "plain", 10, 10)
    pg.shapes[1] = Shape(1, "Rectangle", None, "x", {}, {}, (3, 3), (1, 1), False, 1)
    assert lint(Document("x", [pg]), kind=None) == [] or all(not v.rule.startswith("B") for v in lint(Document("x", [pg]), kind=None))


def build(name, scope=""):
    sp = S.load(EX / f"example-{name}.yaml")
    v = FakeVisio()
    v.apply(B.block_ops(sp, scope=scope, link_pages=set()), 1)
    return v.doc


@pytest.mark.parametrize("ex", ["small", "large"])
def test_examples_lint_clean(ex):
    doc = build(ex)
    doc.pages[0].name = "pg"
    for sh in doc.pages[0].shapes.values():       # the link page "exists": the hyperlink is drawn
        sh.link = sh.data.get("BkLink") or None
    rep = runner.run(doc, audit_mod.default_rules("block"), runner.LintCtx(kind="block", page_names={"pg", "alarm_hub"}))
    assert [v for v in rep.violations if v.severity == "error"] == []
    assert not [v for v in rep.violations if v.severity == "warn"]
    assert rep.status == "PASS"
    # FakeVisio has no routed verts: B005 is skipped with an info finding, not silently
    assert [v.rule for v in rep.violations if v.severity == "info"] == ["B014"]    # no B015: the examples hold no stray text


@pytest.mark.parametrize("ex", ["small", "large"])
def test_examples_no_other_kind_fires(ex):
    """Default (every kind) rules on a block page: no S / W rule fires, and C003 / C007-style page rules stay out (block pages are free)."""
    doc = build(ex, scope="top")
    doc.pages[0].width, doc.pages[0].height = 40, 40
    rep = runner.run(doc, audit_mod.default_rules(None), runner.LintCtx(kind=None))
    assert not [v for v in rep.violations if v.rule[0] in "SW" and v.severity != "info"]
    assert not [v for v in rep.violations if v.severity == "error"]
    assert not [v for v in rep.violations if v.rule in ("C002", "C003", "C006", "C007")]


def test_schematic_kind_ignores_block_rules():
    doc = build("small")
    vs = runner.run(doc, audit_mod.default_rules("schematic"), runner.LintCtx(kind="schematic")).violations
    assert not [v for v in vs if v.rule.startswith("B")]


def test_two_scopes_on_a_page_lint_clean():
    sp = S.load(EX / "example-small.yaml")
    v = FakeVisio()
    v.apply(B.block_ops(sp, scope="a", link_pages=set()), 1)
    v.apply(B.block_ops(sp, scope="b", offset=(0, 14), link_pages=set(), layers={"data", "control", "review"}), 1)
    doc = v.doc
    doc.pages[0].width, doc.pages[0].height = 40, 40
    for sc in (None, "a", "b"):
        rep = runner.run(doc, audit_mod.default_rules("block"), runner.LintCtx(kind="block", scope=sc))
        assert not [x for x in rep.violations if x.severity == "error"], (sc, [x.message for x in rep.violations if x.severity == "error"])


def test_user_plain_shape_in_built_example():
    doc = build("small")
    pg = doc.pages[0]
    fr = next(s for s in pg.shapes.values() if s.data.get("BkKind") == "frame")
    i = max(pg.shapes) + 1
    pg.shapes[i] = Shape(i, "Rectangle", None, "mine", {}, {}, fr.pin, (0.5, 0.5), False, 1)
    c = i + 1
    blk = next(s for s in pg.shapes.values() if s.data.get("BkKind") == "block")
    pg.shapes[c] = Shape(c, "Dynamic connector", "Dynamic connector", "", {}, {}, (0, 0), (1, 0), True, 1, dynamic=True)
    pg.connects += [Connect(c, "begin", blk.id), Connect(c, "end", i)]
    vs = runner.run(doc, audit_mod.default_rules("block"), runner.LintCtx(kind="block", page_names={"alarm_hub"})).violations
    assert i in [x for v in ids(vs, "B001") for x in v.shape_ids] and not ids(vs, "B015")
    t = c + 1                                                 # a text-only callout inside the figure: info only
    pg.shapes[t] = Shape(t, "Text", "Text", "see note", {}, {}, fr.pin, (1, 0.3), False, 1, style={"FillPattern": "0", "LinePattern": "0"})
    vs = runner.run(doc, audit_mod.default_rules("block"), runner.LintCtx(kind="block", page_names={"alarm_hub"})).violations
    assert [v.shape_ids for v in ids(vs, "B015")] == [[t]] and t not in [x for v in ids(vs, "B001") for x in v.shape_ids]
    assert [v.shape_ids for v in ids(vs, "B012")] == [[c]]
