"""Privacy guard: the public repo never carries a consumer's design (2026-12-15).

visiowork was first built in a private repo while drawing one consumer's IP: its tests, CHANGELOG, skill
docs and fixture drawings named that consumer's in-house IP blocks and copied block names from its design.
The public repo was rebuilt from one clean, de-identified commit. Two layers keep it from happening again:

- Rules that run everywhere (CI included): what may be tracked at all, where images may live, which e-mail
  addresses, and no in-house IP name (the R?_ prefixed names of the consumer libraries) in any tracked text
  -- including the XML inside .vsdx / .vssx files.
- A check that runs where a consumer checkout exists (VISIOWORK_CONSUMERS, a ':'-separated list of paths;
  default ../rt-ip-verify): every module name declared in the consumer's rtl/*.sv and every IP name in its
  docs/ip_class.yaml is derived from the consumer itself and must appear in no tracked file. The list is never
  written into the repo -- that would be the leak. Where no consumer exists the test reports skipped, not
  passed.
"""
import io
import os
import pathlib
import re
import subprocess
import zipfile

import pytest
import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
CONSUMERS = [pathlib.Path(p) for p in os.environ.get("VISIOWORK_CONSUMERS", str(ROOT.parent / "rt-ip-verify")).split(os.pathsep) if p]

FORBIDDEN_DIRS = ("docs/superpowers/", ".superpowers/", "out/", "work/", ".worktrees/")
IMAGE_DIRS = ("stencil/", "tests/fixtures/")
IMAGE = re.compile(r"\.(png|jpe?g|gif|webp|svg|ico|bmp)$", re.I)
ZIPPED = re.compile(r"\.(vsdx|vssx|vstx)$", re.I)
BINARY = re.compile(r"\.(png|jpe?g|gif|webp|ico|bmp|woff2?|ttf|otf|pdf|zip|gz)$", re.I)
IN_HOUSE = re.compile(r"(?<![A-Za-z0-9_])R[TW]_[A-Za-z0-9_]+")
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b")
EMAIL_OK = re.compile(r"(^git@github\.com$|@users\.noreply\.github\.com$|@example\.(com|org)$|\.example$|^noreply@anthropic\.com$)")


def tracked(root=ROOT):
    """Tracked files AND files git would add (untracked, not ignored): a new file is checked before it is committed."""
    out = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"],
                         cwd=root, capture_output=True, text=True, check=True).stdout
    return sorted({f for f in out.splitlines() if f and (pathlib.Path(root) / f).is_file()})


def texts(root=ROOT):
    """(name, text) of every tracked text file, and of every XML part inside a tracked .vsdx / .vssx."""
    for f in tracked(root):
        p = pathlib.Path(root) / f
        if ZIPPED.search(f):
            with zipfile.ZipFile(io.BytesIO(p.read_bytes())) as z:
                for part in z.namelist():
                    if part.endswith((".xml", ".rels")):
                        yield f"{f}!{part}", z.read(part).decode("utf-8", "replace")
            continue
        if BINARY.search(f):
            continue
        try:
            yield f, p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, FileNotFoundError):
            continue


def test_no_forbidden_paths():
    bad = [f for f in tracked() if f.startswith(FORBIDDEN_DIRS)]
    assert not bad, f"consumer / working-state files tracked: {bad}"


def test_images_only_where_allowed():
    bad = [f for f in tracked() if IMAGE.search(f) and not f.startswith(IMAGE_DIRS)]
    assert not bad, f"images outside {IMAGE_DIRS}: {bad}"


def test_no_email_but_placeholders():
    bad = [(f, m) for f, t in texts() for m in set(EMAIL.findall(t)) if not EMAIL_OK.search(m)]
    assert not bad, f"e-mail addresses: {bad}"


def test_no_in_house_ip_name():
    """No R?_ prefixed in-house IP name anywhere, fixture drawings included: examples use made-up names."""
    bad = [(f, sorted(set(IN_HOUSE.findall(t)))[:5]) for f, t in texts() if IN_HOUSE.search(t)]
    assert not bad, f"in-house IP names (use made-up names such as pulse_a / xfer_b): {bad}"


def consumer_names(consumer: pathlib.Path) -> set:
    """Identifying names of one consumer, derived from the consumer itself: its RTL module names and its IP registry."""
    names = set()
    for sv in (consumer / "rtl").glob("*.sv"):
        names |= set(re.findall(r"^\s*(?:module|interface|package)\s+(\w+)", sv.read_text(errors="replace"), re.M))
    reg = consumer / "docs" / "ip_class.yaml"
    if reg.is_file():
        data = yaml.safe_load(reg.read_text()) or {}
        names |= {str(k) for k in (data.get("ips", data) if isinstance(data, dict) else {})}
    return {n for n in names if len(n) >= 5 and "_" in n}       # generic short words are not identifying


def test_no_consumer_name():
    present = [c for c in CONSUMERS if (c / "rtl").is_dir()]
    if not present:
        pytest.skip(f"no consumer checkout at {[str(c) for c in CONSUMERS]} (set VISIOWORK_CONSUMERS): consumer names not checked")
    names = set().union(*(consumer_names(c) for c in present))
    assert names, "consumer found but no names derived: the derivation is broken"
    pat = re.compile(r"(?<![A-Za-z0-9_])(" + "|".join(sorted(map(re.escape, names), key=len, reverse=True)) + r")(?![A-Za-z0-9_])")
    bad = [(f, sorted(set(pat.findall(t)))[:5]) for f, t in texts() if pat.search(t)]
    assert not bad, f"{len(bad)} files carry a consumer's name (the names are not listed here on purpose): {[f for f, _ in bad]}"


def test_the_guard_sees_a_new_file_and_a_drawing(tmp_path):
    """The guard reads untracked files and the XML inside drawings (a leak in a .vsdx is a leak)."""
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    fake_a, fake_b = "R" + "T_secret_ip", "R" + "W_other_ip"     # built at run time: this file must pass its own guard
    (tmp_path / "note.md").write_text(f"drawn from {fake_a}\n")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("visio/pages/page1.xml", f"<Text>{fake_b}</Text>")
    (tmp_path / "d.vsdx").write_bytes(buf.getvalue())
    found = {f for f, t in texts(tmp_path) if IN_HOUSE.search(t)}
    assert found == {"note.md", "d.vsdx!visio/pages/page1.xml"}
