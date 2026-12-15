"""Builds the 8-page pulse synchronizer example proof in OUR OWN headless Visio instance and delivers it (document + stencil).

    python -m tests.fixtures.acceptance.deliver [--target <path>] [--overwrite]

Flow: Visio.InvisibleApp (own process, proven by the Temp sidecar) -> blank doc in a Temp STAGE folder next to a copy of
`visiowork.vssx` -> proof.build_pages (document stays Saved=False) -> `fixture.ps1 -Cmd deliver` (docks the stage stencil, SaveAs
into the stage folder: the saved workspace holds the stencil by its RELATIVE path, then quits our instance) -> verify the stage pair
by reopening it from a second Temp folder (`-Cmd opencheck`: stencil auto-docks, all pages present) -> publish the two files
(document + `visiowork.vssx`) to the target folder.
Nothing is written to the target folder before the stage pair verified.  The target must not exist unless --overwrite is given,
and a Visio lock file (`~$$<name>.~vsdx` / `~$$visiowork.~vssx`) beside either deliverable stops the run (rc 3) before any Visio
starts.  Only the two deliverables are replaced; nothing else in the folder is opened, modified or removed.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import pathlib
import re
import shutil
import sys
import tempfile
import uuid

from visiowork import com
from visiowork.stencil import build as sbuild

from . import gen_vcd, gen_wavedrom
from . import proof as pf

TARGET_NAME = "pulse_sync_example_proof.vsdx"
EXPECT = ["電路圖", "線上狀態圖", "reset 窮舉表", *gen_wavedrom.NAMES, *gen_vcd.SCENARIOS]


def default_target() -> str:
    """<Windows user profile>\\Downloads\\pulse_sync_example_proof.vsdx (the profile is derived from the Windows Temp path: no hard-coded user)."""
    tmp = com.win_tmp()
    home = tmp.split("\\AppData\\", 1)[0] if "\\AppData\\" in tmp else os.path.expanduser("~")
    return f"{home}\\Downloads\\{TARGET_NAME}"


STENCIL = "visiowork.vssx"


def lock_files(target: str) -> list:
    """Visio lock files (`~$$<name>.~<ext>`) beside the two deliverables (WSL paths)."""
    t = pathlib.Path(target)
    out = []
    for f in (t, t.with_name(STENCIL)):
        out.append(f.with_name(f"~$${f.stem}.~{f.suffix[1:]}"))
    return [str(x) for x in out if x.exists()]


def publish(stage, name: str, target: str) -> int:
    """Publish the verified stage pair: re-check the lock files NOW (the build takes minutes; the user may have opened the files since),
    copy both to tmp names inside the target folder, verify the hashes, then `os.replace` each into place. rc 3 (nothing replaced)
    when a lock appeared."""
    stage = pathlib.Path(stage)
    tgt_sten = str(pathlib.Path(target).with_name(STENCIL))
    locks = lock_files(target)
    if locks:
        print(f"STOP: Visio lock file(s) appeared beside the deliverables before publishing: {locks}", file=sys.stderr)
        return 3
    pairs = [(stage / STENCIL, tgt_sten), (stage / name, target)]
    tmps = []
    try:
        for src, dst in pairs:
            tmp = f"{dst}.{uuid.uuid4().hex[:8]}.tmp"
            tmps.append(tmp)
            shutil.copyfile(src, tmp)
            assert hashlib.sha256(open(src, "rb").read()).digest() == hashlib.sha256(open(tmp, "rb").read()).digest(), tmp
        locks = lock_files(target)
        if locks:
            print(f"STOP: Visio lock file(s) appeared beside the deliverables before publishing: {locks}", file=sys.stderr)
            return 3
        for (_, dst), tmp in zip(pairs, tmps):
            os.replace(tmp, dst)
        tmps = []
    finally:
        for t in tmps:
            if os.path.exists(t):
                os.remove(t)
    return 0


def _check(path, stencil_dir=None) -> str:
    out = pf.ps("-Cmd", "opencheck", "-Path", com.to_win(str(path)), *(["-Row", com.to_win(str(stencil_dir))] if stencil_dir else []))
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--target", default=None, help="the document to create (default: <profile>\\Downloads\\pulse_sync_example_proof.vsdx); visiowork.vssx goes beside it")
    ap.add_argument("--overwrite", action="store_true", help="replace an existing deliverable pair (our own files only)")
    ap.add_argument("--png-dir", help="export the delivered pages (read back from the verified Temp pair) as pNN.png here (Windows or WSL path)")
    a = ap.parse_args(argv)
    a.target = a.target or default_target()
    target = com.to_wsl(a.target)
    tgt_sten = str(pathlib.Path(target).with_name(STENCIL))
    locks = lock_files(target)
    if locks:
        print(f"STOP: Visio lock file(s) beside the deliverables: {locks}", file=sys.stderr)
        return 3
    if not a.overwrite and (os.path.exists(target) or os.path.exists(tgt_sten)):
        print(f"STOP: {a.target} (or its stencil) already exists; not overwriting without --overwrite", file=sys.stderr)
        return 3
    before = pf.visio_pids()
    print(f"VISIO processes before: {len(before)}", flush=True)
    out_dir = pathlib.Path(com.to_wsl(com.win_tmp())) / "acceptance"
    out_dir.mkdir(parents=True, exist_ok=True)
    scratch = out_dir / f"deliver-{uuid.uuid4().hex[:8]}"
    scratch.mkdir()
    stage = scratch / "stage"
    stage.mkdir()
    name = pathlib.Path(target).name
    shutil.copyfile(sbuild.OUT_VSSX, stage / STENCIL)          # the stencil the document is built from, docked beside it
    path = str(scratch / "pulse_sync_example_build.vsdx")
    work = pathlib.Path(tempfile.mkdtemp(prefix="acc-deliver-"))
    mat = pf.make_material(work)
    pid = int(re.search(r"PID (\d+)", pf.ps("-Cmd", "launch", "-Path", com.to_win(path))).group(1))
    delivered = False
    try:
        def step(label):
            s = pf.saved(path)
            print(f"{label}: {s}", flush=True)
            assert "Saved False" in s, f"{label}: document must stay unsaved ({s})"

        st = pf.build_pages(path, mat, scratch, step, read=False)       # page names are verified on the reopened stage copy below
        for k, rc in st.rc.items():
            assert rc in (0, 1) and "status: PASS" in st.out[k], (k, st.out[k])
        print(pf.ps("-Cmd", "deliver", "-Path", com.to_win(path), "-ProcId", str(pid), "-Row", com.to_win(str(stage / name))), flush=True)
        delivered = True
    finally:
        if not delivered:
            pf.ps("-Cmd", "quit", "-Path", com.to_win(path), "-ProcId", str(pid))
        for x in (path, path + ".pid"):
            if os.path.exists(x):
                os.remove(x)
        shutil.rmtree(work, ignore_errors=True)
        if not delivered:
            shutil.rmtree(scratch, ignore_errors=True)
    try:
        after = pf.visio_pids()
        print(f"VISIO processes after: {len(after)} ({'same' if after == before else 'DIFFERENT'})", flush=True)
        assert after <= before, "a Visio instance of ours is still running"
        # verify the STAGE pair from a second Temp folder: relative stencil path must bring the stencil along, all pages present
        chk = scratch / "check"
        chk.mkdir()
        for f in (name, STENCIL):
            shutil.copyfile(stage / f, chk / f)
        shots = pathlib.Path(com.to_wsl(a.png_dir)) if a.png_dir else None
        out = _check(chk / name, shots)
        print(out, flush=True)
        got = out.split("PAGES ", 1)[1].splitlines()[0].split(": ", 1)[1].split("|")
        assert got == EXPECT, got
        assert any(x.lower().endswith("\\" + STENCIL) and str(com.to_win(str(chk))).lower() in x.lower()
                   for x in out.split("STENCILS ", 1)[1].splitlines()[0].split("|")), f"{STENCIL} did not auto-dock from the same folder: {out}"
        # publish: the two deliverables only
        rc = publish(stage, name, target)
        if rc:
            print(f"stage pair kept in {scratch}", file=sys.stderr)
            return rc
        print(f"delivered: {a.target} ({os.path.getsize(target)} bytes), {STENCIL} ({os.path.getsize(tgt_sten)} bytes)", flush=True)
        print(f"VISIO processes after verify: {len(pf.visio_pids())}", flush=True)
        shutil.rmtree(scratch, ignore_errors=True)
    except BaseException:
        print(f"verification failed; stage pair kept in {scratch}", file=sys.stderr)
        raise
    return 0


if __name__ == "__main__":
    sys.exit(main())
