"""stencil/template.vsdx (built by scripts/make_template.py with Visio) must match the stencil sources: no Visio needed here."""
import pathlib
import xml.etree.ElementTree as ET
import zipfile

from visiowork.stencil import build

ROOT = pathlib.Path(__file__).resolve().parents[2]
TPL = ROOT / "stencil" / "template.vsdx"
HASH = ROOT / "stencil" / "template.vsdx.spec.sha256"


def test_template_hash_matches_the_stencil_sources():
    assert TPL.exists() and HASH.exists(), "run: python3 scripts/make_template.py (needs Visio)"
    rec, name = HASH.read_text().split()
    assert name == "template.vsdx"
    assert rec == build.spec_hash(), "stencil/template.vsdx is stale: rebuild it with python3 scripts/make_template.py (needs Visio)"


def test_template_hash_equals_the_committed_stencil_hash():
    assert HASH.read_text().split()[0] == build.hash_path(build.OUT_VSSX).read_text().split()[0]


def test_template_holds_every_master_and_no_shapes_and_no_personal_name():
    with zipfile.ZipFile(TPL) as z:
        names = z.namelist()
        masters = [m.get("NameU") for m in ET.fromstring(z.read("visio/masters/masters.xml")) if m.tag.endswith("}Master")]
        pages = [n for n in names if n.startswith("visio/pages/page") and n.endswith(".xml") and n[16:-4].isdigit()]
        page = z.read(pages[0]).decode("utf-8") if pages else ""
        core = z.read("docProps/core.xml").decode("utf-8")
    assert sorted(masters) == sorted(m.name for m in build.expand(build.load_sources()))
    assert len(pages) == 1 and "<Shape " not in page
    assert "<dc:creator>visiowork</dc:creator>" in core and "<cp:lastModifiedBy>visiowork</cp:lastModifiedBy>" in core
