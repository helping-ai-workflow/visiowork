import pathlib

import pytest

from visiowork.lint import runner, schem_rules as S
from visiowork.lint.runner import LintCtx
from visiowork.model import Connect, Container, Document, Page, Shape
from visiowork.rtl.yosys import ModInfo, RtlInfo

ROOT = pathlib.Path(__file__).parents[2]
RULES = str(ROOT / "skills" / "drawing-logic-schematic" / "rules.yaml")


def sh(i, x, y, master="AND2", data=None, w=1.0, h=0.6, one_d=False, text=""):
    return Shape(i, f"S{i}", master, text, dict(data or {}), {}, (x, y), (w, h), one_d, 1)


def dot(i, x, y):
    return sh(i, x, y, "junction", w=0.06, h=0.06)


def conn(i, **data):
    return sh(i, 0, 0, None, data, one_d=True)


def doc(shapes, connects=(), containers=()):
    return Document("t.vsdx", [Page(1, "P", 20.0, 20.0, {s.id: s for s in shapes}, list(connects),
                                    {c.id: c for c in containers})])


def dotnet(sinks, driver=(1.0, 5.0), at=(3.0, 5.0), primary_idx=0):
    """driver -> dot -> sinks (list of (x, y)); returns doc and the dot id (10)."""
    shapes = [sh(1, *driver, data={"Inst": "drv"}), dot(10, *at)]
    cons = [conn(50, Net="n", Primary="s0.in1")]
    cs = [Connect(50, "begin", 1, "out"), Connect(50, "end", 10, "c")]
    for k, (x, y) in enumerate(sinks):
        shapes.append(sh(20 + k, x, y, data={"Inst": f"s{k}"}))
        cons.append(conn(60 + k, Net="n", Primary="s0.in1"))
        cs += [Connect(60 + k, "begin", 10, "c"), Connect(60 + k, "end", 20 + k, "in1")]
    return doc(shapes + cons, cs), 10


def run(rule, d, rtl=None):
    return getattr(S, rule)(d, LintCtx(rtl=rtl))


# ---- S001 ----
def test_s001_positive():
    d, _ = dotnet([(5, 5), (5, 7)])
    assert S.s001(d, LintCtx()) == []


def test_s001_negative():
    d, i = dotnet([(5, 5)])
    assert [v.shape_ids for v in S.s001(d, LintCtx())] == [[i]]


# ---- S002 (warn): dot off the straight driver -> Primary line ----
def test_s002_positive():
    d, _ = dotnet([(5, 5), (3, 7)])          # primary s0 straight to the right, branch goes up
    assert S.s002(d, LintCtx()) == []


def test_s002_negative():
    d, i = dotnet([(3, 3), (5, 5)])          # primary s0 leaves downwards: the main path turns at the dot
    assert [v.shape_ids for v in S.s002(d, LintCtx())] == [[i]]


def test_s002_vertical_entry_primary_exempt():
    # primary sink s0 is entered at its bottom async-clear pin: the main path cannot be a horizontal line
    for master, data, cp, flagged in [("DFF-CLR", {"Inst": "s0", "Reset": "ACLR"}, "clr", False),
                                      ("DFF-CLR", {"Inst": "s0", "Reset": "SYNC"}, "clr", True),   # SRST = left pin
                                      ("DFF", {"Inst": "s0"}, "set", False),
                                      ("DFF", {"Inst": "s0"}, "d", True)]:
        d, i = dotnet([(3, 3), (5, 5)])
        s0 = d.pages[0].shapes[20]
        s0.master, s0.data = master, data
        for c in d.pages[0].connects:
            if c.connector_id == 60 and c.end == "end":
                c.to_cp = cp
        assert bool(S.s002(d, LintCtx())) is flagged, (master, data, cp)


# ---- S003 corner ----
def test_s003_positive():
    d, _ = dotnet([(5, 5), (3, 7)])
    assert S.s003(d, LintCtx()) == []


def test_s003_negative():
    d, i = dotnet([(3, 7), (3, 3)], driver=(1, 5), at=(3, 5))   # left in, up, down: has the up/down pair -> T
    assert S.s003(d, LintCtx()) == []
    d, i = dotnet([(3, 7)], driver=(1, 5), at=(3, 5))            # left + up only: a corner
    assert [v.shape_ids for v in S.s003(d, LintCtx())] == [[i]]


# ---- S004 four-way ----
def test_s004_positive():
    d, _ = dotnet([(5, 5), (3, 7)])
    assert S.s004(d, LintCtx()) == []


def test_s004_negative():
    d, i = dotnet([(5, 5), (3, 7), (3, 3)])
    assert [v.shape_ids for v in S.s004(d, LintCtx())] == [[i]]


# ---- S005 / S006 ----
def sync(i, x=5.0, y=5.0, domain="clk_d", **data):
    return sh(i, x, y, "SYNC2", {"Inst": "u_sync", "Stages": "2", "ResetValue": "0", "Domain": domain, **data})


def test_s005_positive():
    d = doc([sync(1), sh(2, 1, 5, "PortIn", {"Port": "rst"}), conn(50)],
            [Connect(50, "begin", 2, "p"), Connect(50, "end", 1, "rst")])
    assert S.s005(d, LintCtx()) == []


@pytest.mark.parametrize("cp", ["rst2", "stage2_rst", "clr", "stage1"])
def test_s005_negative(cp):
    d = doc([sync(1), sh(2, 1, 5, "PortIn", {"Port": "rst"}), conn(50)],
            [Connect(50, "begin", 2, "p"), Connect(50, "end", 1, cp)])
    assert [v.shape_ids for v in S.s005(d, LintCtx())] == [[1]]


def _cross(sink_master, sink_domain, cp):
    a = sh(1, 1, 5, "DFF", {"Inst": "a", "Domain": "clk_a"})
    b = sh(2, 5, 5, sink_master, {"Inst": "b", "Domain": sink_domain})
    return doc([a, b, conn(50, Net="x")], [Connect(50, "begin", 1, "q"), Connect(50, "end", 2, cp)])


def test_s006_positive():
    assert S.s006(_cross("SYNC2", "clk_b", "d"), LintCtx()) == []          # enters a sync cell
    assert S.s006(_cross("DFF", "clk_a", "d"), LintCtx()) == []            # same domain


def test_s006_negative():
    vs = S.s006(_cross("DFF", "clk_b", "d"), LintCtx())
    assert [v.shape_ids for v in vs] == [[50, 1, 2]] or sorted(vs[0].shape_ids) == [1, 2, 50]


def _port_cross(sink_master, sink_domain, cp, port_domain="clk_s"):
    a = sh(1, 1, 5, "PortIn", {"Port": "line_in", "Domain": port_domain} if port_domain else {"Port": "line_in"})
    b = sh(2, 5, 5, sink_master, {"Inst": "b", "Domain": sink_domain})
    return doc([a, b, conn(50, Net="x")], [Connect(50, "begin", 1, "p"), Connect(50, "end", 2, cp)])


def test_s006_tagged_port_is_a_domain_source():
    assert S.s006(_port_cross("SYNC2", "clk_d", "d"), LintCtx()) == []          # port(clk_s) -> sync cell
    vs = S.s006(_port_cross("DFF", "clk_d", "d"), LintCtx())                   # port(clk_s) -> loose DFF(clk_d)
    assert len(vs) == 1 and "clk_s" in vs[0].message
    assert S.s006(_port_cross("DFF", "clk_d", "d", port_domain=None), LintCtx()) == []   # untagged port: unknown, not a crossing


def test_s006_through_dot_and_rail_skipped():
    a = sh(1, 1, 5, "DFF", {"Inst": "a", "Domain": "clk_a"})
    b = sh(2, 7, 5, "DFF", {"Inst": "b", "Domain": "clk_b"})
    rail = sh(3, 4, 8, "rail", {"Net": "clk"})
    d = doc([a, b, dot(10, 4, 5), conn(50), conn(51), conn(52)],
            [Connect(50, "begin", 1, "q"), Connect(50, "end", 10, "c"),
             Connect(51, "begin", 10, "c"), Connect(51, "end", 2, "d")])
    assert len(S.s006(d, LintCtx())) == 1
    d2 = doc([a, b, rail, conn(50)], [Connect(50, "begin", 3, "t1"), Connect(50, "end", 2, "d")])
    assert S.s006(d2, LintCtx()) == []


# ---- discrete-FF synchronizer chain (SyncStage, reference style) ----
def _chain_doc(n, head_domain="clk_d", reset=None, inst0="line_sync1", cross=True):
    """port(clk_s) -> FF(SyncStage=1) -> ... -> FF(SyncStage=n); n=0: the port feeds a plain DFF."""
    shapes = [sh(1, 1, 5, "PortIn", {"Port": "line_in", "Domain": "clk_s"})]
    cons, cs, prev = [], [], (1, "p")
    for k in range(1, n + 1):
        data = {"Inst": inst0 if k == 1 else f"line_sync{k}", "Domain": head_domain, "SyncStage": str(k)}
        if reset:
            data["Reset"] = reset
        shapes.append(sh(10 + k, 3 + 2 * k, 5, "DFF", data))
        cons.append(conn(50 + k, Net=f"n{k}"))
        cs += [Connect(50 + k, "begin", *prev), Connect(50 + k, "end", 10 + k, "d")]
        prev = (10 + k, "q")
    if n == 0:
        shapes.append(sh(11, 5, 5, "DFF", {"Inst": "stage_d", "Domain": head_domain}))
        cons.append(conn(51, Net="n"))
        cs.append(Connect(51, "begin", 1, "p"))
        cs.append(Connect(51, "end", 11, "d"))
    return doc(shapes + cons, cs)


def test_s006_discrete_sync_chain_ok():
    assert S.s006(_chain_doc(2), LintCtx()) == []
    assert S.s006(_chain_doc(3), LintCtx()) == []


def test_s006_single_stage_chain_fails():
    vs = S.s006(_chain_doc(1), LintCtx())
    assert len(vs) == 1 and "clk_s" in vs[0].message
    assert len(S.s006(_chain_doc(0), LintCtx())) == 1


def test_s006_stage1_without_stage2_fails():
    d = _chain_doc(2)
    d.pages[0].shapes[12].data["SyncStage"] = "0"            # stage 2 is no longer a sync stage
    assert len(S.s006(d, LintCtx())) == 1
    d = _chain_doc(2)
    d.pages[0].connects[:] = [c for c in d.pages[0].connects if c.connector_id != 52]    # Q->D link missing
    assert len(S.s006(d, LintCtx())) == 1


def test_s006_chain_through_dot_ok():
    d = _chain_doc(2)
    p = d.pages[0]
    p.shapes[30] = dot(30, 5, 5)
    p.connects[:] = [c for c in p.connects if c.connector_id != 52] + [
        Connect(52, "begin", 11, "q"), Connect(52, "end", 30, "c"),
        Connect(53, "begin", 30, "c"), Connect(53, "end", 12, "d")]
    p.shapes[53] = conn(53, Net="n2")
    assert S.s006(d, LintCtx()) == []


@pytest.mark.parametrize("cp", ["en", "clr", "set", "clk", "qn"])
def test_s006_head_ff_non_d_pin_fails(cp):
    d = _chain_doc(2)
    for c in d.pages[0].connects:
        if c.connector_id == 51 and c.end == "end":
            c.to_cp = cp
    assert len(S.s006(d, LintCtx())) == 1


@pytest.mark.parametrize("cp", ["clk", "rst", "q"])
def test_s006_sync_cell_non_d_pin_fails(cp):
    assert len(S.s006(_port_cross("SYNC2", "clk_d", cp), LintCtx())) == 1


def test_s008_enclosing_module_fallback_needs_exactly_one_chain():
    d = _chain_in_module(2)
    p = d.pages[0]
    p.shapes[20] = sh(20, 9, 9, "DFF", {"Inst": "other", "SyncStage": "1"})
    p.containers[100].members.append(20)
    assert S.s008(d, LintCtx(rtl=_chain_rtl(SYNC_STAGE=3))) == []     # two chains: ambiguous, skipped


def _chain_rtl(**params):
    return RtlInfo({"top.u_s": ModInfo("m", params=params)})


def _chain_in_module(n, reset=None):
    d = _chain_doc(n, reset=reset)
    p = d.pages[0]
    p.shapes[100] = sh(100, 5, 5, "Module", {"Inst": "u_s"}, w=8, h=8)
    p.containers[100] = Container(100, "plain", [s for s in p.shapes if s != 100])
    return d


@pytest.mark.parametrize("pname", ["SYNC_STAGE", "f_sync_type", "STAGES"])
def test_s008_chain_length_vs_rtl_stages(pname):
    assert S.s008(_chain_in_module(2), LintCtx(rtl=_chain_rtl(**{pname: 2}))) == []
    vs = S.s008(_chain_in_module(2), LintCtx(rtl=_chain_rtl(**{pname: 3})))
    assert len(vs) == 1 and "chain" in vs[0].message and "2" in vs[0].message and "3" in vs[0].message


def test_s008_chain_head_inst_maps_to_rtl_module():
    r = RtlInfo({"top.line_sync1": ModInfo("sync", params={"SYNC_STAGE": 3})})
    assert len(S.s008(_chain_doc(2), LintCtx(rtl=r))) == 1
    assert S.s008(_chain_doc(3), LintCtx(rtl=r)) == []


def test_s008_chain_reset_kind_vs_rtl_reset_value():
    ok = _chain_rtl(SYNC_STAGE=2, RESET_VALUE=1)
    assert S.s008(_chain_in_module(2, reset="ASET"), LintCtx(rtl=ok)) == []
    assert len(S.s008(_chain_in_module(2, reset="ACLR"), LintCtx(rtl=ok))) == 2     # each stage reported
    assert S.s008(_chain_in_module(2), LintCtx(rtl=ok)) == []                       # no async reset drawn: not judged


def test_s005_does_not_apply_to_discrete_chain_ff():
    d = _chain_doc(2)
    d.pages[0].connects.append(Connect(99, "end", 12, "clr"))
    assert S.s005(d, LintCtx()) == []


# ---- RTL-backed rules ----
def mod_doc(ports, omit="", inst="u_s", extra=()):
    """Module container 100 with Port shapes; ports = [(name, dir)]."""
    shapes = [sh(100, 5, 5, "Module", {"Inst": inst, "Omit": omit}, w=8, h=8)]
    members = []
    for k, (n, dr) in enumerate(ports):
        shapes.append(sh(101 + k, 2, 3 + k, {"in": "PortIn", "out": "PortOut", "inout": "PortInOut"}[dr],
                         {"port": n, "Dir": dr, "NC": "0"}, w=0.7, h=0.2))
        members.append(101 + k)
    shapes += list(extra)
    members += [s.id for s in extra]
    return doc(shapes, containers=[Container(100, "plain", members)])


def rtl(ports=None, params=None, nets=None, path="top.u_s", module="m"):
    nets = set(nets or []) | set((ports or {}))
    return RtlInfo({"top": ModInfo("top"), path: ModInfo(module, dict(ports or {}), dict(params or {}), nets)})


def test_s007_positive():
    d = mod_doc([("clk", "in"), ("q", "out")])
    assert S.s007(d, LintCtx(rtl=rtl({"clk": "input", "q": "output"}))) == []


def test_s007_negative():
    d = mod_doc([("clk", "in"), ("q", "in"), ("zz", "out")])
    vs = S.s007(d, LintCtx(rtl=rtl({"clk": "input", "q": "output", "rst_n": "input"})))
    msgs = " ".join(v.message for v in vs)
    assert "rst_n" in msgs and "zz" in msgs and "q" in msgs and len(vs) == 3


def test_s007_omit_counts():
    r = rtl({"clk": "input", "q": "output", "rst_n": "input"})
    d = mod_doc([("clk", "in"), ("q", "out")], omit="rst_n")
    assert S.s007(d, LintCtx(rtl=r)) == []
    d = mod_doc([("clk", "in"), ("q", "out")], omit="rst_n, ghost")
    vs = S.s007(d, LintCtx(rtl=r))
    assert len(vs) == 1 and "ghost" in vs[0].message


def test_s007_no_rtl_or_unmapped_skips():
    assert S.s007(mod_doc([("clk", "in")]), LintCtx()) == []
    assert S.s007(mod_doc([("clk", "in")], inst="other"), LintCtx(rtl=rtl({"a": "input"}))) == []


def test_s007_paramod_module_ok():
    d = mod_doc([("a", "in")])
    assert S.s007(d, LintCtx(rtl=rtl({"a": "input"}, module="$paramod\\m\\W=s32'00000000000000000000000000001000"))) == []


def _sync_doc(stages="2", rv="0"):
    s = sync(1, Stages=stages, ResetValue=rv)
    s.data["Inst"] = "u_sync"
    return mod_doc([], extra=[s])


def test_s008_positive():
    r = RtlInfo({"top.u_s": ModInfo("m"), "top.u_s.u_sync": ModInfo("sync", params={"STAGES": 2, "RESET_VALUE": 0})})
    assert S.s008(_sync_doc(), LintCtx(rtl=r)) == []


def test_s008_negative():
    r = RtlInfo({"top.u_s": ModInfo("m"), "top.u_s.u_sync": ModInfo("sync", params={"STAGES": 3, "RESET_VALUE": 1})})
    vs = S.s008(_sync_doc(), LintCtx(rtl=r))
    assert len(vs) == 2 and all(v.shape_ids == [1] for v in vs)


def test_s008_missing_param_skips():
    r = RtlInfo({"top.u_s": ModInfo("m"), "top.u_s.u_sync": ModInfo("sync", params={"X": 1})})
    assert S.s008(_sync_doc(), LintCtx(rtl=r)) == []


OPEN_ALL = {"Open": '{"in1": "not part of this test", "in2": "not part of this test", "out": "not part of this test"}'}


def _net_doc(net):
    return mod_doc([], extra=[sh(1, 3, 3), sh(2, 6, 3), conn(50, Net=net)]).__class__ and doc(
        [sh(100, 5, 5, "Module", {"Inst": "u_s"}, w=8, h=8), sh(1, 3, 3, data=OPEN_ALL), sh(2, 6, 3, data=OPEN_ALL), conn(50, Net=net)],
        [Connect(50, "begin", 1, "q"), Connect(50, "end", 2, "d")], [Container(100, "plain", [1, 2])])


def test_s009_positive():
    assert S.s009(_net_doc("sig"), LintCtx(rtl=rtl(nets={"sig"}))) == []
    assert S.s009(_net_doc("bus[3]"), LintCtx(rtl=rtl(nets={"bus"}))) == []


def test_s009_negative():
    vs = S.s009(_net_doc("old_name"), LintCtx(rtl=rtl(nets={"sig"})))
    assert len(vs) == 1 and "old_name" in vs[0].message


def test_stale_names_warn():
    """Review Focus 5: renamed RTL -> stale diagram names are reported as warnings (S009 here, W006 in test_lint_wave)."""
    rep = runner.run(_net_doc("old_name"), [RULES], LintCtx(rtl=rtl(nets={"sig"})), fix=False)
    s9 = [v for v in rep.violations if v.rule == "S009"]
    assert s9 and all(v.severity == "warn" for v in s9) and rep.status == "PASS"


def test_rules_yaml_loads_and_gated_on_rtl():
    rules = runner.load_rules([RULES])
    assert [r["id"] for r in rules] == [f"S00{i}" for i in range(1, 10)] + ["S010", "S011", "S012", "S013", "S014", "S015", "S016", "S017", "S018", "S019", "S020", "S021", "S022", "S023", "S024"]
    assert all(r["applies"] == "schematic" and callable(runner.resolve(r["check"])) for r in rules)
    sev = {r["id"]: r["severity"] for r in rules}
    assert sev["S002"] == "warn" and sev["S009"] == "warn" and sev["S010"] == "warn" and sev["S001"] == "error" and sev["S019"] == "error"
    d = mod_doc([("clk", "in")])
    assert runner.run(d, [RULES], LintCtx()).violations == []        # S007-S009 need ctx.rtl


@pytest.mark.parametrize("pname", ["SYNC_STAGE", "SYNC_STAGES", "f_sync_type"])
def test_s008_knows_the_common_sync_parameter_names(pname):
    """real RTL names the stage count SYNC_STAGE / SYNC_STAGES / f_sync_type; S008 used to skip them silently."""
    ok = RtlInfo({"top.u_s": ModInfo("m"), "top.u_s.u_sync": ModInfo("sync", params={pname: 2, "RESET_VALUE": 0})})
    bad = RtlInfo({"top.u_s": ModInfo("m"), "top.u_s.u_sync": ModInfo("sync", params={pname: 3, "RESET_VALUE": 0})})
    assert S.s008(_sync_doc(), LintCtx(rtl=ok)) == []
    vs = S.s008(_sync_doc(), LintCtx(rtl=bad))
    assert len(vs) == 1 and "Stages" in vs[0].message


# ---- S010 (warn): crooked data main path ----
def _dn(dy, role="data", dot_net=False):
    """driver pin at y=5, primary sink pin at y=5+dy; direct connector or driver -> dot -> sink."""
    a = sh(1, 1, 5, "DFF", {"Inst": "a"})
    b = sh(2, 7, 5 + dy, "DFF", {"Inst": "b"})
    if not dot_net:
        c = conn(50, Net="n", Primary="b.d", Role=role)
        cs = [Connect(50, "begin", 1, "q", x=2.0, y=5.0), Connect(50, "end", 2, "d", x=6.0, y=5.0 + dy)]
        return doc([a, b, c], cs)
    c1, c2, c3 = (conn(50, Net="n", Primary="b.d", Role=role), conn(51, Net="n", Primary="b.d", Role=role),
                  conn(52, Net="n", Primary="b.d", Role=role))
    e = sh(3, 7, 9, "DFF", {"Inst": "e"})
    cs = [Connect(50, "begin", 1, "q", x=2.0, y=5.0), Connect(50, "end", 10, "c", x=4.0, y=5.0),
          Connect(51, "begin", 10, "c", x=4.0, y=5.0), Connect(51, "end", 2, "d", x=6.0, y=5.0 + dy),
          Connect(52, "begin", 10, "c", x=4.0, y=5.0), Connect(52, "end", 3, "d", x=6.0, y=9.0)]
    return doc([a, b, e, dot(10, 4, 5), c1, c2, c3], cs)


@pytest.mark.parametrize("dot_net", [False, True])
def test_s010_crooked_data_path_warns(dot_net):
    vs = S.s010(_dn(0.3, dot_net=dot_net), LintCtx())
    assert len(vs) == 1 and "n" in vs[0].message
    assert S.s010(_dn(0.004, dot_net=dot_net), LintCtx()) == []         # float noise: straight
    assert S.s010(_dn(0.0, dot_net=dot_net), LintCtx()) == []


@pytest.mark.parametrize("dy", [0.04, 0.1, 0.19])
def test_s010_small_jog_warns(dy):
    """a small jog (0 < |dy| < 0.2 in) on a data path is shown as a visible wiggle, so it warns too."""
    assert len(S.s010(_dn(dy), LintCtx())) == 1
    assert len(S.s010(_dn(-dy), LintCtx())) == 1


@pytest.mark.parametrize("role", ["reset", "clock", "enable", ""])
def test_s010_only_checks_data_and_cdc(role):
    assert S.s010(_dn(0.3, role=role), LintCtx()) == []
    assert len(S.s010(_dn(0.3, role="cdc"), LintCtx())) == 1


def test_s010_registered_warn_in_rules_file():
    rs = {r["id"]: r for r in runner.load_rules([RULES])}
    assert rs["S010"]["severity"] == "warn"


# ---- S011 (warn): rail tap / dot X differs from the X of the vertical-entry pin it feeds ----
def _vx(dx, master="DFF-SET", cp="set", via="dot", data=None, rev=False):
    """tap/dot at x=5+dx feeding pin `cp` of a flip-flop whose pin is at x=5, y=4 (tap at y=6)."""
    ff = sh(1, 5.0, 4.0, master, {"Inst": "f", **(data or {})})
    mid = sh(2, 5.0 + dx, 6.0, "rail" if via == "rail" else "junction", w=3.2 if via == "rail" else 0.06, h=0.16 if via == "rail" else 0.06)
    c = conn(50, Net="n")
    cs = [Connect(50, "begin", 2, "t3", x=5.0 + dx, y=6.0), Connect(50, "end", 1, cp, x=5.0, y=4.0)]
    if rev:                                                                            # the builder draws pin -> rail
        cs = [Connect(50, "begin", 1, cp, x=5.0, y=4.0), Connect(50, "end", 2, "t3", x=5.0 + dx, y=6.0)]
    return doc([ff, mid, c], cs)


@pytest.mark.parametrize("via", ["dot"])
def test_s011_tap_off_pin_x_warns(via):
    vs = S.s011(_vx(0.2, via=via), LintCtx())
    assert len(vs) == 1 and "n" in vs[0].message
    assert len(S.s011(_vx(-0.05, via=via), LintCtx())) == 1


@pytest.mark.parametrize("via", ["dot"])
def test_s011_aligned_tap_is_clean(via):
    assert S.s011(_vx(0.0, via=via), LintCtx()) == []
    assert S.s011(_vx(0.005, via=via), LintCtx()) == []


@pytest.mark.parametrize("via", ["dot"])
def test_s011_connector_drawn_from_the_pin(via):
    assert len(S.s011(_vx(0.2, via=via, rev=True), LintCtx())) == 1
    assert S.s011(_vx(0.0, via=via, rev=True), LintCtx()) == []


def test_s011_only_vertical_entry_pins():
    assert S.s011(_vx(0.3, cp="d"), LintCtx()) == []                                   # side pin: no X relation
    assert S.s011(_vx(0.3, master="DFF-CLR", cp="clr", data={"Reset": "SYNC"}), LintCtx()) == []
    assert len(S.s011(_vx(0.3, master="DFF-CLR", cp="clr"), LintCtx())) == 1           # async clr is entered from below


def test_s011_registered_warn_in_rules_file():
    rs = {r["id"]: r for r in runner.load_rules([RULES])}
    assert rs["S011"]["severity"] == "warn" and callable(runner.resolve(rs["S011"]["check"]))


# ---- S010 skips nets with an explicit lane / AllowJog ----
def test_s010_allow_jog_and_lane_exempt():
    for key in ("AllowJog", "Lane"):
        d = _dn(0.3)
        d.pages[0].shapes[50].data[key] = "1"
        assert S.s010(d, LintCtx()) == [], key


# ---- S002: no straight main line when the main sink is on another row than the trunk ----
def test_s002_main_sink_on_another_row_is_exempt():
    d, i = dotnet([(3, 3), (5, 5)])          # primary s0 leaves downwards (S002 positive above) ...
    for c in d.pages[0].connects:
        if c.connector_id == 60 and c.end == "end":
            c.x, c.y = 3.0, 3.0               # ... and its pin is on another row than the dot: no straight main exists
    assert S.s002(d, LintCtx()) == []


# ---- S011: the trunk's own end (Primary sink) is an L, not a branch drop ----
def test_s011_trunk_end_into_primary_is_exempt():
    d = _vx(0.3)
    d.pages[0].shapes[50].data["Primary"] = "f.set"
    assert S.s011(d, LintCtx()) == []


# ---- S012 / S013 / S014: dynamic connectors, orthogonal routes ----
def routed(verts, dynamic=True, net="n"):
    c = conn(50, Net=net)
    c.verts, c.dynamic = verts, dynamic
    return doc([c], [])


def test_s012_orthogonal_and_no_snake():
    assert S.s012(routed([(1, 1), (3, 1), (3, 4), (5, 4)]), LintCtx()) == []
    vs = S.s012(routed([(1, 1), (3, 4)]), LintCtx())
    assert len(vs) == 1 and "diagonal" in vs[0].message
    snake = [(0, 0), (1, 0), (1, 1), (2, 1), (2, 2), (3, 2), (3, 3), (4, 3), (4, 4), (5, 4)]
    vs = S.s012(routed(snake), LintCtx())
    assert len(vs) == 1 and "snake" in vs[0].message


def test_s013_requires_dynamic_connectors():
    assert S.s013(routed([(1, 1), (2, 1)]), LintCtx()) == []
    assert S.s013(routed([(1, 1), (2, 1)], dynamic=False), LintCtx())[0].shape_ids == [50]
    assert S.s013(routed([(1, 1), (2, 1)], dynamic=None), LintCtx()) == []             # unknown: S014 says so


def test_s014_reports_missing_route_data():
    assert S.s014(routed([(1, 1), (2, 1)]), LintCtx()) == []
    for d in (routed(None), routed([(1, 1), (2, 1)], dynamic=None)):
        vs = S.s014(d, LintCtx())
        assert len(vs) == 1 and vs[0].shape_ids == [50]
    assert {r["id"]: r["severity"] for r in runner.load_rules([RULES])}["S014"] == "info"



# ---- S015: a junction whose wires all leave the same way / wires of one net on top of each other ----
def _stub_fixture(lane_y=7.2, diverge=False):
    """The old stage_d shape: driver q (15.15, 8.5) -> junction BELOW the row (lane) -> d pin (16.45, 8.5) and AND in1 (18.4, 8.7).
    With the junction under the row all three wires leave it UP and overlap; with diverge=True the junction sits on the driver row."""
    q, d_pin, in1 = (15.15, 8.5), (16.45, 8.5), (18.4, 8.7)
    jx, jy = (15.6, 8.5) if diverge else (16.05, lane_y)
    shapes = [sh(1, *q, data={"Inst": "q"}), sh(2, *d_pin, data={"Inst": "d"}), sh(3, *in1, data={"Inst": "and"}),
              sh(10, jx, jy, "junction", w=0.06, h=0.06)]
    if diverge:
        v = {50: [q, (jx, jy)], 51: [(jx, jy), d_pin], 52: [(jx, jy), (jx, 9.0), (18.15, 9.0), (18.15, 8.7), in1]}
    else:
        v = {50: [q, (jx, 8.5), (jx, jy)], 51: [(jx, jy), (jx, 8.5), d_pin], 52: [(jx, jy), (jx, 9.0), (18.15, 9.0), (18.15, 8.7), in1]}
    cons = []
    for cid, vs in v.items():
        c = conn(cid, Net="stage_d")
        c.verts = vs
        cons.append(c)
    cs = [Connect(50, "begin", 1, "q"), Connect(50, "end", 10, "c"), Connect(51, "begin", 10, "c"), Connect(51, "end", 2, "d"),
          Connect(52, "begin", 10, "c"), Connect(52, "end", 3, "in1")]
    return doc(shapes + cons, cs)


def test_s015_flags_a_junction_under_the_row_whose_wires_all_leave_up():
    vs = S.s015(_stub_fixture(), LintCtx())
    assert any(v.shape_ids == [10] and "leave it up" in v.message for v in vs)
    assert any("run on top of each other" in v.message for v in vs)              # 51 and 52 share the vertical above the junction


def test_s015_clean_when_the_junction_sits_on_the_driver_row():
    assert S.s015(_stub_fixture(diverge=True), LintCtx()) == []


def test_s015_ignores_connectors_without_a_route_and_other_nets():
    d = _stub_fixture()
    for c in d.pages[0].shapes.values():
        if c.one_d:
            c.verts = None
    assert S.s015(d, LintCtx()) == []
    d = _stub_fixture(diverge=True)
    d.pages[0].shapes[51].data["Net"] = "other"
    d.pages[0].shapes[51].verts = [(15.6, 8.5), (16.45, 8.5)]
    assert S.s015(d, LintCtx()) == []


# ---- scope: two schematics with identical names on one page ----
def _scoped_copy(scope, dy=0.0, base_id=0, shift=0.0, net="n"):
    """driver -> primary sink data net; every shape carries Scope; `shift` moves the copy down the page (y), `dy` jogs the sink."""
    a = sh(base_id + 1, 1, 5 + shift, "DFF", {"Inst": "a", "Scope": scope})
    b = sh(base_id + 2, 7, 5 + shift + dy, "DFF", {"Inst": "b", "Scope": scope})
    c = conn(base_id + 50, Net=net, Primary="b.d", Role="data", Scope=scope)
    cs = [Connect(base_id + 50, "begin", base_id + 1, "q", x=2.0, y=5.0 + shift),
          Connect(base_id + 50, "end", base_id + 2, "d", x=6.0, y=5.0 + shift + dy)]
    return [a, b, c], cs


def _two_scopes(dy_b=0.3, dy_a=0.0):
    sa, ca = _scoped_copy("a", dy_a)
    sb, cb = _scoped_copy("b", dy_b, base_id=100, shift=-3.0)
    return doc(sa + sb, ca + cb)


def _ctx_run(d, scope=None):
    return runner.run(d, [RULES], LintCtx(scope=scope, kind="schematic"))


def test_audit_scope_isolates_identical_names():
    d = _two_scopes()
    ra, rb, rall = _ctx_run(d, "a"), _ctx_run(d, "b"), _ctx_run(d)
    s010 = lambda r: [v for v in r.violations if v.rule == "S010"]
    assert s010(ra) == []
    assert len(s010(rb)) == 1 and set(s010(rb)[0].shape_ids) == {150}
    assert len(s010(rall)) == 1 and set(s010(rall)[0].shape_ids) == {150}     # nothing attributed to a's net


def test_s010_groups_by_scope_and_net():
    # same net name, different driver y per scope: unscoped grouping would mix a's driver with b's sink
    sa, ca = _scoped_copy("a", 0.0)
    sb, cb = _scoped_copy("b", 0.0, base_id=100, shift=2.0)
    assert S.s010(doc(sa + sb, ca + cb), LintCtx()) == []
    sb2, cb2 = _scoped_copy("b", 0.3, base_id=100, shift=2.0)
    vs = S.s010(doc(sa + sb2, ca + cb2), LintCtx())
    assert len(vs) == 1 and set(vs[0].shape_ids) == {150}


def test_scope_of_connector_takes_glued_shape_scope():
    sa, ca = _scoped_copy("a")
    c = [s for s in sa if s.one_d][0]
    del c.data["Scope"]
    p = doc(sa, ca).pages[0]
    assert S.scope_of(p, c) == "a" and S.scope_of(p, p.shapes[1]) == "a"
    assert S.scope_of(p, conn(99, Net="z")) == ""


def test_unscoped_page_unchanged():
    for dy in (0.3, 0.0):
        d = _dn(dy)
        assert S.s010(d, LintCtx()) == S.s010.__wrapped__(d, LintCtx())
    rep = runner.run(_dn(0.3, dot_net=True), [RULES], LintCtx(kind="schematic"))
    assert [(v.rule, v.shape_ids) for v in rep.violations if v.rule == "S010"] == [("S010", [50, 51, 52])]
    # --scope on a page with no scoped shape: nothing to look at
    assert runner.run(_dn(0.3), [RULES], LintCtx(kind="schematic", scope="a")).violations == []


def test_rtl_checks_apply_to_the_asked_scope_only():
    """two modules with the same Inst in scopes a / b: only the scope asked for is compared with the RTL given for it."""
    da, db = mod_doc([("clk", "in")]), mod_doc([("clk", "in"), ("zz", "out")])
    shapes, conts = [], []
    for scope, d, off in (("a", da, 0), ("b", db, 1000)):
        for s_ in d.pages[0].shapes.values():
            s_.id += off
            s_.data["Scope"] = scope
            shapes.append(s_)
        for c in d.pages[0].containers.values():
            conts.append(Container(c.id + off, c.kind, [m + off for m in c.members]))
    d = doc(shapes, containers=conts)
    r = rtl({"clk": "input"})
    assert S.s007(d, LintCtx(rtl=r, scope="a")) == []
    vs = S.s007(d, LintCtx(rtl=r, scope="b"))
    assert len(vs) == 1 and "zz" in vs[0].message
    assert len(S.s007(d, LintCtx(rtl=r))) == 1                      # no scope: each scope on its own, same result as b
