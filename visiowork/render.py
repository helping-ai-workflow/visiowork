"""A page of a .vsdx drawn by LibreOffice: a SECOND OPINION beside `preview`, from a reader that is not Visio and not this plugin.

`preview` draws what the document model means, with this plugin's own code: it cannot see a file that is wrong for other readers.
LibreOffice (libvisio) reads the stored XML only: the cached values, the geometry rows, the masters behind the relationship ids. It
evaluates no formula. What it draws is therefore what the file says without Visio, which is the point; it is NOT what Visio shows:

* a dynamic connector whose routing is left to Visio (a grid block page, a schematic) is drawn along the path the generator stored, which
  Visio may route differently (in a file made by 0.11.0 or earlier a grid page's connectors lie in the page corner);
* no line jumps, no theme effects, its own text metrics and line breaks, and the fonts of the machine it runs on (a CJK glyph needs a
  CJK font installed there).

    render(doc, page, out_png, dpi=100)        # soffice --convert-to pdf, then pdftoppm for the page

Two things libvisio 0.1.7 (the version LibreOffice 24.2 ships) misreads in files Visio itself saves are corrected in the temporary
copy that is rendered, never in the document (`raw=True` renders the file as it is):

* `TextBkgnd` = 0 is Visio's "no text background"; libvisio fills the text box with colour 0 (black). The cell is dropped.
* an instance with an EMPTY text (`<Text/>`, what Visio stores when a shape's text was cleared) shows its master's placeholder text.
  The copy hides that text (HideText).
* a Geometry section an instance DELETES from its master (`<Section N="Geometry" IX="n" Del="1"/>`: a shape that draws its own
  path, like a block diagram's port symbol) is still drawn from the master. The copy hides it (NoShow) instead.

Needs `soffice` (or `libreoffice`) and `pdftoppm` (poppler) on PATH: `Unavailable` says which one is missing. Nothing else in the
package imports this module."""
from __future__ import annotations

import pathlib
import shutil
import subprocess
import tempfile
import zipfile
import xml.etree.ElementTree as ET

from visiowork.vsdx.xml import V, find_cell, get_text, iter_shapes

TIMEOUT = 180          # seconds for one LibreOffice conversion (a cold start with a new profile takes a few seconds)


class Unavailable(RuntimeError):
    """LibreOffice or pdftoppm is not installed: there is no second renderer on this machine."""


class RenderError(RuntimeError):
    """LibreOffice ran and produced no picture of the page."""


def soffice() -> str | None:
    """The LibreOffice binary on PATH (`soffice`, else `libreoffice`), or None."""
    return shutil.which("soffice") or shutil.which("libreoffice")


def available() -> bool:
    return soffice() is not None and shutil.which("pdftoppm") is not None


def _tools() -> tuple:
    so, pp = soffice(), shutil.which("pdftoppm")
    if so is None:
        raise Unavailable("LibreOffice is not installed (no `soffice` or `libreoffice` on PATH): `render` needs it to draw the page. "
                          "Install LibreOffice Draw, or use `preview` (the plugin's own approximation, no LibreOffice)")
    if pp is None:
        raise Unavailable("`pdftoppm` is not installed (poppler-utils): `render` needs it to turn LibreOffice's PDF into a PNG")
    return so, pp


def _page_parts(z: zipfile.ZipFile) -> list:
    """The page parts in page order (pages.xml order = Visio's page index = LibreOffice's PDF page order)."""
    rid = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
    rels = ET.fromstring(z.read("visio/pages/_rels/pages.xml.rels"))
    target = {r.get("Id"): r.get("Target") for r in rels}
    out = []
    for p in ET.fromstring(z.read("visio/pages/pages.xml")).findall(V + "Page"):
        rel = p.find(V + "Rel")
        if rel is not None and rel.get(rid) in target:
            out.append(("visio/pages/" + target[rel.get(rid)], p.get("Background") == "1"))
    return out


def normalise_page(xml: bytes) -> bytes:
    """The page XML with what libvisio 0.1.7 misreads corrected (see the module docstring)."""
    root = ET.fromstring(xml)
    changed = False
    for s in iter_shapes(root):
        c = find_cell(s, "TextBkgnd")
        if c is not None and (c.get("V") or "").strip() in ("0", "0.0"):
            s.remove(c)
            changed = True
        if s.find(V + "Text") is not None and not (get_text(s) or "").strip() and find_cell(s, "HideText") is None:
            s.insert(0, ET.Element(V + "Cell", {"N": "HideText", "V": "1"}))
            changed = True
        for sec in s.findall(V + "Section"):
            if sec.get("N") == "Geometry" and sec.get("Del") == "1":
                del sec.attrib["Del"]
                ET.SubElement(sec, V + "Cell", {"N": "NoShow", "V": "1"})
                changed = True
    return ET.tostring(root, encoding="utf-8", xml_declaration=True) if changed else xml


def _copy(src: pathlib.Path, dst: pathlib.Path, raw: bool) -> list:
    with zipfile.ZipFile(src) as z:
        pages = _page_parts(z)
        names = {p for p, _ in pages}
        with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as o:
            for i in z.infolist():
                data = z.read(i.filename)
                o.writestr(i, normalise_page(data) if (not raw and i.filename in names) else data)
    return pages


def render(doc, page: int, out, dpi: float = 100.0, raw: bool = False) -> str:
    """Write LibreOffice's picture of page `page` (1-based, Visio's page index) of `doc` to the PNG `out`."""
    src, out = pathlib.Path(doc), pathlib.Path(out)
    if not src.is_file():
        raise ValueError(f"{doc}: no such file")
    if out.suffix.lower() != ".png":
        raise ValueError(f"{out}: render writes a .png")
    so, pp = _tools()
    with tempfile.TemporaryDirectory(prefix="visiowork-render-") as td:
        tmp = pathlib.Path(td)
        work = tmp / ("page" + src.suffix.lower())
        try:
            pages = _copy(src, work, raw)
        except (zipfile.BadZipFile, KeyError, ET.ParseError) as e:
            raise ValueError(f"{doc}: not a .vsdx package LibreOffice's page order can be read from ({e})") from e
        if not 1 <= page <= len(pages):
            raise ValueError(f"{doc}: no page {page} (the document has {len(pages)})")
        if pages[page - 1][1]:
            raise ValueError(f"{doc}: page {page} is a background page: LibreOffice draws it behind its foreground pages only")
        k = sum(1 for _, bg in pages[:page] if not bg)          # background pages are not pages of the PDF
        # a profile of its own: no clash with a running LibreOffice or with a second render at the same time
        cmd = [so, f"-env:UserInstallation={(tmp / 'profile').as_uri()}", "--headless", "--norestore", "--convert-to", "pdf",
               "--outdir", str(tmp), str(work)]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=TIMEOUT)
        except subprocess.TimeoutExpired as e:
            raise RenderError(f"LibreOffice did not finish converting {src.name} within {TIMEOUT} s") from e
        pdf = work.with_suffix(".pdf")
        if not pdf.is_file():
            raise RenderError(f"LibreOffice could not convert {src.name}: {(r.stderr or r.stdout).strip()[-300:] or 'no output'}")
        stem = tmp / "out"
        r = subprocess.run([pp, "-png", "-r", f"{float(dpi):g}", "-f", str(k), "-l", str(k), "-singlefile", str(pdf), str(stem)],
                           capture_output=True, text=True, timeout=TIMEOUT)
        png = stem.with_suffix(".png")
        if r.returncode != 0 or not png.is_file():
            raise RenderError(f"LibreOffice's PDF of {src.name} has no page {k}: {r.stderr.strip()[-300:] or 'pdftoppm wrote nothing'}")
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(png, out)
    return str(out)


__all__ = ["render", "available", "soffice", "normalise_page", "Unavailable", "RenderError", "TIMEOUT"]
