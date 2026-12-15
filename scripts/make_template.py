#!/usr/bin/env python3
"""Build stencil/template.vsdx: a blank .vsdx whose document stencil holds every visiowork master (needs Windows Visio via WSL).

    python3 scripts/make_template.py [--out stencil/template.vsdx]

Runs scripts/com/template.ps1 in an own headless Visio (InvisibleApp, reaped by pid + creation-time proof), checks the saved
package lists every master of stencil/visiowork.vssx, strips the Office user name, and records the stencil spec hash in
stencil/template.vsdx.spec.sha256 (same scheme as stencil/visiowork.vssx.spec.sha256). tests/unit/test_template.py compares that
hash with the stencil sources, so a stale template is detected without Visio."""
from __future__ import annotations

import argparse
import os
import pathlib
import shutil
import subprocess
import sys
import uuid
import zipfile
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from visiowork import com  # noqa: E402
from visiowork.stencil import build  # noqa: E402

OUT = ROOT / "stencil" / "template.vsdx"
PS1 = ROOT / "scripts" / "com" / "template.ps1"


def master_names(vsdx) -> list:
    """NameU of every master in the package's document stencil."""
    with zipfile.ZipFile(vsdx) as z:
        root = ET.fromstring(z.read("visio/masters/masters.xml"))
    return [m.get("NameU") for m in root.findall("{http://schemas.microsoft.com/office/visio/2012/main}Master")]


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(OUT))
    a = ap.parse_args(argv)
    want = sorted(m.name for m in build.expand(build.load_sources()))
    vssx = build.local_vssx()
    tmp = os.path.join(com._tmpdir(), f"template-{uuid.uuid4().hex[:8]}.vsdx")
    try:
        r = subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", com.to_win(str(PS1)),
                            "-Stencil", vssx, "-Out", com.to_win(tmp)], capture_output=True, timeout=900)
        out = r.stdout.decode("utf-8", "replace")
        print(out.strip())
        if r.returncode != 0:
            raise SystemExit(f"template.ps1 failed: {r.stderr.decode('utf-8', 'replace')}")
        got = sorted(master_names(tmp))
        if got != want:
            raise SystemExit(f"template masters differ from the stencil sources: missing {sorted(set(want) - set(got))}, extra {sorted(set(got) - set(want))}")
        os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
        shutil.copyfile(tmp, a.out)
        build.scrub_author(a.out)
        h = build.spec_hash()
        pathlib.Path(a.out).with_name(pathlib.Path(a.out).name + ".spec.sha256").write_text(f"{h}  {pathlib.Path(a.out).name}\n", encoding="utf-8")
        print(f"wrote {a.out}: {len(got)} masters, spec hash {h}")
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


if __name__ == "__main__":
    main()
