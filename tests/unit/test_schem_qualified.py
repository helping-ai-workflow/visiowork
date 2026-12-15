"""Qualified-data CDC crossings: a net marked `qualified: true` (source register held stable until a synchronized event loads the
destination) is exempt from S006; a qualified net that does not cross domains is a stale flag (S018, warn)."""
import pathlib

from tests.unit.test_lint_schem import conn, doc, dot, sh
from tests.unit.test_schem_build import kinds, ops_of
from tests.unit.test_schem_spec import base
from visiowork.lint import runner, schem_rules as S
from visiowork.lint.runner import LintCtx
from visiowork.model import Connect
from visiowork.schem.spec import SchemSpec

RULES = str(pathlib.Path(__file__).parents[2] / "skills" / "drawing-logic-schematic" / "rules.yaml")


OPEN_SRC = '{"d": "not part of this test", "clk": "not part of this test"}'      # only q -> d is wired: the other pins are open on purpose (S021 / S022)
OPEN_DST = '{"clk": "not part of this test", "q": "not part of this test"}'


def crossing(sink_domain="clk_d", **cdata):
    """data_s_reg (clk_s).q -> data_d (sink_domain).d, one connector."""
    a = sh(1, 1, 5, "DFF", {"Inst": "data_s_reg", "Domain": "clk_s", "Open": OPEN_SRC})
    b = sh(2, 5, 5, "DFF", {"Inst": "data_d", "Domain": sink_domain, "Open": OPEN_DST})
    return doc([a, b, conn(50, Net="data_s", **cdata)], [Connect(50, "begin", 1, "q"), Connect(50, "end", 2, "d")])


def fanout_crossing(**cdata):
    """master_data_s (clk_s) -> dot -> data_d (clk_d).d and -> mirror (clk_s).d: one leg crosses, one does not."""
    a = sh(1, 1, 5, "DFF", {"Inst": "master_data_s", "Domain": "clk_s"})
    b = sh(2, 7, 5, "DFF", {"Inst": "data_d", "Domain": "clk_d"})
    c = sh(3, 4, 8, "DFF", {"Inst": "mirror", "Domain": "clk_s"})
    cons = [conn(i, Net="master_data_s", **cdata) for i in (50, 51, 52)]
    return doc([a, b, c, dot(10, 4, 5)] + cons,
               [Connect(50, "begin", 1, "q"), Connect(50, "end", 10, "c"),
                Connect(51, "begin", 10, "c"), Connect(51, "end", 2, "d"),
                Connect(52, "begin", 10, "c"), Connect(52, "end", 3, "d")])


# ---- spec / build ----
def test_spec_reads_qualified():
    d = base()
    d["nets"][0]["qualified"] = True
    s = SchemSpec.from_dict(d)
    assert s.nets[0].qualified is True
    assert SchemSpec.from_dict(base()).nets[0].qualified is False


def test_qualified_is_recorded_in_connector_data_and_keeps_the_role_colour():
    d = base()
    plain = kinds(ops_of(d), "connect")
    d["nets"][0]["qualified"] = True
    cons = kinds(ops_of(d), "connect")
    assert cons and {c["data"]["Qualified"] for c in cons} == {"1"}
    assert [c["cells"] for c in cons] == [c["cells"] for c in plain]          # line colour unchanged
    assert {c["data"]["Role"] for c in cons} == {c["data"]["Role"] for c in plain}
    assert all("Qualified" not in c["data"] for c in plain)


def test_spec_docstring_documents_qualified():
    import visiowork.schem.spec as spec
    assert "qualified?" in spec.__doc__


# ---- S006 ----
def test_s006_qualified_crossing_passes():
    assert S.s006(crossing(Qualified="1"), LintCtx()) == []
    assert S.s006(fanout_crossing(Qualified="1"), LintCtx()) == []


def test_s006_unqualified_crossing_still_fails():
    assert len(S.s006(crossing(), LintCtx())) == 1
    assert len(S.s006(crossing(Qualified="0"), LintCtx())) == 1
    assert len(S.s006(fanout_crossing(), LintCtx())) == 1


# ---- S018 (warn): qualified flag on a net that does not cross ----
def test_s018_qualified_net_that_crosses_is_clean():
    assert S.s018(crossing(Qualified="1"), LintCtx()) == []
    assert S.s018(fanout_crossing(Qualified="1"), LintCtx()) == []           # one leg crosses: the net crosses


def test_s018_qualified_net_that_does_not_cross_warns():
    vs = S.s018(crossing(sink_domain="clk_s", Qualified="1"), LintCtx())
    assert len(vs) == 1 and "data_s" in vs[0].message and 50 in vs[0].shape_ids


def test_s018_ignores_unqualified_nets():
    assert S.s018(crossing(sink_domain="clk_s"), LintCtx()) == []


def test_s018_registered_as_warn_and_audit_passes():
    rules = {r["id"]: r for r in runner.load_rules([RULES])}
    assert rules["S018"]["severity"] == "warn" and rules["S018"]["check"] == "visiowork.lint.schem_rules:s018"
    rep = runner.run(crossing(sink_domain="clk_s", Qualified="1"), [RULES], LintCtx())
    # S014 (info) only notes that these hand-made connectors carry no route geometry
    assert [v.rule for v in rep.violations if v.severity != "info"] == ["S018"] and rep.status == "PASS"
    rep = runner.run(crossing(Qualified="1"), [RULES], LintCtx())
    assert [v.rule for v in rep.violations if v.severity != "info"] == [] and rep.status == "PASS"
    rep = runner.run(crossing(), [RULES], LintCtx())
    assert [v.rule for v in rep.violations if v.severity != "info"] == ["S006"] and rep.status == "FAIL"
