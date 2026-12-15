"""Python wrapper around scripts/com/vw.ps1 (the only code that talks to Visio)."""
from __future__ import annotations

import json
import os
import pathlib
import re
import subprocess
import tempfile
import uuid

from visiowork.model import Document, load_model
from visiowork.ops import Ops

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "com" / "vw.ps1"
_WIN_TMP: list = []


class ComError(RuntimeError):
    """vw.ps1 exited non-zero; the message is its stderr."""


def win_tmp() -> str:
    """Scratch dir (Windows form when on WSL): $VISIOWORK_TMP, else <Windows %TEMP%>\\visiowork, else the local temp dir.
    Resolved lazily (never at import) and cached."""
    if os.environ.get("VISIOWORK_TMP"):
        return os.environ["VISIOWORK_TMP"]
    if not _WIN_TMP:
        t = ""
        try:
            r = subprocess.run(["cmd.exe", "/c", "echo %TEMP%"], capture_output=True, cwd="/mnt/c", timeout=30)
            t = r.stdout.decode("utf-8", "replace").strip() if r.returncode == 0 else ""
        except (OSError, subprocess.SubprocessError):
            t = ""
        if not t or "%" in t or not _is_win(t):
            _WIN_TMP.append(os.path.join(tempfile.gettempdir(), "visiowork"))
        else:
            _WIN_TMP.append(t.rstrip("\\") + "\\visiowork")
    return _WIN_TMP[0]


_MNT = re.compile(r"^/mnt/([a-zA-Z])(?:/(.*))?$")
_DRIVE = re.compile(r"^([a-zA-Z]):(?:[\\/](.*))?$")


def _wslpath(flag: str, p: str) -> str:
    # pure-Python mapping for the common /mnt/<drive> <-> <drive>:\ case (no wslpath needed); wslpath for the rest (\\wsl$ ...)
    if flag == "-w" and (m := _MNT.match(p)):
        return f"{m.group(1).upper()}:\\" + (m.group(2) or "").replace("/", "\\")
    if flag == "-u" and (m := _DRIVE.match(p)):
        return f"/mnt/{m.group(1).lower()}" + ("/" + m.group(2).replace("\\", "/") if m.group(2) else "")
    try:
        r = subprocess.run(["wslpath", flag, p], capture_output=True, text=True)
    except FileNotFoundError:
        raise ValueError(f"cannot translate {p!r}: wslpath not available (not running under WSL)")
    if r.returncode != 0:
        raise ValueError(f"wslpath {flag} failed for {p!r}: {r.stderr.strip()}")
    return r.stdout.strip()


def _is_win(p: str) -> bool:
    return len(p) > 2 and p[1] == ":" and p[2] in "\\/" or p.startswith("\\\\")


def to_win(p: str) -> str:
    """WSL path -> Windows path (idempotent for paths that already are Windows paths)."""
    return p if _is_win(p) else _wslpath("-w", p)


def to_wsl(p: str) -> str:
    """Windows path -> WSL path (idempotent for paths that already are WSL paths)."""
    return _wslpath("-u", p) if _is_win(p) else p


def _tmpdir() -> str:
    d = to_wsl(win_tmp())
    os.makedirs(d, exist_ok=True)
    return d


def _timeout() -> float:
    return float(os.environ.get("VISIOWORK_COM_TIMEOUT", "3600"))


_RECOVERY_LINE = re.compile(r"^<[^>]*>([^|]*)\|([^|]*)")


_COPY_NAME = re.compile(r"^VSO[^\\]*\.vs.m$", re.IGNORECASE)


def recovery_copy_ok(copy: str, visio_dir: str) -> bool:
    """A recovery copy may be deleted only when it is VSO*.vs?m directly inside the Visio dir (Windows paths, case-insensitive)."""
    c = copy.replace("/", "\\")
    d, _, name = c.rpartition("\\")
    return bool(copy) and d.lower() == visio_dir.replace("/", "\\").rstrip("\\").lower() and bool(_COPY_NAME.match(name))


def scrub_recovery_text(text: str, root: str) -> tuple:
    """Drop every AutoRecover11.ini line whose document path lies under `root` (case-insensitive, either slash); keep the rest
    byte-identical (line endings included). Entry form `<n>doc|copy|flag`; the document path is the first field.
    Returns (new_text, number_removed); `scrub_recovery_text2` also returns the recovery-copy paths."""
    t, n, _ = scrub_recovery_text2(text, root)
    return t, n


def scrub_recovery_text2(text: str, root: str) -> tuple:
    """Like scrub_recovery_text, returning (new_text, number_removed, [recovery copy paths of the removed entries])."""
    base = root.replace("/", "\\").rstrip("\\").lower() + "\\"
    kept, n, copies = [], 0, []
    for ln in text.splitlines(keepends=True):
        m = _RECOVERY_LINE.match(ln)
        if m and m.group(1).replace("/", "\\").lower().startswith(base):
            n += 1
            if m.group(2):
                copies.append(m.group(2))
        else:
            kept.append(ln)
    return "".join(kept), n, copies


_RECOVERY_INI: list = []


def recovery_ini() -> str:
    """WSL path of the current user's Visio AutoRecover11.ini ('' when %LOCALAPPDATA% cannot be resolved)."""
    if os.environ.get("VISIOWORK_RECOVERY_INI"):
        return os.environ["VISIOWORK_RECOVERY_INI"]
    if not _RECOVERY_INI:
        d = ""
        try:
            r = subprocess.run(["cmd.exe", "/c", "echo %LOCALAPPDATA%"], capture_output=True, cwd="/mnt/c", timeout=30)
            d = r.stdout.decode("utf-8", "replace").strip() if r.returncode == 0 else ""
        except (OSError, subprocess.SubprocessError):
            d = ""
        _RECOVERY_INI.append(to_wsl(d.rstrip("\\") + "\\Microsoft\\Visio\\AutoRecover11.ini") if d and "%" not in d and _is_win(d) else "")
    return _RECOVERY_INI[0]


def scrub_recovery() -> int:
    """Remove this plugin's own entries (documents under win_tmp()) from Visio's Document Recovery list, so an instance that ended
    abnormally never makes the user click through 'don't save' prompts. Other entries are kept byte-identical. Returns the count removed
    (0 when the file is missing). Never raises."""
    try:
        ini = recovery_ini()
        if not ini or not os.path.isfile(ini):
            return 0
        with open(ini, "rb") as f:
            raw = f.read()
        text, n, copies = scrub_recovery_text2(raw.decode("utf-8", "surrogateescape"), win_tmp())
        if n:
            try:
                vdir = to_win(os.path.dirname(os.path.abspath(ini))) if copies else ""
            except ValueError:          # not under WSL (no wslpath): the copies' folder cannot be checked, so none is deleted
                copies, vdir = [], ""
            for c in copies:
                if recovery_copy_ok(c, vdir):
                    try:
                        os.remove(to_wsl(c))
                    except (OSError, ValueError):
                        pass
            tmp = ini + f".vw{uuid.uuid4().hex[:6]}.tmp"
            with open(tmp, "wb") as f:
                f.write(text.encode("utf-8", "surrogateescape"))
            os.replace(tmp, ini)
        return n
    except (OSError, ValueError):
        return 0


def _run(cmd: str, path: str, *extra: str) -> None:
    try:
        _run_ps(cmd, path, *extra)
    finally:
        scrub_recovery()


def _run_ps(cmd: str, path: str, *extra: str) -> None:
    args = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
            to_win(str(SCRIPT)), "-Cmd", cmd, "-Path", to_win(path), *extra]
    try:
        r = subprocess.run(args, capture_output=True, timeout=_timeout())
    except subprocess.TimeoutExpired:
        raise ComError(f"vw.ps1 {cmd} timed out after {_timeout():g} s (VISIOWORK_COM_TIMEOUT); Visio may still be working: "
                       "check for a modal dialog in the Visio instance")
    if r.returncode != 0:
        err = r.stderr.decode("utf-8", "replace").strip() or r.stdout.decode("utf-8", "replace").strip()
        raise ComError(f"vw.ps1 {cmd} failed (exit {r.returncode}): {err}")


def attach(path: str) -> None:
    _run("attach", path)


def read(path: str, page: int | None = None) -> Document:
    """Whole document, or only page `page` (1-based; a read costs ~0.08 s per shape, so a post-write audit reads just its page)."""
    out = os.path.join(_tmpdir(), f"read-{uuid.uuid4().hex}.json")
    try:
        _run("read", path, "-Out", to_win(out), *(["-OnlyPage", str(page)] if page else []))
        if not os.path.exists(out):
            raise ComError("vw.ps1 read produced no output")
        return load_model(out)
    finally:
        if os.path.exists(out):
            os.remove(out)


def page_names(path: str) -> list:
    """Names of every page, in order (no shape is read: cheap, for link-target checks)."""
    out = os.path.join(_tmpdir(), f"pages-{uuid.uuid4().hex}.json")
    try:
        _run("pages", path, "-Out", to_win(out))
        if not os.path.exists(out):
            raise ComError("vw.ps1 pages produced no output")
        with open(out, encoding="utf-8-sig") as f:
            return list(json.load(f)["names"])
    finally:
        if os.path.exists(out):
            os.remove(out)


def apply(path: str, ops: Ops, page: int = 1) -> dict:
    """Execute the ops; returns {ref: shape_id} for drop/connect. Integer shape ids refer to `page`."""
    d = _tmpdir()
    f_ops = os.path.join(d, f"ops-{uuid.uuid4().hex}.json")
    f_out = os.path.join(d, f"apply-{uuid.uuid4().hex}.json")
    try:
        with open(f_ops, "w", encoding="utf-8") as f:
            f.write(ops.to_json())
        _run("apply", path, "-Ops", to_win(f_ops), "-Out", to_win(f_out), "-Page", str(page))
        if not os.path.exists(f_out):
            raise ComError("vw.ps1 apply produced no output")
        with open(f_out, encoding="utf-8-sig") as f:
            return json.load(f)
    finally:
        for x in (f_ops, f_out):
            if os.path.exists(x):
                os.remove(x)


def export_png(path: str, page: int, out: str) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    _run("export", path, "-Page", str(page), "-Png", to_win(os.path.abspath(out)))
    return out


def finalize(src: str, out: str, page: int = 1, png: str | None = None) -> None:
    """A package the vsdx backend generated -> one headless Visio open (RecalcDocument) -> heal -> SaveAs `out` (-> PNG of `page`).
    Refused when `src` or `out` is open in Visio."""
    extra = ["-Out", to_win(os.path.abspath(out)), "-Page", str(page)]
    if png:
        os.makedirs(os.path.dirname(os.path.abspath(png)), exist_ok=True)
        extra += ["-Png", to_win(os.path.abspath(png))]
    _run("finalize", src, *extra)
