"""The CLI's `--via vsdx` path: generate NEW pages into a .vsdx file, then (where Windows Visio is reachable) let Visio open it once.

    doc = open_doc(path)                  # the file, or a new document from the template when it does not exist yet
    pg = target_page(doc, n)              # must exist and be empty: the generator never draws over shapes
    ... Backend(doc).apply(ops, n); be.finish()
    res = write(doc, path, n, png)        # package -> (Visio: open / RecalcDocument / heal / SaveAs / PNG)

A document open in Visio (the user's or anyone's) is never rewritten: `assert_closed` refuses before anything is generated, and the
Visio step checks again. Without Visio (Linux, CI, VISIOWORK_NO_VISIO=1) the generated package is the output: Visio recalculates it
when it is first opened (RecalcDocument), and the values only Visio computes (connector routes, the wave lanes' derived cells) are
not there yet, so the audit and the PNG wait for that step."""
from __future__ import annotations

import os
import pathlib
import shutil
from dataclasses import dataclass

import zipfile

from visiowork.vsdx.package import ROOT, STENCIL_FILE, Doc, Page, with_stencil_window

STENCIL = ROOT / "stencil" / STENCIL_FILE


class DocumentOpen(ValueError):
    """The target document is open in Visio: the generator must not rewrite it."""


def lock_file(path) -> pathlib.Path:
    """Visio's owner file next to an open document: ~$$<stem>.~vsdx."""
    p = pathlib.Path(path)
    return p.with_name("~$$" + p.stem + ".~vsdx")


def assert_closed(path) -> None:
    if lock_file(path).exists():
        raise DocumentOpen(f"{path} is open in Visio (lock file {lock_file(path).name}): close it, or draw into it with --via com")


def visio_available() -> bool:
    if os.environ.get("VISIOWORK_NO_VISIO"):
        return False
    return shutil.which("powershell.exe") is not None


def open_doc(path) -> Doc:
    p = pathlib.Path(path)
    if p.suffix.lower() != ".vsdx":
        raise ValueError(f"{path}: --via vsdx writes .vsdx files only (use --via com for {p.suffix or 'this file'})")
    assert_closed(p)
    return Doc(p, existing=True) if p.exists() else Doc()


def target_page(doc: Doc, index: int) -> Page:
    pg = doc.page(index)
    if pg.frozen:
        raise ValueError(f"page {index} ({pg.name}) already has shapes: --via vsdx only generates NEW pages "
                         "(add one with `page add`, or draw into this one with --via com)")
    return pg


@dataclass
class Result:
    path: str
    finalized: bool          # Visio opened, recalculated, healed and saved it
    png: str | None


def write(doc: Doc, path, page: int = 1, png: str | None = None, finalize: bool | None = None) -> Result:
    """Write the package to `path`. With Visio: generate into a staging file next to it, then Visio saves it as `path`."""
    p = pathlib.Path(path).resolve()
    assert_closed(p)
    if finalize is None:
        finalize = visio_available()
    place_stencil(p)
    from visiowork.vsdx.recalc import recalc
    recalc(doc)                  # the file must read right as stored: evaluated values, geometry, connector routes
    if not finalize:
        doc.save(p)
        return Result(str(p), False, None)
    from visiowork import com
    stage = p.with_name(f".{p.stem}.visiowork-gen.vsdx")
    doc.save(stage)
    try:
        com.finalize(str(stage), str(p), page, png)
    finally:
        if stage.exists():
            stage.unlink()
    dock_stencil(p)              # Visio's SaveAs rewrites windows.xml (an invisible Visio has no Shapes pane, or saves its own path)
    return Result(str(p), True, png)


def place_stencil(path) -> pathlib.Path | None:
    """A copy of visiowork.vssx next to the drawing, so the docked stencil window (Document='visiowork.vssx') finds it. An existing
    file of that name is left alone (the user's own copy)."""
    dst = pathlib.Path(path).resolve().with_name(STENCIL_FILE)
    if dst.exists() or not STENCIL.exists():
        return None
    shutil.copyfile(STENCIL, dst)
    return dst


def dock_stencil(path) -> None:
    """Rewrite visio/windows.xml of a saved .vsdx so the visiowork stencil is docked in the Shapes pane (package.with_stencil_window)."""
    p = pathlib.Path(path)
    with zipfile.ZipFile(p) as z:
        if "visio/windows.xml" not in z.namelist():
            return
        items = [(i, z.read(i.filename)) for i in z.infolist()]
    tmp = p.with_name(p.name + ".tmp")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        for info, data in items:
            z.writestr(info, with_stencil_window(data) if info.filename == "visio/windows.xml" else data)
    os.replace(tmp, p)


__all__ = ["DocumentOpen", "assert_closed", "lock_file", "open_doc", "target_page", "visio_available", "write", "Result",
           "place_stencil", "dock_stencil"]
