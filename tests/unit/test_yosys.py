import pytest

from visiowork.rtl.yosys import RtlInfo, YosysError, elaborate

pytestmark = pytest.mark.yosys

SV = "tests/fixtures/rtl/mini_top.sv"


def test_ports_and_dirs():
    info = elaborate([SV], "mini_top", {})
    assert isinstance(info, RtlInfo)
    m = info.modules["mini_top"]
    assert m.module == "mini_top"
    assert m.ports == {"clk": "input", "a": "input", "y": "output"}
    assert info.modules["mini_top.u_a.u_b"].ports == {
        "clk": "input", "d": "input", "q": "output"}


def test_chparam_applied():
    info = elaborate([SV], "mini_top", {"W": 8})
    assert info.modules["mini_top"].params == {"W": 8}
    assert info.modules["mini_top.u_a"].params == {"W": 8}
    assert info.modules["mini_top.u_a.u_b"].params == {"W": 8}
    assert elaborate([SV], "mini_top", {}).modules["mini_top"].params == {"W": 4}


def test_hierarchy_paths():
    info = elaborate([SV], "mini_top", {})
    assert set(info.modules) == {"mini_top", "mini_top.u_a", "mini_top.u_a.u_b"}
    assert info.modules["mini_top.u_a"].module.startswith("$paramod") or \
        info.modules["mini_top.u_a"].module == "mid"


def test_internal_net_names():
    info = elaborate([SV], "mini_top", {})
    assert info.modules["mini_top"].nets >= {"clk", "a", "y", "top_wire"}
    assert "mid_net" in info.modules["mini_top.u_a"].nets
    assert "stage" in info.modules["mini_top.u_a.u_b"].nets
    for mi in info.modules.values():
        assert not any(n.startswith("$") for n in mi.nets)


def test_defines_and_incdirs(tmp_path):
    (tmp_path / "w.vh").write_text("`define WIDTH 3\n")
    f = tmp_path / "t.sv"
    f.write_text('`include "w.vh"\nmodule t(output logic [`WIDTH-1:0] o, '
                 'output logic p);\n`ifdef FOO\nassign p=1;\n`else\nassign p=0;\n'
                 '`endif\nassign o=0;\nendmodule\n')
    info = elaborate([str(f)], "t", {}, incdirs=[str(tmp_path)], defines={"FOO": "1"})
    assert set(info.modules["t"].ports) == {"o", "p"}


def test_failure_raises_with_stderr(tmp_path):
    f = tmp_path / "bad.sv"
    f.write_text("module bad(; endmodule\n")
    with pytest.raises(YosysError) as e:
        elaborate([str(f)], "bad", {})
    assert "bad.sv" in str(e.value)
    with pytest.raises(YosysError):
        elaborate([SV], "no_such_top", {})
