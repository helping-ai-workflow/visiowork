"""A generated page is readable by a reader that is not Visio, and `render` draws it with LibreOffice.

Two kinds of tests:
* structural (no LibreOffice, run everywhere): what the writer must store so that libvisio finds the masters and reads no wrong
  cached value;
* through LibreOffice (skipped where `soffice` / `pdftoppm` / Pillow is missing, e.g. a CI that installs Python only): the picture of a
  generated page is measured, against the document model and against the Visio-saved twin of the reference fixtures."""
import pathlib
import re
import subprocess
import sys
import zipfile

import pytest

from visiowork import __main__ as cli
from visiowork import render
from visiowork.vsdx.interp import generate_from_ops_json
from visiowork.vsdx.read import read
from visiowork.vsdx.recalc import recalc

from tests.unit.test_block_flow import FLOW
from tests.unit.test_block_lanes import LANES

ROOT = pathlib.Path(__file__).resolve().parents[2]
FIX = ROOT / "tests" / "fixtures" / "vsdx_ref"
DPI = 50
needs_lo = pytest.mark.skipif(not render.available(), reason="LibreOffice (soffice) and pdftoppm are not installed")


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("VISIOWORK_NO_VISIO", "1")
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path / "out"))
    return tmp_path


def twin(name: str, out: pathlib.Path) -> pathlib.Path:
    """The generated twin of a reference fixture, stored as `deliver.write` stores it (recalculated)."""
    d = generate_from_ops_json(str(FIX / name / "ops.json"))
    recalc(d)
    d.save(out)
    return out


# ---------------------------------------------------------------- structural: no LibreOffice needed
@pytest.mark.parametrize("name", ["block_large", "schem_sync2", "wave_two"])
def test_package_parts_are_written_without_a_namespace_prefix(name, tmp_path):
    """libvisio compares the element NAME as written with `Relationship`: `<ns0:Relationship>` is a relationship to Visio and nothing
    to LibreOffice, which then finds no master behind a shape (no inherited geometry, text or fill)."""
    with zipfile.ZipFile(twin(name, tmp_path / "t.vsdx")) as z:
        opc = [n for n in z.namelist() if n.endswith(".rels") or n == "[Content_Types].xml"]
        assert "visio/masters/_rels/masters.xml.rels" in opc and any(re.search(r"pages/_rels/page\d+\.xml\.rels$", n) for n in opc)
        for n in opc:
            data = z.read(n).decode("utf-8")
            assert not re.search(r"<\w+:\w+[ >/]", data), f"{n}: prefixed element in {data[:200]!r}"
            assert re.search(r"<(Relationships|Types) xmlns=\"", data), n
        # read as libvisio reads it: every master of masters.xml is reachable through its relationship id
        rels = dict(re.findall(r'<Relationship Id="([^"]+)"[^>]*Target="([^"]+)"', z.read("visio/masters/_rels/masters.xml.rels").decode()))
        rids = re.findall(r'<Rel r:id="([^"]+)"', z.read("visio/masters/masters.xml").decode())
        assert rids and all("visio/masters/" + rels[r] in z.namelist() for r in rids)
        pages = dict(re.findall(r'<Relationship Id="([^"]+)"[^>]*Target="([^"]+)"', z.read("visio/pages/_rels/pages.xml.rels").decode()))
        assert pages and all("visio/pages/" + t in z.namelist() for t in pages.values())


def test_a_theme_formula_keeps_its_cached_value(tmp_path):
    """The Connector style's TextBkgnd is THEMEVAL("BackgroundColor")+1 (cached white). Evaluated with a theme value of 0 it was
    stored as 1 = colour 0: a black box behind every span / arrow label outside Visio."""
    with zipfile.ZipFile(twin("wave_small", tmp_path / "t.vsdx")) as z:
        page = z.read("visio/pages/page1.xml").decode("utf-8")
    assert "WaveSpan" in page and "WaveEdge" in page
    assert set(re.findall(r'<Cell N="TextBkgnd" V="([^"]*)"', page)) <= {"0"}


def test_normalise_page_corrects_only_what_libvisio_misreads():
    ns = 'xmlns="http://schemas.microsoft.com/office/visio/2012/main"'
    page = (f'<PageContents {ns}><Shapes>'
            '<Shape ID="1" Type="Shape" Master="2"><Cell N="PinX" V="1" /><Cell N="TextBkgnd" V="0" /><Text>data\n</Text></Shape>'
            '<Shape ID="2" Type="Shape" Master="2"><Cell N="PinX" V="2" /><Text /></Shape>'
            '<Shape ID="3" Type="Shape" Master="2"><Cell N="PinX" V="3" /><Cell N="TextBkgnd" V="#ffffff" /></Shape>'
            '</Shapes></PageContents>').encode()
    out = render.normalise_page(page).decode("utf-8")
    one, two, three = re.findall(r"<Shape .*?</Shape>", out, re.S)
    assert "TextBkgnd" not in one and "HideText" not in one and "data" in one
    assert '<Cell N="HideText" V="1"' in two
    assert 'N="TextBkgnd" V="#ffffff"' in three and "HideText" not in three          # no Text element: nothing to hide
    clean = f'<PageContents {ns}><Shapes><Shape ID="1"><Text>a</Text></Shape></Shapes></PageContents>'.encode()
    assert render.normalise_page(clean) is clean


def test_render_without_libreoffice_says_so_and_fails(env, monkeypatch, capsys):
    doc = twin("block_small", env / "t.vsdx")
    monkeypatch.setattr(render.shutil, "which", lambda name: None)
    assert not render.available()
    assert cli.main(["render", "--doc", str(doc), "--page", "1", "--out", str(env / "p.png")]) == 3
    err = capsys.readouterr().err
    assert "LibreOffice is not installed" in err and "soffice" in err and "preview" in err
    assert not (env / "p.png").exists()


def test_render_without_pdftoppm_says_so(env, monkeypatch, capsys):
    doc = twin("block_small", env / "t.vsdx")
    monkeypatch.setattr(render.shutil, "which", lambda name: None if name == "pdftoppm" else "/usr/bin/" + name)
    assert cli.main(["render", "--doc", str(doc), "--out", str(env / "p.png")]) == 3
    assert "pdftoppm" in capsys.readouterr().err


def test_render_refuses_a_missing_page_before_starting_libreoffice(env, monkeypatch, capsys):
    doc = twin("block_small", env / "t.vsdx")
    monkeypatch.setattr(render.shutil, "which", lambda name: "/usr/bin/" + name)
    monkeypatch.setattr(render.subprocess, "run", lambda *a, **k: pytest.fail("LibreOffice started"))
    assert cli.main(["render", "--doc", str(doc), "--page", "7", "--out", str(env / "p.png")]) == 2
    assert "no page 7" in capsys.readouterr().err
    assert cli.main(["render", "--doc", str(doc), "--out", str(env / "p.svg")]) == 2


def test_no_other_command_depends_on_render():
    code = ("import sys, visiowork.__main__, visiowork.preview, visiowork.check, visiowork.audit, visiowork.vsdx.deliver, "
            "visiowork.vsdx.interp, visiowork.vsdx.recalc\nsys.exit(1 if 'visiowork.render' in sys.modules else 0)")
    assert subprocess.run([sys.executable, "-c", code], cwd=ROOT).returncode == 0
    users = [p.name for p in (ROOT / "visiowork").rglob("*.py")
             if p.name != "render.py" and re.search(r"^\s*(from visiowork import .*\brender\b|import visiowork\.render|from visiowork\.render)",
                                                    p.read_text(encoding="utf-8"), re.M)]
    assert users == ["__main__.py"]


# ---------------------------------------------------------------- through LibreOffice
def image(doc, page, tmp_path, name="p.png", raw=False):
    Image = pytest.importorskip("PIL.Image")
    return Image.open(render.render(doc, page, tmp_path / name, DPI, raw)).convert("RGB")


def non_white(im) -> int:
    h = im.convert("L").histogram()
    return im.width * im.height - sum(h[250:])


def near(px, hexcol, tol=10) -> bool:
    want = tuple(int(hexcol[i:i + 2], 16) for i in (1, 3, 5))
    return all(abs(a - b) <= tol for a, b in zip(px, want))


def build_block(env, text, name):
    spec, doc = env / f"{name}.yaml", env / f"{name}.vsdx"
    spec.write_text(text)
    assert cli.main(["block", "build", "--doc", str(doc), "--spec", str(spec), "--page", "1"]) == 0
    return doc


@needs_lo
@pytest.mark.parametrize("text, name, blocks", [(FLOW, "flow", 12), (LANES, "lanes", 11)], ids=["flow", "lanes"])
def test_a_generated_block_page_shows_its_boxes_where_the_model_puts_them(env, text, name, blocks):
    doc = build_block(env, text, name)
    pg = read(str(doc)).pages[0]
    im = image(doc, 1, env)
    assert abs(im.width - pg.width * DPI) <= 2 and abs(im.height - pg.height * DPI) <= 2
    boxes = [s for s in pg.shapes.values() if s.data.get("BkKind") in ("block", "outside") and s.style.get("FillForegnd")]
    assert len(boxes) == blocks
    for s in boxes:
        x0, y0, x1, y1 = s.bbox()
        # all four corners of the box, inside its outline and clear of its centred text: a box drawn as a triangle (a shape that
        # lost the rows it inherits) or not at all fails here
        for fx, fy in ((0.08, 0.15), (0.92, 0.15), (0.08, 0.85), (0.92, 0.85)):
            x, y = x0 + fx * (x1 - x0), y0 + fy * (y1 - y0)
            px = im.getpixel((round(x * DPI), round((pg.height - y) * DPI)))
            assert near(px, s.style["FillForegnd"]), (name, s.data.get("BkId"), (fx, fy), px, s.style["FillForegnd"])
    # the edges are drawn too (stored routes): a pixel in the middle of every straight piece is not the colour around it
    routed = [s for s in pg.shapes.values() if s.one_d and s.verts and len(s.verts) >= 2]
    assert len(routed) >= 10
    dark = 0
    for s in routed:
        (ax, ay), (bx, by) = s.verts[0], s.verts[1]
        mx, my = (ax + bx) / 2, (ay + by) / 2
        px = im.getpixel((round(mx * DPI), round((pg.height - my) * DPI)))
        dark += sum(px) < 3 * 215
    assert dark >= 0.8 * len(routed), (dark, len(routed))
    # an edge label has no box behind it (TextBkgnd 0 is "none"): no black blob the size of a label on the page
    if name == "flow":          # (the lanes page has black outlines of its own)
        assert sum(im.convert("L").histogram()[:40]) < 0.012 * im.width * im.height


@needs_lo
@pytest.mark.parametrize("name, page", [("block_small", 1), ("block_large", 1), ("block_large", 2), ("schem_sync2", 1),
                                        ("schem_sync2", 2), ("wave_two", 1), ("wave_small", 1)])
def test_a_generated_page_draws_as_much_as_its_visio_saved_twin(name, page, tmp_path):
    """Same ops, one file saved by Visio and one generated: LibreOffice draws the same amount of ink (non-white pixels within 15%;
    before the fix a generated block page had under a tenth of its twin's, a schematic about a third)."""
    ref = non_white(image(FIX / name / "ref.vsdx", page, tmp_path, "ref.png"))
    gen = non_white(image(twin(name, tmp_path / "t.vsdx"), page, tmp_path, "gen.png"))
    assert ref > 3000, ref
    assert 0.85 <= gen / ref <= 1.15, (name, page, gen, ref)


@needs_lo
def test_render_command_writes_the_page_of_a_several_page_document(env, capsys):
    doc = twin("block_large", env / "t.vsdx")
    out = env / "sub" / "p2.png"
    assert cli.main(["render", "--doc", str(doc), "--page", "2", "--out", str(out), "--dpi", str(DPI)]) == 0
    text = capsys.readouterr().out
    assert f"render: {out}" in text and "second opinion" in text
    assert out.read_bytes()[:4] == b"\x89PNG"
    other = env / "p1.png"
    assert cli.main(["render", "--doc", str(doc), "--page", "1", "--out", str(other), "--dpi", str(DPI)]) == 0
    assert out.read_bytes() != other.read_bytes()


@needs_lo
def test_raw_shows_what_the_copy_corrects(env):
    """`--raw` renders the file as stored: libvisio 0.1.7 then paints a label's TextBkgnd 0 black (newer versions do not)."""
    doc = build_block(env, FLOW, "flow")
    fixed, raw = image(doc, 1, env, "a.png"), image(doc, 1, env, "b.png", raw=True)
    assert sum(raw.convert("L").histogram()[:40]) >= sum(fixed.convert("L").histogram()[:40])
