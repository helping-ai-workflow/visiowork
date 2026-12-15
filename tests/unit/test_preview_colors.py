"""Preview wire colours on pages whose LineColor is not a plain cached #rrggbb (a Visio-saved page can cache a palette index next to the
RGB(...) formula, or a connector can lose its local colour and show the master's): the colour comes from the formula, then the net's
Role (theme net roles), never silently black for a reset / clock / enable net."""
import pathlib
import re
import zipfile

import pytest

from visiowork import __main__ as cli
from visiowork import preview as pv

ROOT = pathlib.Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "skills" / "drawing-logic-schematic" / "example-blackbox.yaml"


def _rewrite(path, fn):
    tmp = path + ".tmp"
    with zipfile.ZipFile(path) as zin, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
        for it in zin.infolist():
            data = zin.read(it.filename)
            if re.fullmatch(r"visio/pages/page\d+\.xml", it.filename):
                data = fn(data.decode("utf-8")).encode("utf-8")
            zout.writestr(it, data)
    pathlib.Path(tmp).replace(path)


def _shape_xml(xml, net):
    """(start, end) of the first CONNECTOR (it has BeginX) whose Shape Data holds `net`."""
    pos = 0
    while True:
        a = xml.index("<Shape ", pos)
        b = xml.index("</Shape>", a)
        seg = xml[a:b]
        if 'N="BeginX"' in seg and f'V="{net}"' in seg and "<Shape " not in seg[1:]:
            return a, b
        pos = a + 1


def test_reset_wires_stay_red(monkeypatch, tmp_path):
    monkeypatch.setenv("VISIOWORK_NO_VISIO", "1")
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path / "out"))
    doc = str(tmp_path / "bb.vsdx")
    assert cli.main(["page", "add", "--doc", doc, "--name", "data_sync", "--width", "11.5", "--height", "7.5"]) == 0
    assert cli.main(["schem", "build", "--doc", doc, "--spec", str(EXAMPLE), "--page", "1"]) == 0

    def corrupt(xml):
        a, b = _shape_xml(xml, "rst_s_n")              # a palette index cached next to the RGB() formula
        seg, k = re.subn(r'<Cell N="LineColor"[^>]*/>', '<Cell N="LineColor" V="2" F="RGB(200,30,30)"/>', xml[a:b])
        assert k == 1
        xml = xml[:a] + seg + xml[b:]
        a, b = _shape_xml(xml, "rst_d_n")              # no local colour at all: the master's black would show
        seg, k = re.subn(r'<Cell N="LineColor"[^>]*/>', "", xml[a:b])
        assert k == 1
        return xml[:a] + seg + xml[b:]

    _rewrite(doc, corrupt)
    sc = pv.scene(doc, 1)
    col = {}
    for w in (x for x in sc.items if x.get("tag") == "wire"):
        col.setdefault(w["label"], set()).add(w["stroke"])
    assert col["rst_s_n"] == {"#c81e1e"} and "#c81e1e" in col["rst_d_n"], col
    assert col["din"] == {"#000000"}                    # a data net stays black


def test_png_wires_keep_their_hue_when_scaled_down(tmp_path, monkeypatch):
    """A 1 pt wire is ONE pixel at 60-100 dpi: a viewer that scales the page down blends it into the background and a dark red
    reads as black. Wires and lane lines are drawn at least 2 px wide in a PNG (the SVG keeps the true width)."""
    pytest.importorskip("PIL")
    from PIL import Image
    monkeypatch.setenv("VISIOWORK_NO_VISIO", "1")
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path / "out"))
    doc = str(tmp_path / "bb.vsdx")
    assert cli.main(["page", "add", "--doc", doc, "--name", "data_sync", "--width", "11.5", "--height", "7.5"]) == 0
    assert cli.main(["schem", "build", "--doc", doc, "--spec", str(EXAMPLE), "--page", "1"]) == 0
    out = str(tmp_path / "p.png")
    sc = pv.write(doc, 1, out, dpi=60)
    x0, _y0, _x1, y1 = sc.bounds()
    w = next(x for x in sc.items if x.get("tag") == "wire" and x["label"] == "rst_s_n")
    (ax, ay), (bx, _by) = w["pts"][0], w["pts"][1]
    im = Image.open(out).convert("RGB")
    px, py = int(((ax + bx) / 2 - x0) * 60), int((y1 - ay) * 60)
    red = [d for d in range(-3, 4) if im.getpixel((px, py + d)) == (200, 30, 30)]
    assert len(red) >= 2, [im.getpixel((px, py + d)) for d in range(-3, 4)]
    down = im.resize((im.width // 2, im.height // 2), Image.BOX).getpixel((px // 2, py // 2))
    assert down[0] > 150 and down[1] < 120, down          # still reads as red at half size
