"""The vsdx backend regenerates every reference fixture from its ops.json and matches the COM-built ref.vsdx (== dump.json, see
test_vsdx_ref) cell by cell on effective formulas and constant values, except the differences the fixture README allows. Each
allowed category is listed so a change in what differs is visible."""
import json
import pathlib
import re
import zipfile
import xml.etree.ElementTree as ET

import pytest

from visiowork.vsdx import compare
from visiowork.vsdx.interp import generate_from_ops_json
from visiowork.vsdx.xml import V

FIX = pathlib.Path(__file__).resolve().parents[1] / "fixtures" / "vsdx_ref"
SCHEM_BLOCK = ["schem_sync2", "block_small", "block_large"]
WAVES = ["wave_small", "wave_two", "wave_p2ph1"]
NAMES = SCHEM_BLOCK + WAVES + ["wave_big"]


def _diffs(name, tmp_path):
    d = FIX / name
    out = tmp_path / f"{name}.vsdx"
    generate_from_ops_json(str(d / "ops.json")).save(out)
    slots = json.loads((d / "slots.json").read_text()) if (d / "slots.json").exists() else None
    return compare.diff_files(str(d / "ref.vsdx"), str(out), slots=slots)


def _show(ds):
    return "\n".join(f"p{d.page} #{d.shape} {d.master} {d.cell}: ref={d.ref} gen={d.gen}" for d in ds[:30])


@pytest.mark.parametrize("name", SCHEM_BLOCK)
def test_schematic_and_block_fixtures_match_the_com_reference(name, tmp_path):
    ds = _diffs(name, tmp_path)
    bad = [d for d in ds if d.category == "unexplained"]
    assert not bad, _show(bad)
    # what is left is the dynamic connectors' route (Visio's router recomputes it on open) and Visio's own blank layer rows
    # and the page size the generator pins (DrawingSizeType 3) where Visio's COM build let the page follow the printer paper
    assert {d.category for d in ds} <= {"visio", "page"}
    assert all(d.master in ("Dynamic connector", "unnamed") for d in ds if d.category == "visio")


@pytest.mark.parametrize("name", WAVES)
def test_wave_fixtures_match_the_com_reference(name, tmp_path):
    ds = _diffs(name, tmp_path)
    bad = [d for d in ds if d.category == "unexplained"]
    assert not bad, _show(bad)
    # left: the build history (User.Sp*), the pinned page size, and the slots the COM build left stale
    assert {d.category for d in ds} <= {"history", "page", "stale"}
    assert all(d.cell.startswith("User/Sp") for d in ds if d.category == "history")
    slots = json.loads((FIX / name / "slots.json").read_text())
    for d in ds:
        if d.category == "stale":
            # the generator writes the slot the cells say, which is what the COM build should have written
            idx = d.cell.split("/")[1][2:]
            say = slots[f"page{d.page}:lane{d.shape}"]["examples"][idx]
            assert d.ref == ("V", say["slot"]) and d.gen == ("V", say["cells_say"]), d


def test_wave_big_generates_in_seconds(tmp_path):
    """2 diagrams x 8 lanes x 150 cells: about an hour through COM; the generator must stay in seconds (determinism and the
    equivalence to a COM reference are checked in the local verification phase)."""
    import time

    from visiowork.vsdx.effective import Package

    t = time.perf_counter()
    out = tmp_path / "wave_big.vsdx"
    generate_from_ops_json(str(FIX / "wave_big" / "ops.json")).save(out)
    took = time.perf_counter() - t
    assert took < 20, f"wave_big took {took:.1f} s"
    shapes = Package(str(out)).model()[0]["shapes"].values()
    assert sum(1 for s in shapes if (s["name"] or "").split(".")[0] == "WaveBlock") == 2 * 8 * 150
    # deterministic: a second build is byte-identical in its page part
    again = tmp_path / "again.vsdx"
    generate_from_ops_json(str(FIX / "wave_big" / "ops.json")).save(again)
    import zipfile
    with zipfile.ZipFile(out) as a, zipfile.ZipFile(again) as b:
        assert a.read("visio/pages/page1.xml") == b.read("visio/pages/page1.xml")


def _nested_layer_members(path):
    from visiowork.vsdx.effective import Package
    from visiowork.vsdx.xml import V
    pk = Package(str(path))
    out = {}
    for i in range(1, len(pk.pages) + 1):
        for s, _, _ in pk.page_shapes(i):
            if s.get("MasterShape") is not None:
                c = next((c for c in s.findall(V + "Cell") if c.get("N") == "LayerMember"), None)
                out[(i, s.get("ID"))] = None if c is None else c.get("V")
    return out


@pytest.mark.parametrize("name", SCHEM_BLOCK + WAVES)
def test_nested_instances_write_their_layer_membership_locally(name, tmp_path):
    """Visio keeps a nested sub-shape's layers only when they are written on the instance (renumbered to the page's layers): an
    inherited master value is dropped on the open (local phase, PR #10 Finding B)."""
    d = FIX / name
    out = tmp_path / f"{name}.vsdx"
    generate_from_ops_json(str(d / "ops.json")).save(out)
    assert _nested_layer_members(out) == _nested_layer_members(d / "ref.vsdx")


def _group_breaks(path) -> list:
    """(part, shape ID, group) for every shape whose cells of one Visio cell group are not contiguous."""
    from visiowork.vsdx.xml import CELL_GROUPS
    out = []
    with zipfile.ZipFile(path) as z:
        for n in z.namelist():
            if not re.match(r"visio/(pages/page|masters/master)\d+\.xml$", n):
                continue
            for s in ET.fromstring(z.read(n)).iter(V + "Shape"):
                seq = [c.get("N") for c in s.findall(V + "Cell")]
                for g, members in CELL_GROUPS.items():
                    idx = [i for i, x in enumerate(seq) if x in members]
                    if idx and idx[-1] - idx[0] + 1 != len(idx):
                        out.append((n, s.get("ID"), g))
    return out


@pytest.mark.parametrize("name", SCHEM_BLOCK + WAVES)
def test_visio_writes_every_cell_group_contiguously(name):
    # the cell-group table is only right if Visio itself never splits a group (checks the table, not the generator)
    assert _group_breaks(FIX / name / "ref.vsdx") == []


@pytest.mark.parametrize("name", NAMES)
def test_generated_shapes_keep_every_cell_group_contiguous(name, tmp_path):
    # PR #10 finding A: a fill cell group split by other cells (ShapeShdwShow after LinePattern / Txt* / margins) makes
    # Visio's RecalcDocument open reset FillPattern / FillForegndTrans to Themed, and the opaque WaveFrame hides WaveSpan
    out = tmp_path / f"{name}.vsdx"
    generate_from_ops_json(str(FIX / name / "ops.json")).save(out)
    assert _group_breaks(out) == []


def _z_order(path) -> list:
    """Top-level shape IDs of every page, in z-order (pages in part order)."""
    with zipfile.ZipFile(path) as z:
        names = sorted((n for n in z.namelist() if re.match(r"visio/pages/page\d+\.xml$", n)),
                       key=lambda n: int(re.search(r"(\d+)\.xml$", n).group(1)))
        return [[s.get("ID") for s in ET.fromstring(z.read(n)).find(V + "Shapes")] for n in names]


@pytest.mark.parametrize("name", WAVES + ["block_small", "block_large", "schem_sync2"])
def test_generated_pages_keep_visios_z_order(name, tmp_path):
    # PR #10 finding G: the compare is cell by cell and never saw z-order. InsBelow / InsAbove send the clicked lane's
    # tail behind its lane, and InsNext puts the new block on top; a tail left above its lane made Visio hit the wrong
    # lane after a later insert / delete in the UI. Issue #12: schem_sync2 page 2, the second scope's Module container
    # goes directly above the first one, not on top of the page
    out = tmp_path / f"{name}.vsdx"
    generate_from_ops_json(str(FIX / name / "ops.json")).save(out)
    assert _z_order(out) == _z_order(FIX / name / "ref.vsdx")


def test_finalize_heals_only_local_nested_cells():
    # PR #10 finding G: Heal-Nested re-assigned every nested xform formula with FormulaForceU, which turns a cell the
    # sub-shape inherits from its master (a WaveTail instance's nested spawner lane) into a local override; the COM build
    # leaves those inherited. Only cells that are already local are re-assigned
    ps1 = (pathlib.Path(__file__).resolve().parents[2] / "scripts" / "com" / "vw.ps1").read_text(encoding="utf-8")
    body = ps1[ps1.index("function Heal-Nested"):ps1.index("function Do-Finalize")]
    assert "IsInherited" in body


# #13: a generated file that Visio has finalized (opened, recalculated, saved: com.finalize) against the RAW COM reference. PR #10
# saw Sheet.N renumbering there as unexplained; on v0.3.1 it no longer occurs. gen_finalized.vsdx is the committed output of
# generate_from_ops_json(ops.json) -> com.finalize (author scrubbed), so this runs without Visio.
FINALIZED = ["wave_small", "schem_sync2"]
_SHEET_REF = re.compile(r"Sheet\.(\d+)!")


def _finalized_diffs(name, gen=None):
    d = FIX / name
    slots = json.loads((d / "slots.json").read_text()) if (d / "slots.json").exists() else None
    return compare.diff_files(str(d / "ref.vsdx"), str(gen or d / "gen_finalized.vsdx"), slots=slots)


def _wrong_sheet_ref(src, dst):
    """Copy src with ONE Sheet.N reference on page 1 pointed at another shape of that page: (cell, N, M)."""
    page = "visio/pages/page1.xml"
    with zipfile.ZipFile(src) as zin:
        xml = zin.read(page).decode("utf-8")
        ids = sorted({int(i) for i in re.findall(r"<Shape ID=['\"](\d+)['\"]", xml)})
        m = re.search(r"<Cell N=(['\"])([^'\"]+)\1[^>]*?F=(['\"])([^'\"]*Sheet\.\d+![^'\"]*)\3", xml)
        cell, f = m.group(2), m.group(4)
        n = int(_SHEET_REF.search(f).group(1))
        wrong = next(i for i in ids if i != n)
        bad_f = _SHEET_REF.sub(f"Sheet.{wrong}!", f, count=1)
        xml = xml[:m.start(4)] + bad_f + xml[m.end(4):]
        with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                zout.writestr(item, xml.encode("utf-8") if item.filename == page else zin.read(item.filename))
    return cell, n, wrong


@pytest.mark.parametrize("name", FINALIZED)
def test_finalized_generated_file_matches_the_raw_com_reference(name):
    ds = _finalized_diffs(name)
    bad = [d for d in ds if d.category == "unexplained"]
    assert not bad, _show(bad)
    # no Visio renumbering of Sheet.N is left over: only what the raw (non-finalized) comparison already allows
    assert {d.category for d in ds} <= {"history", "page", "stale"}


@pytest.mark.parametrize("name", FINALIZED)
def test_a_wrong_sheet_reference_in_a_finalized_file_stays_unexplained(name, tmp_path):
    out = tmp_path / f"{name}_wrong_ref.vsdx"
    cell, n, wrong = _wrong_sheet_ref(FIX / name / "gen_finalized.vsdx", out)
    bad = [d for d in _finalized_diffs(name, out) if d.category == "unexplained"]
    assert len(bad) == 1, _show(bad)
    d = bad[0]
    assert d.page == 1 and d.cell == cell
    assert f"Sheet.{n}!" in d.ref[1] and f"Sheet.{wrong}!" in d.gen[1]
