"""PR #10 Finding G: after `ins:1:above` in the Visio UI, a click on the name of a lane that moved down hits nothing / the
lane below, on generated documents only. Cell tables and z-order of the COM-built and the generated document agree, so
cross the two documents part by part and run the same UI steps on every variant.

    python3 spikes/vsdx_direct/g_bisect.py make COM.vsdx GEN.vsdx OUTDIR

COM.vsdx / GEN.vsdx: the same WaveDrom input built with `--via com` and with the default path (finalized). Variants:
  com_control / gen_control   both re-serialized by this script, nothing changed (must behave like the originals)
  gen_pagesheet_from_com      GEN with COM's PageSheet (page size, DrawingSizeType / DrawingResizeType, ...)
  com_pagesheet_from_gen      COM with GEN's PageSheet
  gen_view_from_com           GEN with COM's view (ViewScale / ViewCenterX / ViewCenterY in pages.xml and windows.xml)
  com_view_from_gen           COM with GEN's view
  gen_page_in_com             COM package with GEN's page1.xml (master ids mapped by NameU)
  com_page_in_gen             GEN package with COM's page1.xml
Then run the UI steps (e.g. `ins:1:above;del:3`) on a copy of each and note PASS / FAIL."""
from __future__ import annotations

import copy
import pathlib
import sys
import xml.etree.ElementTree as ET

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from themed_bisect import V, _parts, _ser, _transplant, _write  # noqa: E402

VIEW = ("ViewScale", "ViewCenterX", "ViewCenterY")


def _page_el(pages_root):
    return pages_root.find(V + "Page")


def _pagesheet_from(dst: dict, src: dict) -> dict:
    d, s = ET.fromstring(dst["visio/pages/pages.xml"]), ET.fromstring(src["visio/pages/pages.xml"])
    dp, sp = _page_el(d), _page_el(s)
    dp.remove(dp.find(V + "PageSheet"))
    dp.insert(0, copy.deepcopy(sp.find(V + "PageSheet")))
    out = dict(dst)
    out["visio/pages/pages.xml"] = _ser(d)
    return out


def _view_from(dst: dict, src: dict) -> dict:
    out = dict(dst)
    d, s = ET.fromstring(dst["visio/pages/pages.xml"]), ET.fromstring(src["visio/pages/pages.xml"])
    for a in VIEW:
        if _page_el(s).get(a) is not None:
            _page_el(d).set(a, _page_el(s).get(a))
    out["visio/pages/pages.xml"] = _ser(d)
    if "visio/windows.xml" in dst and "visio/windows.xml" in src:
        dw, sw = ET.fromstring(dst["visio/windows.xml"]), ET.fromstring(src["visio/windows.xml"])
        dwin, swin = dw.find(V + "Window"), sw.find(V + "Window")
        for a in VIEW:
            if swin.get(a) is not None:
                dwin.set(a, swin.get(a))
        out["visio/windows.xml"] = _ser(dw)
    return out


def _control(p: dict) -> dict:
    out = dict(p)
    for n in ("visio/pages/pages.xml", "visio/pages/page1.xml", "visio/windows.xml"):
        if n in p:
            out[n] = _ser(ET.fromstring(p[n]))
    return out


def make(com: str, gen: str, outdir: str) -> None:
    out = pathlib.Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    c, g = _parts(com), _parts(gen)
    variants = {
        "com_control": _control(c),
        "gen_control": _control(g),
        "gen_pagesheet_from_com": _pagesheet_from(g, c),
        "com_pagesheet_from_gen": _pagesheet_from(c, g),
        "gen_view_from_com": _view_from(g, c),
        "com_view_from_gen": _view_from(c, g),
        "gen_page_in_com": _transplant(g["visio/pages/page1.xml"], g, c),
        "com_page_in_gen": _transplant(c["visio/pages/page1.xml"], c, g),
    }
    for name, parts in variants.items():
        _write(parts, out / f"{name}.vsdx")
        print(out / f"{name}.vsdx")


if __name__ == "__main__":
    {"make": make}[sys.argv[1]](*sys.argv[2:])
