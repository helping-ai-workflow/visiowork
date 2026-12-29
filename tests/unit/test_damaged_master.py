"""A master that a page uses and that is missing from the document, or empty: `check` and `audit` report it (C014) on every kind of page, never
stop on it and never pass; nothing is written into such a file. Relationship targets written as absolute part names, when a page is added."""
import functools
import io
import pathlib
import re
import subprocess
import sys
import tempfile
import zipfile
import xml.etree.ElementTree as ET

import pytest
import yaml
from hand_page import HandDoc

from visiowork import audit
from visiowork.__main__ import main
from visiowork.check import check
from visiowork.vsdx.effective import Package
from visiowork.vsdx.xml import PRNS, RID, V

ROOT = pathlib.Path(__file__).resolve().parents[2]
SKILLS = ROOT / "skills"
WAVE = """{signal:[{name:'clk',wave:'p.......'},{name:'data',wave:'x=.=.x..',data:['s0','s1'],node:'.a......'},
{name:'req',wave:'0.1..0..',phase:1,lead:'0',node:'..b.....'}],edge:['a~>b setup'],
visiowork:{title:'pulse_a',spans:[{lanes:['data','req'],start:2,end:5,label:'window',color:'#fc0'}]}}"""
EXAMPLES = ("block", "schem", "wave")


@pytest.fixture(autouse=True)
def _no_visio(monkeypatch):
    monkeypatch.setenv("VISIOWORK_NO_VISIO", "1")


def build(kind: str, doc, page: int = 1) -> list:
    """The command that draws the example of a kind on a page of `doc`."""
    if kind == "wave":
        src = pathlib.Path(doc).with_name("wave.json")
        src.write_text(WAVE, encoding="utf-8")
        return ["wave", "import", "--wavedrom", str(src), "--doc", str(doc), "--page", str(page), "--check", "warn"]
    spec = {"block": SKILLS / "drawing-block-diagram" / "example-small.yaml", "schem": SKILLS / "drawing-logic-schematic" / "example-sync2.yaml"}[kind]
    return [kind, "build", "--spec", str(spec), "--doc", str(doc), "--page", str(page), "--via", "vsdx", "--check", "warn"]


@functools.lru_cache(maxsize=None)
def example(kind: str) -> bytes:
    with tempfile.TemporaryDirectory() as t:
        f = pathlib.Path(t) / "e.vsdx"
        assert main(["page", "add", "--via", "vsdx", "--doc", str(f), "--name", "Overview", "--width", "17", "--height", "11"]) == 0
        assert main(build(kind, f)) == 0
        return f.read_bytes()


def edited(data: bytes, change) -> bytes:
    """`change(part name, bytes)` -> the new bytes, None to leave the part out."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as z, zipfile.ZipFile(out, "w") as o:
        for n in z.namelist():
            b = change(n, z.read(n))
            if b is not None:
                o.writestr(n, b)
    return out.getvalue()


def master_parts(data: bytes) -> dict:
    """{NameU: (id, part name)}."""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        rel = {r.get("Id"): r.get("Target") for r in ET.fromstring(z.read("visio/masters/_rels/masters.xml.rels"))}
        return {m.get("NameU"): (m.get("ID"), "visio/masters/" + rel[m.find(V + "Rel").get(RID)])
                for m in ET.fromstring(z.read("visio/masters/masters.xml")).findall(V + "Master")}


HOW = ("no shapes", "empty shapes", "not listed", "no part")


def damaged(data: bytes, name: str, how: str) -> bytes:
    """The document with the master `name` emptied (two ways), taken from masters.xml, or without its part."""
    part = master_parts(data)[name][1]

    def change(n, b):
        if n == part:
            if how == "no part":
                return None
            if how != "not listed":
                root = ET.fromstring(b)
                box = root.find(V + "Shapes")
                if how == "no shapes":
                    root.remove(box)
                else:
                    for s in list(box):
                        box.remove(s)
                return ET.tostring(root)
        if n == "visio/masters/masters.xml" and how == "not listed":
            root = ET.fromstring(b)
            root.remove(next(m for m in root if m.get("NameU") == name))
            return ET.tostring(root)
        return b
    return edited(data, change)


def users(data: bytes, page: int = 1) -> dict:
    """{master id: ids of the shapes of the page that name it}."""
    out: dict = {}
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for s in ET.fromstring(z.read(f"visio/pages/page{page}.xml")).iter(V + "Shape"):
            if s.get("Master") is not None:
                out.setdefault(s.get("Master"), []).append(int(s.get("ID")))
    return out


def reports(data: bytes, tmp_path) -> list:
    """The C014 findings of `check` and of `audit --via xml`, after both ended with exit code 1 and said FAIL."""
    f = tmp_path / "d.vsdx"
    f.write_bytes(data)
    out = []
    for args in (["check", "--doc", str(f)], ["audit", "--doc", str(f), "--via", "xml"]):
        r = tmp_path / "r.yaml"
        assert main([*args, "--report", str(r)]) == 1, args[0]
        d = yaml.safe_load(r.read_text(encoding="utf-8"))
        assert d["status"] == "FAIL"
        out.append([v for v in d["violations"] if v["rule"] == "C014"])
    assert out[0] == out[1]
    return out[0]


# ---------------------------------------------------------------- every master of the examples
@pytest.mark.parametrize("how", HOW)
@pytest.mark.parametrize("kind", EXAMPLES)
def test_every_master_of_the_examples_is_missed(kind, how, tmp_path):
    data = example(kind)
    used, seen = users(data), 0
    for name, (mid, _) in master_parts(data).items():
        bad = damaged(data, name, how)
        if mid not in used:
            continue
        seen += 1
        (v,) = reports(bad, tmp_path)
        n = len(used[mid])
        assert v["severity"] == "error" and v["page"] == 1 and v["shape_ids"] and set(v["shape_ids"]) <= set(used[mid]), name
        assert (repr(name) if how != "not listed" else f"ID {mid}") in v["message"] and re.search(rf"\b{n} shape", v["message"]), v["message"]
    assert seen >= 2


@pytest.mark.parametrize("kind", EXAMPLES)
def test_an_undamaged_document_and_an_unused_damaged_master_have_no_such_finding(kind, tmp_path):
    data = example(kind)
    unused = next(n for n, (mid, _) in master_parts(data).items() if mid not in users(data))
    f = tmp_path / "d.vsdx"
    f.write_bytes(data)
    clean = [(v.rule, v.severity, v.shape_ids, v.message) for v in check(f).violations]
    assert not any(v[0] == "C014" for v in clean)
    for how in ("no shapes", "empty shapes", "no part"):
        f.write_bytes(damaged(data, unused, how))
        assert [(v.rule, v.severity, v.shape_ids, v.message) for v in check(f).violations] == clean


def test_two_masters_are_two_findings_and_a_kind_does_not_hide_them(tmp_path):
    data = damaged(damaged(example("schem"), "DFF-CLR", "no shapes"), "PortOut", "not listed")
    assert len(reports(data, tmp_path)) == 2
    for kind in ("schematic", "waveform", "block"):
        r = tmp_path / "k.yaml"
        assert audit.main(["--doc", str(tmp_path / "d.vsdx"), "--via", "xml", "--kind", kind, "--report", str(r)]) == 1
        assert sum(v["rule"] == "C014" for v in yaml.safe_load(r.read_text(encoding="utf-8"))["violations"]) == 2


@pytest.mark.parametrize("kind", EXAMPLES)
def test_a_shape_that_lost_only_its_own_link_stops_nothing(kind, tmp_path):
    data = example(kind)
    used = users(data)
    for mid, ids in used.items():
        def cut(n, b, sid=str(ids[0])):
            if n != "visio/pages/page1.xml":
                return b
            root = ET.fromstring(b)
            next(s for s in root.iter(V + "Shape") if s.get("ID") == sid).attrib.pop("Master")
            return ET.tostring(root)
        f = tmp_path / "d.vsdx"
        f.write_bytes(edited(data, cut))
        assert main(["check", "--doc", str(f)]) in (0, 1)
        assert audit.main(["--doc", str(f), "--via", "xml", "--report", str(tmp_path / "r.yaml")]) in (0, 1)


@pytest.mark.parametrize("name,mark", [("DFF-CLR", "lacks inner shapes"), ("SYNC2", "lacks inner shapes"), ("DFF-CLR", "lost the link"), ("SYNC2", "lost the link")])
def test_a_part_whose_inner_shapes_lead_nowhere_is_told(name, mark, tmp_path):
    """The master lost its inner shapes, or the part its link to the master: its labels name shapes that are not there."""
    data = example("schem")
    mid, part = master_parts(data)[name]
    sid = users(data)[mid][0]

    def change(n, b):
        root = ET.fromstring(b) if n in (part, "visio/pages/page1.xml") else None
        if n == part and mark != "lost the link":
            top = root.find(V + "Shapes/" + V + "Shape")
            top.remove(top.find(V + "Shapes"))
            return ET.tostring(root)
        if n == "visio/pages/page1.xml" and mark == "lost the link":
            next(s for s in root.iter(V + "Shape") if s.get("ID") == str(sid)).attrib.pop("Master")
            return ET.tostring(root)
        return b
    (v,) = reports(edited(data, change), tmp_path)
    assert mark in v["message"] and v["shape_ids"] == [sid]


def test_the_package_records_who_names_what(tmp_path):
    data = example("schem")
    mid = master_parts(data)["PortIn"][0]
    lost = Package(damaged(data, "PortIn", "no shapes")).lost
    assert [(p, m.mid, m.name, m.ids) for p, m in lost] == [(1, mid, "PortIn", users(data)[mid])]
    assert Package(data).lost == Package(data).torn == []


# ---------------------------------------------------------------- hand-drawn pages
@pytest.mark.parametrize("nested", [False, True])
def test_a_hand_drawn_page_is_told_too(tmp_path, nested):
    d = HandDoc()
    p = d.page()
    g = p.group(4, 4, 2, 2) if nested else None
    a = p.box(1, 1, 1, 0.5, "pulse_a", into=g)
    q = d.page("Second")
    q.box(3, 3, 1, 0.5, "pulse_b", master="Plain")
    for how in HOW:
        (v,) = reports(damaged(d.data(), "Box", how), tmp_path)
        assert v["shape_ids"] == [a] and v["page"] == 1
        rep = check(tmp_path / "d.vsdx")
        assert [i for i, _ in rep.hand_drawn] == [1, 2]


# ---------------------------------------------------------------- nothing is written into a damaged file
@pytest.mark.parametrize("how", HOW)
def test_no_page_is_drawn_into_a_damaged_document(tmp_path, how, capsys):
    f = tmp_path / "d.vsdx"
    data = damaged(example("schem"), "DFF-CLR", how)
    f.write_bytes(data)
    for args in (["page", "add", "--via", "vsdx", "--doc", str(f)], ["page", "size", "--via", "vsdx", "--doc", str(f), "--page", "1", "--width", "20", "--height", "9"],
                 build("block", f, 1)):
        capsys.readouterr()
        assert main(args) == 2
        assert "master" in capsys.readouterr().err
        assert f.read_bytes() == data


@pytest.mark.parametrize("how", ["no shapes", "empty shapes", "no part"])
def test_an_unused_empty_master_does_not_stop_a_new_page(tmp_path, how):
    """It is one of visiowork's own, which the new page needs: it gets its shapes back under its own id, once."""
    data = damaged(example("wave"), "Text", how) if master_parts(example("wave"))["Text"][0] not in users(example("wave")) else None
    if data is None:
        data = damaged(example("wave"), "Module", how)
    f = tmp_path / "d.vsdx"
    f.write_bytes(data)
    assert main(["page", "add", "--via", "vsdx", "--doc", str(f), "--name", "Second", "--width", "17", "--height", "11"]) == 0
    assert main(build("schem", f, 2)) == 0
    names = [m.get("NameU") for m in ET.fromstring(zipfile.ZipFile(f).read("visio/masters/masters.xml")).findall(V + "Master")]
    assert len(names) == len(set(names))
    ids = {n: i for n, (i, _) in master_parts(f.read_bytes()).items()}
    assert {n: ids[n] for n in ids if n in master_parts(data)} == {n: i for n, (i, _) in master_parts(data).items()}
    assert users(f.read_bytes()) == users(data) and not [v for v in check(f).violations if v.rule == "C014"]
    assert Package(f.read_bytes()).lost == []


def test_the_preview_says_what_it_could_not_draw(tmp_path, capsys):
    f = tmp_path / "d.vsdx"
    f.write_bytes(damaged(example("block"), "Text", "no shapes"))
    assert main(["preview", "--doc", str(f), "--out", str(tmp_path / "p.svg")]) == 0
    assert "master 'Text'" in capsys.readouterr().err


# ---------------------------------------------------------------- absolute relationship targets
def absolute(data: bytes) -> bytes:
    def change(n, b):
        if not n.endswith(".rels") or n == "_rels/.rels":
            return b
        base = pathlib.PurePosixPath("/", n).parent.parent
        root = ET.fromstring(b)
        for r in root.findall("{%s}Relationship" % PRNS):
            if r.get("TargetMode") != "External":
                import posixpath
                r.set("Target", posixpath.normpath(str(base / r.get("Target"))))
        return ET.tostring(root)
    return edited(data, change)


def resolved(z, part: str) -> list:
    import posixpath
    d, n = part.rsplit("/", 1)
    return [posixpath.normpath(posixpath.join("/", d, r.get("Target"))).lstrip("/") for r in ET.fromstring(z.read(f"{d}/_rels/{n}.rels"))
            if r.get("TargetMode") != "External"]


@pytest.mark.parametrize("kind", EXAMPLES)
def test_pages_are_added_to_a_file_with_absolute_targets(tmp_path, kind):
    data = absolute(example(kind))
    f = tmp_path / "d.vsdx"
    f.write_bytes(data)
    assert main(["page", "add", "--via", "vsdx", "--doc", str(f), "--name", "Second", "--width", "17", "--height", "11"]) == 0
    assert main(build("block", f, 2)) == 0
    with zipfile.ZipFile(io.BytesIO(data)) as a, zipfile.ZipFile(f) as b:
        names = b.namelist()
        assert len(names) == len(set(names)) and set(a.namelist()) <= set(names)
        same = [n for n in a.namelist() if "/masters/master" in n and not n.endswith("masters.xml") or n.startswith("visio/pages/page1.") or "page1.xml.rels" in n]
        assert len(same) > 5 and all(a.read(n) == b.read(n) for n in same)
        for part in ("visio/document.xml", "visio/masters/masters.xml", "visio/pages/pages.xml", "visio/pages/page1.xml", "visio/pages/page2.xml"):
            assert resolved(b, part) and set(resolved(b, part)) <= set(names), part
        types = {o.get("PartName") for o in ET.fromstring(b.read("[Content_Types].xml")) if o.get("PartName")}
        assert {"/" + n for n in names if re.match(r"visio/(pages/page|masters/master)\d+\.xml$", n)} <= types
    assert not [v for v in check(f).violations if v.severity == "error"]


def test_the_other_readers_follow_absolute_targets(tmp_path):
    from visiowork import render, vsdxdump
    from visiowork.block import style
    f, g = tmp_path / "a.vsdx", tmp_path / "b.vsdx"
    f.write_bytes(example("block"))
    g.write_bytes(absolute(example("block")))
    with zipfile.ZipFile(f) as a, zipfile.ZipFile(g) as b:
        assert render._page_parts(a) == render._page_parts(b) == [("visio/pages/page1.xml", False)]
    assert style._local(str(f), 1) == style._local(str(g), 1) and style.headings(str(f), 1) == style.headings(str(g), 1)
    assert vsdxdump.dump_vsdx(str(f)) == vsdxdump.dump_vsdx(str(g))


def test_pruning_drops_the_unused_masters_of_a_file_with_absolute_targets():
    from visiowork.vsdx.package import Doc
    with tempfile.TemporaryDirectory() as t:
        f = pathlib.Path(t) / "d.vsdx"
        f.write_bytes(absolute(example("schem")))
        doc = Doc(f, existing=True)
        doc.prune_masters = True
        data = doc.to_bytes()
    assert {i for i, _ in master_parts_any(data).values()} == set(users(data))
    assert Package(data).lost == []


def master_parts_any(data: bytes) -> dict:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        parts = [n for n in z.namelist() if re.match(r"visio/masters/master\d+\.xml$", n)]
        ms = {m.get("NameU"): (m.get("ID"), "") for m in ET.fromstring(z.read("visio/masters/masters.xml")).findall(V + "Master")}
    assert len(parts) == len(ms)
    return ms
