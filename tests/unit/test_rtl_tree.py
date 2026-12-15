"""The RTL instance tree (issue #14): yosys' per-instance port connections, the tree printer and `schem tree`."""
import pathlib

import pytest

from visiowork import __main__ as cli
from visiowork.rtl import tree
from visiowork.rtl.yosys import ModInfo, RtlInfo, from_json

RTL = pathlib.Path(__file__).resolve().parents[1] / "fixtures" / "rtl" / "data_sync.sv"


def _json():
    """write_json shape: a top with one sub-module cell and one yosys primitive cell; bit 7 is a constant-free alias pair."""
    return {
        "top": {"attributes": {"top": "00000000000000000000000000000001"},
                "ports": {"a": {"direction": "input", "bits": [2]}, "y": {"direction": "output", "bits": [3, 4]}},
                "parameter_default_values": {"W": "00000000000000000000000000000010"},
                "netnames": {"a": {"hide_name": 0, "bits": [2]}, "y": {"hide_name": 0, "bits": [3, 4]},
                             "w": {"hide_name": 0, "bits": [5]}, "w_alias": {"hide_name": 0, "bits": [5]},
                             "$auto$1": {"hide_name": 1, "bits": [6]}},
                "cells": {"\\u_leaf": {"type": "leaf", "connections": {"d": [2], "q": [5], "e": ["0"], "o": [3, 6]}},
                          "$and$7": {"type": "$and", "connections": {"A": [2], "B": [5], "Y": [6]}}}},
        "leaf": {"ports": {"d": {"direction": "input", "bits": [2]}, "q": {"direction": "output", "bits": [3]},
                           "e": {"direction": "input", "bits": [4]}, "o": {"direction": "output", "bits": [5, 6]}},
                 "netnames": {"d": {"hide_name": 0, "bits": [2]}, "q": {"hide_name": 0, "bits": [3]}}, "cells": {}},
    }


def test_from_json_records_sub_module_connections():
    info = from_json(_json(), "top")
    assert set(info.modules) == {"top", "top.u_leaf"}
    top = info.modules["top"]
    assert top.params == {"W": 2}
    assert top.cells == {"u_leaf": {"d": {"a"}, "q": {"w", "w_alias"}, "e": set(), "o": {"y"}}}   # constants / hidden nets: no name
    assert info.modules["top.u_leaf"].module == "leaf" and info.modules["top.u_leaf"].cells == {}


def _info():
    return RtlInfo({
        "t": ModInfo("t", {}, {"W": 8}, set(), {"u_b": {}, "u_a": {}}),
        "t.u_a": ModInfo("$paramod\\mid\\W=s32'00000000000000000000000000001000", {}, {"W": 8}, set(), {"u_c": {}}),
        "t.u_a.u_c": ModInfo("leaf"),
        "t.u_b": ModInfo("$paramod$9e1c\\leaf"),
    })


def test_module_name_strips_yosys_paramod():
    assert tree.module_name("$paramod\\mid\\W=s32'0101") == "mid"
    assert tree.module_name("$paramod$9e1c\\leaf") == "leaf"
    assert tree.module_name("\\esc") == "esc" and tree.module_name("plain") == "plain"


def test_tree_lines():
    assert tree.lines(_info(), "t") == [
        "t : t  (W=8)",
        "  u_a : mid  (W=8)",
        "    u_c : leaf",
        "  u_b : leaf",
    ]


def test_tree_without_connection_data_uses_the_paths():
    info = _info()
    for m in info.modules.values():
        m.cells = {}
    assert tree.lines(info, "t") == ["t : t  (W=8)", "  u_a : mid  (W=8)", "    u_c : leaf", "  u_b : leaf"]


def test_schem_tree_cli(monkeypatch, capsys):
    import visiowork.rtl.yosys as y
    seen = {}
    monkeypatch.setattr(y, "elaborate", lambda files, top, params=None, incdirs=None, defines=None: (seen.update(f=files, t=top, p=params), _info())[1])
    assert cli.main(["schem", "tree", "--rtl-files", "a.sv", "b.sv", "--top", "t", "--param", "W=8"]) == 0
    assert seen == {"f": ["a.sv", "b.sv"], "t": "t", "p": {"W": 8}}
    out = capsys.readouterr().out
    assert "  u_a : mid  (W=8)\n    u_c : leaf\n" in out


def test_schem_tree_needs_rtl(capsys):
    with pytest.raises(SystemExit) as e:
        cli.main(["schem", "tree", "--top", "t"])
    assert e.value.code == 2


@pytest.mark.yosys
def test_yosys_tree_and_connections_of_the_example(capsys):
    from visiowork.rtl.yosys import elaborate
    info = elaborate([str(RTL)], "data_sync")
    c = info.modules["data_sync"].cells["u_event"]
    assert c["pulse_s"] == {"load"} and c["clk_d"] == {"clk_d"} and "pulse_d" in c["pulse_d"]
    assert tree.module_name(info.modules["data_sync.u_event"].module) == "pulse_sync"
    assert cli.main(["schem", "tree", "--rtl-files", str(RTL), "--top", "data_sync"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith("data_sync : data_sync") and out[1].startswith("  u_event : pulse_sync")
