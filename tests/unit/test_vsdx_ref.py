"""The committed reference fixtures are self-consistent (no Visio): ops.json valid, dump.json == dump of ref.vsdx, PNGs present."""
import json
import pathlib

import pytest

from visiowork import vsdxdump
from visiowork.ops import KINDS, Ops

FIX = pathlib.Path(__file__).resolve().parents[1] / "fixtures" / "vsdx_ref"
NAMES = ["wave_small", "wave_p2ph1", "wave_two", "schem_sync2", "block_small", "block_large", "wave_big"]


@pytest.mark.parametrize("name", NAMES)
def test_ops_json_is_valid_ops(name):
    d = json.loads((FIX / name / "ops.json").read_text(encoding="utf-8"))
    assert d["stencil"] == "@STENCIL@" and d["steps"]
    for st in d["steps"]:
        assert isinstance(st["page"], int) and st["ops"]["ops"] if "ops" in st["ops"] else st["ops"]
        for op in (st["ops"]["ops"] if "ops" in st["ops"] else st["ops"]):
            assert op["kind"] in KINDS
            if op["kind"] == "drop":
                assert op["master"].startswith("@STENCIL@!")


@pytest.mark.parametrize("name", [n for n in NAMES if n != "wave_big"])
def test_dump_matches_ref_and_pngs_exist(name):
    d = FIX / name
    got = vsdxdump.dump_vsdx(str(d / "ref.vsdx"))
    assert json.loads((d / "dump.json").read_text(encoding="utf-8")) == json.loads(vsdxdump.dumps(got))
    for p in got["pages"]:
        assert (d / f"page{p['index']}.png").read_bytes()[:4] == b"\x89PNG"
        assert p["shapes"]


def test_wave_big_has_only_ops():
    assert sorted(x.name for x in (FIX / "wave_big").iterdir()) == ["ops.json"]


def test_stale_slot_verdict_is_recorded():
    s = json.loads((FIX / "wave_p2ph1" / "slots.json").read_text())
    assert sum(v["stale"] for v in s.values()) == 4 and sum(1 for v in s.values() if v["stale"]) == 1
