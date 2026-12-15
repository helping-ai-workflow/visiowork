"""Live-Visio: the block edit commands on the golden .vsdx (own InvisibleApp via the vdoc fixture)."""
import os
import pathlib

import pytest

from tests.visio.test_stencil import vdoc  # noqa: F401  (fixture)
from visiowork import __main__ as cli
from visiowork import audit as audit_mod
from visiowork import com
from visiowork.lint import runner
from visiowork.ops import Ops

pytestmark = pytest.mark.visio
EX = pathlib.Path(__file__).resolve().parents[2] / "skills" / "drawing-block-diagram"


def _by_id(pg, bid):
    return next(s for s in pg.shapes.values() if not s.one_d and s.data.get("BkId") == bid)


def _audit(doc):
    rep = runner.run(doc, audit_mod.default_rules("block"), runner.LintCtx(kind="block", page_names={p.name for p in doc.pages}))
    return [(v.rule, v.severity, v.message) for v in rep.violations if v.severity in ("error", "warn")]


def test_build_then_edit_roundtrip(vdoc, capsys):  # noqa: F811
    out = com._tmpdir()
    cli.OUT_DIR = out
    try:
        seed = Ops()
        seed.add("delete", shape=1)             # the fixture's plain seed shape would be a B001 inside the figure
        com.apply(vdoc, seed, 1)
        assert cli.main(["block", "build", "--via", "com", "--doc", vdoc, "--spec", str(EX / "example-small.yaml"), "--page", "1"]) == 0
        pg = com.read(vdoc, 1).pages[0]
        # the user drags a block by hand (a raw op, not an edit command)
        crc = _by_id(pg, "check_unit")
        raw = Ops()
        raw.add("move", shape=crc.id, x=crc.pin[0] + 0.3, y=crc.pin[1] - 0.2)
        com.apply(vdoc, raw, 1)
        moved = com.read(vdoc, 1).pages[0]
        before = {s.id: (round(s.pin[0], 3), round(s.pin[1], 3), round(s.size[0], 3), round(s.size[1], 3))
                  for s in moved.shapes.values() if not s.one_d}
        assert before[crc.id][:2] == (round(crc.pin[0] + 0.3, 3), round(crc.pin[1] - 0.2, 3))
        base = ["--doc", vdoc, "--page", "1"]
        assert cli.main(["block", "add", *base, "--id", "chk2", "--name", "Second checker", "--note", "check only", "--role", "control",
                         "--cell", "2,2"]) == 0
        assert cli.main(["block", "connect", *base, "--from", "check_unit", "--to", "chk2", "--label", "chk_word", "--bus"]) == 0
        assert cli.main(["block", "connect", *base, "--from", "chk2", "--to", "err_merge", "--label", "chk_err", "--flow", "control"]) == 0
        assert cli.main(["block", "label", *base, "--id", "chk2", "--note", "post check"]) == 0
        assert cli.main(["block", "label", *base, "--edge", "check_unit,chk2", "--text", "chk_w"]) == 0
        assert cli.main(["block", "set", *base, "--id", "chk2", "--gated", "CHK_EN=1"]) == 0
        doc = com.read(vdoc)
        assert _audit(doc) == []
        pg = doc.pages[0]
        after = {s.id: (round(s.pin[0], 3), round(s.pin[1], 3), round(s.size[0], 3), round(s.size[1], 3))
                 for s in pg.shapes.values() if not s.one_d}
        for sid, geo in before.items():                      # every shape that was there stays exactly where it was (the legend is redrawn: new ids)
            if sid in after and pg.shapes[sid].data.get("BkKind") != "legend":
                assert after[sid] == geo, (sid, pg.shapes[sid].data.get("BkId"))
        assert after[crc.id] == before[crc.id]
        chk = _by_id(pg, "chk2")
        assert chk.text == "chk2\nSecond checker\npost check" and chk.data["BkGated"] == "CHK_EN=1"
        fill = {s.data["BkId"]: s.style.get("FillForegnd") for s in pg.shapes.values() if s.data.get("BkKind") == "block"}
        assert fill["chk2"] == fill["ctrl_fsm"]           # same control look as a built block
        new = [s for s in pg.shapes.values() if s.one_d and s.data.get("BkLabel") in ("chk_w", "chk_err")]
        assert len(new) == 2 and all(s.verts and len(s.verts) >= 2 and s.dynamic for s in new) and all(len(s.layers) == 1 for s in new)
        png = com.export_png(vdoc, 1, os.path.join(out, "block-roundtrip.png"))
        assert os.path.getsize(com.to_wsl(png) if png.startswith(("C:", "c:")) else png) > 1000
        # remove it again: the edges go with it, the legend follows, and the audit stays clean
        assert cli.main(["block", "rm", *base, "--id", "chk2"]) == 0
        doc = com.read(vdoc)
        assert _audit(doc) == []
        assert not [s for s in doc.pages[0].shapes.values() if s.data.get("BkLabel") in ("chk_w", "chk_err")]
    finally:
        cli.OUT_DIR = None
    print(capsys.readouterr().out)


def test_move_align_adopt_live(vdoc, capsys):  # noqa: F811
    cli.OUT_DIR = com._tmpdir()
    try:
        seed = Ops()
        seed.add("delete", shape=1)
        com.apply(vdoc, seed, 1)
        assert cli.main(["block", "build", "--via", "com", "--doc", vdoc, "--spec", str(EX / "example-small.yaml"), "--page", "1"]) == 0
        base = ["--doc", vdoc, "--page", "1"]
        assert cli.main(["block", "move", *base, "--id", "err_merge", "--cell", "2,2"]) == 0
        pg = com.read(vdoc, 1).pages[0]
        px, py = _by_id(pg, "fill_unit").pin
        at = (px + 0.25, py - 1.25 - 0.6 - 0.1)                       # beside its own cell (2,2): free, still inside the frame
        assert cli.main(["block", "move", *base, "--id", "err_merge", "--at", f"{at[0]},{at[1]}"]) == 0
        assert cli.main(["block", "align", *base, "--row", "1"]) == 0
        assert cli.main(["block", "relayout", *base, "--row", "1"]) == 0
        assert cli.main(["block", "set", *base, "--id", "ctrl_fsm", "--role", "safety", "--shared"]) == 0
        pg = com.read(vdoc, 1).pages[0]
        assert _by_id(pg, "err_merge").pin == pytest.approx(at, abs=0.01)
        assert _by_id(pg, "err_merge").data["BkCell"] == "2,2"
        assert _by_id(pg, "pipe_core").data["BkGrid"] and _by_id(pg, "check_unit").data["BkName"] == "Check unit"
        assert _audit(com.read(vdoc)) == []
        # a rectangle and a connector the user drew by hand (no Bk* data) are reported, then adopted
        crc, pad = _by_id(pg, "check_unit"), _by_id(pg, "fill_unit")
        o = Ops()
        up = _by_id(pg, "up_src")
        r = o.add("drop", master="Text", page=1, x=up.pin[0], y=up.pin[1] - 1.7, w=1.6, h=0.7)
        o.add("set_text", shape=r, text="hand_made")
        o.add("set_cells", shape=r, cells={"FillPattern": "1", "FillForegnd": "RGB(255,255,255)", "LinePattern": "1", "LineColor": "RGB(0,0,0)"})
        c = o.add("connect", from_shape=crc.id, from_cp=None, to_shape=pad.id, to_cp=None)
        com.apply(vdoc, o, 1)
        pg = com.read(vdoc, 1).pages[0]
        drawn = _by_id_text(pg, "hand_made")
        conn = max(s.id for s in pg.shapes.values() if s.one_d and not s.data.get("BkEdge"))
        assert any(r_[0] in ("B012", "B003") for r_ in _audit(com.read(vdoc)))
        assert cli.main(["block", "rm", *base, "--id", "fill_unit"]) == 2        # the hand-drawn connector is glued to it: adopt / delete it first
        assert cli.main(["block", "adopt", *base, "--shape", str(conn), "--flow", "control", "--label", "hand_sig"]) in (0, 1)
        assert cli.main(["block", "adopt", *base, "--shape", str(drawn), "--role", "service", "--id", "hand_made"]) in (0, 1)
        rest = [m for m in _audit(com.read(vdoc)) if m[1] == "error"]
        pg = com.read(vdoc, 1).pages[0]
        owned = [s for s in pg.shapes.values() if s.one_d and s.data.get("BkLabel") == "hand_sig"]
        assert owned and owned[0].layers == ["control"]
        print("REST", rest)
        assert not [m for m in rest if m[0] in ("B001", "B003", "B006", "B011", "B012", "B016")]
    finally:
        cli.OUT_DIR = None
    print(capsys.readouterr().out)


def _by_id_text(pg, text):
    return next(s.id for s in pg.shapes.values() if not s.one_d and s.text.strip() == text)


def test_examples_build_audit_export(vdoc, capsys):  # noqa: F811
    """Acceptance: both generic examples (small on page 1, large on page 2 linking back to page 1) build, audit clean, export."""
    out = com._tmpdir()
    cli.OUT_DIR = out
    try:
        seed = Ops()
        seed.add("delete", shape=1)
        com.apply(vdoc, seed, 1)
        assert cli.main(["block", "build", "--via", "com", "--doc", vdoc, "--spec", str(EX / "example-small.yaml"), "--page", "1"]) == 0
        assert cli.main(["page", "add", "--via", "com", "--doc", vdoc, "--name", "chip_top", "--width", "26", "--height", "16"]) == 0
        page1 = com.read(vdoc).pages[0].name
        spec = pathlib.Path(out) / "block-large-linked.yaml"
        spec.write_text((EX / "example-large.yaml").read_text().replace("link: alarm_hub", f"link: {page1}"))
        assert cli.main(["block", "build", "--via", "com", "--doc", vdoc, "--spec", str(spec), "--page", "2"]) == 0
        doc = com.read(vdoc)
        assert _audit(doc) == []
        rep = runner.run(doc, audit_mod.default_rules("block"), runner.LintCtx(kind="block", page_names={p.name for p in doc.pages}))
        assert not [v for v in rep.violations if v.severity == "error"]
        large = doc.pages[1]
        assert large.layers["data"]["visible"] is True
        assert large.layers["control"]["visible"] is False and large.layers["review"]["visible"] is False
        assert doc.pages[0].layers["control"]["visible"] is True and doc.pages[0].layers["review"]["visible"] is False
        linked = [s for s in large.shapes.values() if s.data.get("BkId") == "alarm_hub"]
        assert linked and linked[0].link
        pngs = []
        for n in (1, 2):
            png = com.export_png(vdoc, n, os.path.join(out, f"block-example-{n}.png"))
            p = com.to_wsl(png) if png.startswith(("C:", "c:")) else png
            assert os.path.getsize(p) > 5000
            pngs.append(p)
        # the large page's control edges (grey #7f7f7f dashed) and the legend's control row sit on the hidden layer: no grey pixel at
        # all there, while the small page (control visible) draws grey edges
        from PIL import Image
        for p, small in ((pngs[0], True), (pngs[1], False)):
            im = Image.open(p).convert("RGB")
            w, h = im.size
            ys = [y for y in range(h) for x in range(w) if im.getpixel((x, y)) == (127, 127, 127)]
            if small:
                assert ys and max(ys) - min(ys) > 50, p
            else:
                assert not ys, (p, len(ys))
        print("PNGS", pngs)
    finally:
        cli.OUT_DIR = None
    print(capsys.readouterr().out)
