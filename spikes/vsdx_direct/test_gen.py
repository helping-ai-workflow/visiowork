"""Spike S1 minimal offline checks of the generator (no Visio). Needs the template the spike built
(<Windows Temp>/visiowork/spike-s1/template.vsdx); skipped when it is not there."""
import io
import re
import zipfile
import xml.etree.ElementTree as ET

import pytest

from spikes.vsdx_direct import gen
from spikes.vsdx_direct.harness import TMP
from spikes.vsdx_direct.ref_build import mkdoc
from spikes.vsdx_direct.vsdxlib import V
from visiowork.schem import build as sbuild
from visiowork.schem import spec as sspec

TPL = TMP / "template.vsdx"
pytestmark = pytest.mark.skipif(not TPL.exists(), reason="spike template not built")


def _gen(tmp_path, nd=2, nl=5, nc=12):
    t = gen.Template(str(TPL))
    gen.PATCH = "pubpos"
    diagrams = [(mkdoc(nl, nc, seed=i + 1), (1.5, 8.0 - i * 3.5)) for i in range(nd)]
    pages = {1: gen.page_xml(gen.wave_page(t, diagrams, gen.Ids()))}
    sp = sspec.load_spec("skills/drawing-logic-schematic/example-sync2.yaml")
    shapes, connects = gen.schem_page(t, sbuild.schem_ops(sp, 2, "visiowork.vssx"), gen.Ids())
    pages[2] = gen.page_xml(shapes, connects)
    out = tmp_path / "g.vsdx"
    gen.write(t, str(out), pages, {1: (20, 9), 2: (11, 8.5)})
    return out


def test_package_and_page_integrity(tmp_path):
    out = _gen(tmp_path)
    z = zipfile.ZipFile(out)
    assert b"RecalcDocument" in z.read("docProps/custom.xml")
    for n in (1, 2):
        root = ET.fromstring(z.read(f"visio/pages/page{n}.xml"))
        ids = [s.get("ID") for s in root.iter(V + "Shape")]
        assert len(ids) == len(set(ids)), "shape ids must be unique per page"
        refs = set()
        for el in root.iter():
            refs.update(re.findall(r"Sheet\.(\d+)!", el.get("F") or ""))
        assert refs <= set(ids), f"formulas reference missing sheets: {sorted(refs - set(ids))[:5]}"
        for c in root.iter(V + "Connect"):
            assert c.get("FromSheet") in ids and c.get("ToSheet") in ids


def test_lane_registry_and_list_order(tmp_path):
    out = _gen(tmp_path, nd=1, nl=4, nc=9)
    root = ET.fromstring(zipfile.ZipFile(out).read("visio/pages/page1.xml"))
    top = {s.get("ID"): s for s in root.find(V + "Shapes")}
    lanes = [s for s in top.values() if gen.getv(s, ("User", "Join", "Value")) is not None]
    assert sorted(int(gen.getv(s, ("User", "Row", "Value"))) for s in lanes) == [1, 2, 3, 4]
    for L in lanes:
        f = gen.cellmap(L)[("", "", "Relationships")].get("F")
        mem = re.findall(r"Sheet\.(\d+)!SheetRef", f)
        assert len(mem) == 3 + 9
        cells = [top[m] for m in mem[3:]]
        assert [int(gen.getv(c, ("User", "Ord", "Value"))) for c in cells] == list(range(4, 13))
        xs = [float(gen.getv(c, ("", "", "PinX"))) for c in cells]
        assert all(abs(b - a - 0.5) < 1e-9 for a, b in zip(xs, xs[1:]))
