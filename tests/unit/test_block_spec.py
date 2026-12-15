import copy

import pytest
import yaml

from visiowork.block import spec as S

SMALL = """
kind: small
title: pipe_core
blocks:
  - {id: stage_in, name: reg_slice, note: input stage, role: datapath, cell: [1, 0], shared: true}
  - {id: check_unit, name: check_unit, role: datapath, cell: [1, 1]}
  - {id: fill_unit, name: fill_unit, role: datapath, cell: [1, 2], gated: "FILL_EN=1"}
  - {id: err_merge, name: err_merge, role: control, cell: [0, 1]}
  - {id: alarm_hub, name: alarm_hub, role: safety, cell: [2, 1]}
outside:
  - {id: up, name: upstream, role: neighbour, side: upstream}
  - {id: down, name: downstream, role: neighbour, side: downstream}
  - {id: clkrst, name: clk / rst, role: service, side: topleft}
  - {id: stat_regs, name: Status registers, role: service, side: service}
edges:
  - {from: up, to: stage_in, label: s_data, bus: true}
  - {from: stage_in, to: check_unit, label: data, bus: true}
  - {from: check_unit, to: fill_unit, label: data, bus: true}
  - {from: fill_unit, to: down, label: m_data, bus: true}
  - {from: err_merge, to: alarm_hub, label: err, kind: control}
"""


def d():
    return yaml.safe_load(SMALL)


def test_load_small_example(tmp_path):
    p = tmp_path / "block.yaml"
    p.write_text(SMALL)
    sp = S.load(p)
    assert sp.kind == "small" and sp.title == "pipe_core"
    assert sp.frame == {"id": "frame", "name": "pipe_core"}
    b = {x.id: x for x in sp.blocks}
    assert b["stage_in"].shared and b["stage_in"].cell == (1, 0)
    assert b["fill_unit"].gated == "FILL_EN=1"
    assert sp.outside[0].side == "upstream"
    e = sp.edges[-1]
    assert (e.src, e.flow, e.layer, e.bus) == ("err_merge", "control", "control", False)
    assert sp.edges[0].bus and sp.edges[0].layer == "data"


def bad(mut):
    x = d()
    mut(x)
    with pytest.raises(S.SpecError) as ei:
        S.validate(S.from_dict(x))
    return str(ei.value)


def test_validate_rejects_duplicate_id():
    assert "check_unit" in bad(lambda x: x["blocks"].append(
        {"id": "check_unit", "name": "x", "role": "datapath", "cell": [0, 0]}))


def test_validate_rejects_unknown_role():
    assert "role" in bad(lambda x: x["blocks"][0].update(role="purple"))


def test_validate_rejects_edge_to_unknown_block():
    assert "nope" in bad(lambda x: x["edges"].append({"from": "up", "to": "nope", "label": "a"}))


def test_validate_rejects_long_labels():
    assert "check_unit" in bad(lambda x: x["blocks"][1].update(note="x" * 25))
    assert "R2" in bad(lambda x: x["blocks"][1].update(name="a\nb\nc", note="n"))
    assert "up->stage_in" in bad(lambda x: x["edges"][0].update(label="y" * 21))
    assert "missing label" in bad(lambda x: x["edges"][0].pop("label"))


def test_validate_rejects_shared_cell():
    assert "share cell" in bad(lambda x: x["blocks"][3].update(cell=[1, 1]))


def test_r2_line_boundary():
    # id + name + note = 3 lines is the limit
    x = d()
    x["blocks"][0].update(name="reg_slice", note="input stage")
    S.validate(S.from_dict(x))
    msg = bad(lambda y: y["blocks"][1].update(name="crc\nengine", note="n"))
    assert "check_unit" in msg and "4 lines" in msg
    assert "stage_in" in bad(lambda y: y["blocks"][0].update(name="a\nb\nc", note=""))
    S.validate(S.from_dict(
        {"kind": "small", "title": "t", "blocks": [{"id": "q", "name": "a", "note": "n", "cell": [0, 0]}]}))


@pytest.mark.parametrize("mut", [
    lambda x: x.update(frame="oops"),
    lambda x: x.update(edges=["a->b"]),
    lambda x: x.update(bands=[1]),
    lambda x: x.update(blocks=[{"name": "no id", "cell": [0, 0]}]),
    lambda x: x.update(blocks=[{"id": "q"}]),
    lambda x: x.update(edges=[{"from": "up"}]),
    lambda x: x.update(outside="up"),
    lambda x: x.update(containers=[{"name": "x"}]),
])
def test_malformed_input_raises_spec_error(mut):
    x = d()
    mut(x)
    with pytest.raises(S.SpecError):
        S.validate(S.from_dict(x))
    with pytest.raises(S.SpecError):
        S.from_dict([1, 2])
