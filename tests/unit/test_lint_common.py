import re
import json
import pathlib

import pytest

from visiowork.model import Document, Page, Shape, Connect, Container, load_model
from visiowork.ops import Ops
from visiowork.lint import runner
from visiowork.lint.runner import LintCtx, Violation, Report
from visiowork.lint import common

ROOT = pathlib.Path(__file__).parents[2]
RULES = str(ROOT / "skills" / "auditing-visio-figure" / "rules.common.yaml")


def sh(i, x=1.0, y=1.0, w=1.0, h=1.0, master="Gate", one_d=False, text="", name=None, hidden=False):
    return Shape(i, name or f"S{i}", master, text, {}, {}, (x, y), (w, h), one_d, 1, hidden)


def page(shapes, connects=(), containers=()):
    return Document("t.vsdx", [Page(1, "P", 10.0, 8.0, {s.id: s for s in shapes},
                                    list(connects), {c.id: c for c in containers})])


def ids(vs):
    return sorted(i for v in vs for i in v.shape_ids)


# ---- C001 ----
def test_c001_positive():
    d = page([sh(1), sh(2, x=5), sh(3, one_d=True, master=None)],
             [Connect(3, "begin", 1, "a"), Connect(3, "end", 2, None)])
    assert common.c001(d, LintCtx()) == []


def test_c001_negative():
    d = page([sh(1), sh(3, one_d=True, master=None), sh(4, one_d=True, master=None)],
             [Connect(3, "begin", 1, "a")])
    vs = common.c001(d, LintCtx())
    assert [(v.shape_ids[0], v.message.split()[2]) for v in vs] == [(3, "end"), (4, "begin"), (4, "end")]


# ---- C002 ----
def junction(i, master="junction", x=3.0, y=3.0, hidden=False):
    return sh(i, x=x, y=y, w=0.06, h=0.06, master=master, hidden=hidden)


def _net(n_lines, master="junction", hidden=False):
    shapes = [junction(10, master=master, hidden=hidden)] + [sh(20 + k, x=1 + 2 * k) for k in range(n_lines)]
    shapes += [sh(30 + k, one_d=True, master=None) for k in range(n_lines)]
    cons = [Connect(30 + k, "end", 10, "c") for k in range(n_lines)]
    cons += [Connect(30 + k, "begin", 20 + k) for k in range(n_lines)]
    return page(shapes, cons)


def test_c002_positive_real_branch():
    assert common.c002(_net(3), LintCtx()) == []


def test_c002_negative_two_line_junction():
    vs = common.c002(_net(2), LintCtx())
    assert ids(vs) == [10]
    assert "2" in vs[0].message


def test_c002_positive_visible_unmastered_dot_with_branch():
    assert common.c002(_net(3, master=None), LintCtx()) == []      # visible dot, real branch: legit


def test_c002_negative_hidden_managed_junction_with_branch():
    vs = common.c002(_net(3, hidden=True), LintCtx())
    assert ids(vs) == [10] and "hidden" in vs[0].message


def test_c002_negative_hidden_unmastered_dot():
    assert ids(common.c002(_net(3, master=None, hidden=True), LintCtx())) == [10]


def test_c002_negative_visible_two_line_unmastered_dot():
    assert ids(common.c002(_net(2, master=None), LintCtx())) == [10]


def test_model_hidden_backcompat():
    d = {"id": 1, "name": "a", "master": None, "text": "", "data": {}, "user": {}, "pin": [0, 0],
         "size": [1, 1], "one_d": False, "page": 1}
    assert Shape.from_dict(d).hidden is False
    assert Shape.from_dict({**d, "hidden": True}).to_dict()["hidden"] is True


def test_c002_ignores_normal_shapes():
    assert common.c002(page([sh(1), sh(2, x=5)]), LintCtx()) == []


# ---- C003 ----
def test_c003_positive():
    d = page([sh(1, w=6, h=6, master="Module"), sh(2, x=2, y=2)], [], [Container(1, "plain", [2])])
    assert common.c003(d, LintCtx()) == []


def test_c003_negative_with_fix():
    d = page([sh(1, x=3, y=3, w=6, h=6, master="Module"), sh(2, x=2, y=2), sh(3, x=9.5, y=7.5)],
             [], [Container(1, "plain", [])])
    vs = common.c003(d, LintCtx())
    assert ids(vs) == [2, 3]
    f = {v.shape_ids[0]: v.fix for v in vs}
    assert f[2].ops == [{"kind": "container_add", "ref": "r1", "container": 1, "shape": 2}]
    assert f[3] is None                                     # outside every container: nothing to infer


def test_c003_ignores_connectors_and_containers_and_unmastered():
    d = page([sh(1, w=6, h=6, master="Module"), sh(2, one_d=True, master=None), sh(3, master=None, x=9, y=7)],
             [], [Container(1, "plain", [])])
    assert common.c003(d, LintCtx()) == []


# ---- C004 ----
def test_c004_positive_touching_and_nested_container():
    d = page([sh(1, x=1, y=1), sh(2, x=2, y=1), sh(3, x=5, y=5, w=6, h=6, master="Module"), sh(4, x=5, y=5)],
             [], [Container(3, "plain", [4])])
    assert common.c004(d, LintCtx()) == []


def test_c004_negative():
    d = page([sh(1, x=1, y=1), sh(2, x=1.5, y=1.2), sh(3, x=6)])
    vs = common.c004(d, LintCtx())
    assert len(vs) == 1 and sorted(vs[0].shape_ids) == [1, 2]


# ---- C005 ----
def test_c005_positive():
    assert common.c005(page([sh(1, x=0.5, y=0.5)]), LintCtx()) == []


def test_c005_negative():
    vs = common.c005(page([sh(1, x=0.2, y=1), sh(2, x=5, y=8.2), sh(3, x=5, y=4)]), LintCtx())
    assert ids(vs) == [1, 2]


# ---- C006 ----
def test_c006_positive():
    d = page([sh(1), sh(3, one_d=True, master=None)], [Connect(3, "begin", 1, "in1")])
    assert common.c006(d, LintCtx()) == []


def test_c006_negative():
    c = Connect(3, "begin", 1, "in5", to_cp_noshow=True)
    vs = common.c006(page([sh(1), sh(3, one_d=True, master=None)], [c]), LintCtx())
    assert ids(vs) == [1, 3]
    assert "in5" in vs[0].message


# ---- runner ----
def _clean():
    return page([sh(1, x=3, y=3, w=4, h=4, master="Module"), sh(2, x=2, y=2)], [], [Container(1, "plain", [2])])



def test_rules_yaml_loads_and_resolves():
    rules = runner.load_rules([RULES])
    assert [r["id"] for r in rules] == ["C001", "C002", "C003", "C004", "C005", "C006", "C007"]
    for r in rules:
        assert r["severity"] in ("error", "warn") and r["applies"] == "any"
        assert callable(runner.resolve(r["check"]))
    assert {r["id"] for r in rules if r["auto_fixable"]} == {"C003"}


def test_runner_report_fail_and_yaml():
    d = _net(2)
    rep = runner.run(d, [RULES], LintCtx(), fix=False)
    assert rep.status == "FAIL"
    assert [v.rule for v in rep.violations if v.rule == "C002"]
    import yaml
    y = yaml.safe_load(rep.to_yaml())
    assert y["status"] == "FAIL" and y["violations"][0]["rule"]
    assert {"rule", "severity", "shape_ids", "message"} <= set(y["violations"][0])


def test_runner_pass_when_clean_and_warn_does_not_fail(tmp_path):
    d = _clean()
    assert runner.run(d, [RULES], LintCtx(), fix=False).status == "PASS"
    f = tmp_path / "r.yaml"
    f.write_text("- {id: W1, severity: warn, check: 'visiowork.lint.common:c005', applies: any, "
                 "auto_fixable: false, message: m}\n")
    d2 = page([sh(1, x=0.1)])
    rep = runner.run(d2, [str(f)], LintCtx(), fix=False)
    assert rep.status == "PASS" and rep.violations[0].severity == "warn" and rep.violations[0].rule == "W1"


def test_runner_applies_filter(tmp_path):
    f = tmp_path / "r.yaml"
    f.write_text("- {id: S1, severity: error, check: 'visiowork.lint.common:c005', applies: waveform, "
                 "auto_fixable: false, message: m}\n")
    d = page([sh(1, x=0.1)])
    assert runner.run(d, [str(f)], LintCtx(kind="schematic"), fix=False).violations == []
    assert len(runner.run(d, [str(f)], LintCtx(kind="waveform"), fix=False).violations) == 1


def test_runner_fix_applies_ops_never_saves(monkeypatch):
    calls = []
    monkeypatch.setattr("visiowork.com.apply", lambda path, ops, page=1: calls.append((path, ops, page)) or {})
    d = page([sh(1, x=3, y=3, w=6, h=6, master="Module"), sh(2, x=2, y=2), sh(3, x=4, y=4)],
             [], [Container(1, "plain", [])])
    rep = runner.run(d, [RULES], LintCtx(), fix=True)
    assert len(calls) == 1 and calls[0][0] == "t.vsdx" and calls[0][2] == 1
    ops = calls[0][1].ops
    assert [o["kind"] for o in ops] == ["container_add", "container_add"]
    assert [o["ref"] for o in ops] == ["r1", "r2"]
    assert rep.fixes_applied == 2
    # no fix requested -> nothing applied
    calls.clear()
    runner.run(d, [RULES], LintCtx(), fix=False)
    assert calls == []


def test_report_fail_with_error_even_if_fixed(monkeypatch):
    monkeypatch.setattr("visiowork.com.apply", lambda *a, **k: {})
    d = page([sh(1, x=3, y=3, w=6, h=6, master="Module"), sh(2, x=2, y=2)], [], [Container(1, "plain", [])])
    assert runner.run(d, [RULES], LintCtx(), fix=True).status == "FAIL"   # status reflects what was found


# ---- synthetic fixture (drawn and read back by visiowork: tests/fixtures/model/make_synthetic_defects.py) ----
def test_synthetic_dot_defects_detected():
    doc = load_model(str(ROOT / "tests" / "fixtures" / "model" / "synthetic_defects.json"))
    vs = common.c002(doc, LintCtx())
    # 3 hidden dots: 2 splice two lines each, 1 orphan (no line); the 4th dot is VISIBLE and joins 3 lines (a legit branch)
    assert len(vs) == 3
    pg = doc.pages[0]
    assert all(pg.shapes[i].hidden for v in vs for i in v.shape_ids)
    assert sorted(re.search(r"hidden \((\d+) line", v.message)[1] for v in vs) == ["0", "2", "2"]
    assert sum(1 for s in pg.shapes.values() if not s.one_d and s.size[0] < 0.2 and not s.hidden) == 1
    assert runner.run(doc, [RULES], LintCtx(), fix=False).status == "FAIL"


# ---- audit CLI ----
def test_audit_cli(monkeypatch, tmp_path):
    from visiowork import audit
    monkeypatch.setattr("visiowork.com.read", lambda p: _net(2))
    out = tmp_path / "rep.yaml"
    rc = audit.main(["--doc", "C:\\x\\a.vsdx", "--rules", RULES, "--report", str(out)])
    assert rc == 1 and "FAIL" in out.read_text()
    monkeypatch.setattr("visiowork.com.read", lambda p: _clean())
    assert audit.main(["--doc", "a", "--rules", RULES, "--report", str(out)]) == 0


def test_info_severity_never_affects_status(tmp_path):
    f = tmp_path / "r.yaml"
    f.write_text("- {id: I1, severity: info, check: 'visiowork.lint.common:c005', applies: any, "
                 "auto_fixable: false, message: m}\n")
    d = page([sh(1, x=11.0)])
    rep = runner.run(d, [str(f)], LintCtx(), fix=False)
    assert rep.violations[0].severity == "info" and rep.status == "PASS"
    assert rep.to_dict()["infos"] == 1 and rep.to_dict()["errors"] == 0


# ---- C007: label wider than its shape ----
def test_c007_flags_clipped_port_label_only():
    long_ = sh(1, master="PortIn", w=0.7, text="long_signal_x_s")
    ok = sh(2, x=3, master="PortIn", w=1.5, text="long_signal_x_s")
    short = sh(3, x=5, master="PortOut", w=0.7, text="clk")
    other = sh(4, x=7, master="DFF", w=0.7, text="a_very_long_instance_label")      # labels beside a body are not checked
    vs = common.c007(page([long_, ok, short, other]), LintCtx())
    assert ids(vs) == [1] and vs[0].severity == "warn"


# ---- "free" pages (plain shapes only, spec 5.6) ----
def _two_pages():
    plain = Page(2, "state", 10.0, 8.0, {1: sh(1, master=None, text="00"), 2: sh(2, x=0.1, master=None, text="10"),
                                         3: sh(3, x=5, master="Dynamic connector", one_d=True)}, [Connect(3, "begin", 1, None)], {})
    drawn = Page(1, "fig", 10.0, 8.0, {1: sh(1, x=3, y=3, w=4, h=4, master="Module"), 2: sh(2, x=2, y=2)}, [], {1: Container(1, "plain", [2])})
    return Document("t.vsdx", [drawn, plain])


def test_free_page_gets_only_glue_overlap_offpage_rules():
    d = _two_pages()
    assert runner.is_free(d.pages[1]) and not runner.is_free(d.pages[0])
    rep = runner.run(d, [RULES], LintCtx())
    by_page = {(v.rule, v.page) for v in rep.violations}
    assert ("C001", 2) in by_page                     # unglued connector on the free page is still reported
    assert not any(v.rule == "C003" and v.page == 2 for v in rep.violations)      # membership does not apply to plain shapes
    assert not any(v.page == 1 for v in rep.violations)


def test_free_page_still_checked_for_c005():
    d = _two_pages()
    d.pages[1].shapes[1].pin = (20.0, 1.0)
    rep = runner.run(d, [RULES], LintCtx())
    assert ("C005", 2) in {(v.rule, v.page) for v in rep.violations}


def test_text_shapes_are_not_components():
    """Page title / module notes (master Text) are plain text: not subject to the container / overlap rules."""
    from visiowork.lint import common
    t = sh(7, 3.0, 3.0, master="Text")
    t.text = "title"
    p = Page(1, "P", 20.0, 20.0, {7: t}, [], {})
    assert common._components(p) == []


def test_wave_group_header_is_not_a_component():
    """A WaveHeader (group label + separator, spans the lanes it names) is an annotation like Text: no container / overlap rules."""
    from visiowork.lint import common
    h = sh(8, 3.0, 3.0, master="WaveHeader")
    p = Page(1, "P", 20.0, 20.0, {8: h}, [], {})
    assert common._components(p) == []
