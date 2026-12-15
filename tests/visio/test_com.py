"""Live-Visio tests. Each test creates its own Visio instance (and quits only that one)."""
import json
import os
import pathlib
import re
import subprocess
import time
import uuid

import jsonschema
import pytest

from visiowork import com
from visiowork.ops import Ops

pytestmark = pytest.mark.visio
FIX = pathlib.Path(__file__).with_name("fixture.ps1")
SCHEMA = json.loads((pathlib.Path(__file__).parents[2] / "schemas/model.schema.json").read_text())


def ps(*args) -> str:
    try:
        r = subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                            com.to_win(str(FIX)), *args], capture_output=True)
    finally:
        com.scrub_recovery()
    out = r.stdout.decode("utf-8", "replace")
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace") + out
    return out.strip()


@pytest.fixture
def vdoc():
    """A fixture .vsdx (rect A = id 1, saved) open in a Visio instance this test created."""
    d = com._tmpdir()
    path = os.path.join(d, f"fx-{uuid.uuid4().hex[:8]}.vsdx")
    out = ps("-Cmd", "launch", "-Path", com.to_win(path))
    pid = int(re.search(r"PID (\d+)", out).group(1))
    try:
        yield path
    finally:
        ps("-Cmd", "quit", "-Path", com.to_win(path), "-ProcId", str(pid))
        if os.path.exists(path):
            os.remove(path)


def by_name(page, name):
    return next(s for s in page.shapes.values() if s.name == name)


def test_attach_prefers_running_document(vdoc):
    assert "Saved False" in ps("-Cmd", "draw", "-Path", com.to_win(vdoc))
    doc = com.read(vdoc)
    s = by_name(doc.pages[0], "Unsaved1")  # exists only in memory, never on disk
    assert s.text == "hello"
    assert by_name(doc.pages[0], "A").text == "a"
    jsonschema.validate(json.loads(doc.to_json()), SCHEMA)


def test_apply_leaves_document_unsaved(vdoc):
    before = os.stat(vdoc).st_mtime_ns
    assert "Saved True" in ps("-Cmd", "info", "-Path", com.to_win(vdoc))
    o = Ops()
    o.add("set_text", shape=1, text="changed")
    o.add("set_data", shape=1, data={"Role": "x"})
    o.add("set_user", shape=1, user={"Tag": "t1"})
    assert com.apply(vdoc, o) == {}
    assert "Saved False" in ps("-Cmd", "info", "-Path", com.to_win(vdoc))
    assert os.stat(vdoc).st_mtime_ns == before
    a = by_name(com.read(vdoc).pages[0], "A")
    assert a.text == "changed" and a.data["Role"] == "x" and a.user["Tag"] == "t1"


def test_read_reports_glue_and_list_order(vdoc):
    ids = dict(zip(*[iter(ps("-Cmd", "mklist", "-Path", com.to_win(vdoc)).splitlines()[-1].split())] * 2))
    ids = {k: int(v) for k, v in ids.items()}
    pg = com.read(vdoc).pages[0]
    cons = {(c.connector_id, c.end): c for c in pg.connects}
    assert cons[(ids["Kdyn"], "begin")].to_id == ids["B"] and cons[(ids["Kdyn"], "begin")].to_cp is None
    assert cons[(ids["Kcp"], "begin")].to_cp is not None
    assert cons[(ids["Kcp"], "end")].to_id == ids["C"]
    c = pg.containers[ids["L"]]
    assert c.kind == "list" and len(pg.list_blocks(ids["L"])) == 4
    ys = [pg.shapes[m].pin[1] for m in pg.list_blocks(ids["L"])]
    assert ys == sorted(ys, reverse=True)  # top-to-bottom list: order is positional, not id order
    jsonschema.validate(json.loads(pg_doc_json(vdoc)), SCHEMA)


def pg_doc_json(path):
    return com.read(path).to_json()


def test_apply_list_ops_connect_and_delete(vdoc):
    ids = dict(zip(*[iter(ps("-Cmd", "mklist", "-Path", com.to_win(vdoc)).splitlines()[-1].split())] * 2))
    ids = {k: int(v) for k, v in ids.items()}
    L = ids["L"]
    before = com.read(vdoc).pages[0].list_blocks(L)
    o = Ops()
    r = o.add("drop", master="Attribute", page=1, x=1, y=1, data={"Note": "n"})
    o.add("list_insert", list=L, index=1, shape=r)
    k = o.add("connect", from_shape=ids["B"], from_cp=None, to_shape=ids["C"], to_cp=None)
    m = com.apply(vdoc, o)
    pg = com.read(vdoc).pages[0]
    blocks = pg.list_blocks(L)
    assert len(blocks) == 5 and blocks.index(m[r]) == 1  # 0-based from the visual start
    assert blocks[0] == before[0] and blocks[2:] == before[1:]
    assert pg.shapes[m[r]].data["Note"] == "n"
    assert any(c.connector_id == m[k] and c.to_id == ids["B"] for c in pg.connects)
    # delete a middle member: the list closes up (no gap)
    o = Ops()
    o.add("delete", shape=blocks[2])
    com.apply(vdoc, o)
    pg = com.read(vdoc).pages[0]
    rest = pg.list_blocks(L)
    assert len(rest) == 4
    assert rest == [b for b in blocks if b != blocks[2]]  # order preserved after delete+relayout
    ys = [pg.shapes[b] for b in rest]
    for a, b in zip(ys, ys[1:]):
        gap = (a.pin[1] - a.size[1] / 2) - (b.pin[1] + b.size[1] / 2)
        assert abs(gap) < 0.01, f"gap {gap} between {a.id} and {b.id}"


@pytest.mark.parametrize("where", ["first", "append", "middle"])
def test_list_insert_horizontal_left_anchored(vdoc, where):
    out = ps("-Cmd", "mkhlist", "-Path", com.to_win(vdoc)).splitlines()[-1].split()
    L = int(out[1])
    assert out[3] == "0"
    pg = com.read(vdoc).pages[0]
    before = pg.list_blocks(L)
    xs = [pg.shapes[m].pin[0] for m in before]
    assert xs == sorted(xs) and len(before) == 4  # left-to-right list
    idx = {"first": 0, "append": len(before), "middle": 2}[where]
    o = Ops()
    r = o.add("drop", master="Attribute", page=1, x=1, y=1)
    o.add("list_insert", list=L, index=idx, shape=r)
    new = com.apply(vdoc, o)[r]
    pg = com.read(vdoc).pages[0]
    after = pg.list_blocks(L)
    assert after == before[:idx] + [new] + before[idx:]
    xs = [pg.shapes[m].pin[0] for m in after]
    assert xs == sorted(xs)
    # delete keeps order too
    o = Ops(); o.add("delete", shape=after[1]); com.apply(vdoc, o)
    assert com.read(vdoc).pages[0].list_blocks(L) == [a for a in after if a != after[1]]


def test_apply_failure_raises_com_error(vdoc):
    o = Ops()
    o.add("drop", master="NoSuchMaster", page=1, x=1, y=1)
    with pytest.raises(com.ComError, match="NoSuchMaster"):
        com.apply(vdoc, o)


def test_export_png(vdoc, tmp_path):
    out = com.export_png(vdoc, 1, str(tmp_path / "p.png"))
    assert os.path.getsize(out) > 100
    assert open(out, "rb").read(4) == b"\x89PNG"


def test_build_stencil_requires_src_and_leaves_documents_alone(vdoc):
    # build-stencil only ever writes its own -Path .vssx; without -Src it must fail before touching anything
    before = os.stat(vdoc).st_mtime_ns
    args = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", com.to_win(str(com.SCRIPT)),
            "-Cmd", "build-stencil", "-Path", com.to_win(vdoc)]
    r = subprocess.run(args, capture_output=True)
    assert r.returncode != 0 and b"missing -Src" in r.stderr
    assert os.stat(vdoc).st_mtime_ns == before


def test_attach_creates_missing_document_and_leaves_nothing_running():
    """Missing file -> new doc SaveAs'd to that path in our own transient instance, then closed + quit (count back to before)."""
    before = set(filter(None, ps("-Cmd", "pids").split(",")))
    path = os.path.join(com._tmpdir(), f"new-{uuid.uuid4().hex[:8]}.vsdx")
    env = dict(os.environ, VISIOWORK_FORCE_NEW_INSTANCE="1", WSLENV=os.environ.get("WSLENV", "") + ":VISIOWORK_FORCE_NEW_INSTANCE")
    try:
        r = subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", com.to_win(str(com.SCRIPT)),
                            "-Cmd", "attach", "-Path", com.to_win(path)], capture_output=True, env=env)
        assert r.returncode == 0, r.stderr.decode("utf-8", "replace")
        assert os.path.exists(path)
        time.sleep(1)
        assert not (set(filter(None, ps("-Cmd", "pids").split(","))) - before), "attach left a Visio instance running"
    finally:
        after = set(filter(None, ps("-Cmd", "pids").split(",")))
        new = after - before
        if new:
            ps("-Cmd", "kill", "-Path", ",".join(sorted(new)))
        time.sleep(1)
        try:
            os.remove(path)
        except OSError:
            pass


def test_read_closed_file_leaves_nothing_running():
    """read on a closed file: own transient InvisibleApp, closed + quit afterwards (VISIO count back to before)."""
    path = os.path.join(com._tmpdir(), f"closed-{uuid.uuid4().hex[:8]}.vsdx")
    out = ps("-Cmd", "launch", "-Path", com.to_win(path))
    pid = int(re.search(r"PID (\d+)", out).group(1))
    ps("-Cmd", "quit", "-Path", com.to_win(path), "-ProcId", str(pid))
    assert os.path.exists(path)
    before = set(filter(None, ps("-Cmd", "pids").split(",")))
    try:
        doc = com.read(path)                       # file is closed everywhere
        assert by_name(doc.pages[0], "A").text == "a"
        assert all(hasattr(s, "hidden") for s in doc.pages[0].shapes.values())
        time.sleep(1)
        new = set(filter(None, ps("-Cmd", "pids").split(","))) - before
        assert not new, f"read left Visio instance(s) running: {new}"
        com.export_png(path, 1, os.path.join(com._tmpdir(), "ex.png"))     # export of a closed file is transient too
        time.sleep(1)
        assert not (set(filter(None, ps("-Cmd", "pids").split(","))) - before)
    finally:
        new = set(filter(None, ps("-Cmd", "pids").split(","))) - before
        if new:
            ps("-Cmd", "kill", "-Path", ",".join(sorted(new)))
        time.sleep(1)
        for f in (path, os.path.join(com._tmpdir(), "ex.png")):
            if os.path.exists(f):
                os.remove(f)


def test_read_reports_hidden_flag():
    """hidden = nothing drawn: NoShow geometry shape is hidden; a normal rect with text is not."""
    path = os.path.join(com._tmpdir(), f"hid-{uuid.uuid4().hex[:8]}.vsdx")
    out = ps("-Cmd", "launch", "-Path", com.to_win(path))
    pid = int(re.search(r"PID (\d+)", out).group(1))
    try:
        doc = com.read(path)
        a = by_name(doc.pages[0], "A")
        assert a.hidden is False
    finally:
        ps("-Cmd", "quit", "-Path", com.to_win(path), "-ProcId", str(pid))
        if os.path.exists(path):
            os.remove(path)


def test_read_corrupt_file_raises_and_leaves_nothing_running():
    """Open fails after our instance was created: the error path must still quit that instance."""
    path = os.path.join(com._tmpdir(), f"corrupt-{uuid.uuid4().hex[:8]}.vsdx")
    with open(path, "wb") as f:
        f.write(os.urandom(2048))
    before = set(filter(None, ps("-Cmd", "pids").split(",")))
    try:
        with pytest.raises(com.ComError):
            com.read(path)
        with pytest.raises(com.ComError):
            com.export_png(path, 1, os.path.join(com._tmpdir(), "bad.png"))
        time.sleep(1)
        new = set(filter(None, ps("-Cmd", "pids").split(","))) - before
        assert not new, f"error path left Visio instance(s) running: {new}"
    finally:
        new = set(filter(None, ps("-Cmd", "pids").split(","))) - before
        if new:
            ps("-Cmd", "kill", "-Path", ",".join(sorted(new)))
        time.sleep(1)
        if os.path.exists(path):
            os.remove(path)


# ---------------------------------------------------------------- final-review fixes (I1 / I3 / I4)
def _closed_doc(prefix="cl"):
    """A saved fixture file that is open nowhere (launched in a test-owned instance, then quit)."""
    path = os.path.join(com._tmpdir(), f"{prefix}-{uuid.uuid4().hex[:8]}.vsdx")
    pid = int(re.search(r"PID (\d+)", ps("-Cmd", "launch", "-Path", com.to_win(path))).group(1))
    ps("-Cmd", "quit", "-Path", com.to_win(path), "-ProcId", str(pid))
    assert os.path.exists(path)
    return path


def _pids() -> set:
    return set(filter(None, ps("-Cmd", "pids").split(",")))


def test_missing_document_is_an_error_except_attach():
    """I4: read / export / apply on a missing path fail (rc 2 upstream), create nothing and start no instance."""
    path = os.path.join(com._tmpdir(), f"missing-{uuid.uuid4().hex[:8]}.vsdx")
    before = _pids()
    o = Ops()
    o.add("set_text", shape=1, text="x")
    with pytest.raises(com.ComError, match="not found"):
        com.read(path)
    with pytest.raises(com.ComError, match="not found"):
        com.apply(path, o)
    with pytest.raises(com.ComError, match="not found"):
        com.export_png(path, 1, os.path.join(com._tmpdir(), "m.png"))
    assert not os.path.exists(path)
    time.sleep(1)
    assert _pids() == before, "a failed command left a Visio instance running"


def test_attach_normalises_path_before_rot_compare(vdoc):
    """I1: a non-normalised spelling of an open document's path still attaches to the running copy (unsaved edit visible)."""
    assert "Saved False" in ps("-Cmd", "draw", "-Path", com.to_win(vdoc))
    d, name = os.path.split(vdoc)
    odd = d + "/../" + os.path.basename(d) + "/./" + name
    assert by_name(com.read(odd).pages[0], "Unsaved1").text == "hello"


def test_lock_file_without_rot_entry_is_an_error():
    """I1: a ~$$<name>.~vsdx lock beside a document that is not in the ROT -> 'open elsewhere' error, no second copy opened."""
    path = _closed_doc("lock")
    lock = os.path.join(os.path.dirname(path), "~$$" + os.path.splitext(os.path.basename(path))[0] + ".~vsdx")
    before = _pids()
    open(lock, "w").close()
    try:
        with pytest.raises(com.ComError, match="open elsewhere"):
            com.read(path)
        time.sleep(1)
        assert _pids() == before
    finally:
        for f in (lock, path):
            if os.path.exists(f):
                os.remove(f)


def test_com_timeout_is_reported(monkeypatch):
    """I1: VISIOWORK_COM_TIMEOUT bounds a COM call; the timeout is reported clearly."""
    monkeypatch.setenv("VISIOWORK_COM_TIMEOUT", "0.5")
    with pytest.raises(com.ComError, match="timed out"):
        com.read(os.path.join(com._tmpdir(), "never-exists.vsdx"))


def test_apply_on_closed_file_leaves_owned_unsaved_instance():
    """I3: apply on a closed file opens it in our own instance, leaves it open + unsaved (read sees the edit through the ROT);
    the test then proves ownership of that instance and reaps it. (The instance shows a non-activating window, by design.)"""
    path = _closed_doc("ap")
    before = _pids()
    o = Ops()
    o.add("set_text", shape=1, text="changed")
    new = set()
    try:
        com.apply(path, o)
        new = _pids() - before
        assert len(new) == 1, f"apply must leave exactly its own instance running, got {new}"
        assert "Saved False" in ps("-Cmd", "info", "-Path", com.to_win(path))
        assert by_name(com.read(path).pages[0], "A").text == "changed"
        assert "ADOPTED" in ps("-Cmd", "adopt", "-Path", com.to_win(path), "-ProcId", next(iter(new)))
    finally:
        if new:
            ps("-Cmd", "quit", "-Path", com.to_win(path), "-ProcId", next(iter(new)))
        time.sleep(1)
        assert _pids() == before, "the apply instance was not reaped"
        if os.path.exists(path):
            os.remove(path)


def _layers_ops():
    o = Ops()
    for n, vis in (("data", True), ("control", False), ("review", True)):
        o.add("layer_add", page=1, name=n, visible=vis, printable=(n != "review"))
    # A = id 1 (1..2, 1..2), B = id 2 (7..8, 1..2): a horizontal connector between them crosses x 2..7
    k = o.add("connect", from_shape=1, from_cp=None, to_shape=2, to_cp=None,
              line_weight_pt=1.5, line_pattern=2, line_color="#808080", end_arrow=13)
    o.add("layer_assign", shape=1, layer="data")
    o.add("layer_assign", shape=1, layer="review")
    o.add("layer_assign", shape=1, layer="review")   # idempotent
    o.add("layer_assign", shape=k, layer="control")
    o.add("hyperlink", shape=1, page_name="Detail")
    return o, k


def _png_diff_bbox(a, b):
    """Bounding box (fractions of the image: x0, y0, x1, y1) of the pixels that differ between two PNG exports (None = identical).
    The export is cropped to the drawing's content, so positions are relative to the image, not the page."""
    from PIL import Image, ImageChops
    ia, ib = Image.open(a).convert("RGB"), Image.open(b).convert("RGB")
    assert ia.size == ib.size
    box = ImageChops.difference(ia, ib).getbbox()
    if box is None:
        return None
    w, h = ia.size
    return (box[0] / w, box[1] / h, box[2] / w, box[3] / h)


def test_layers_links_line_style_roundtrip(vdoc, tmp_path):
    assert ps("-Cmd", "mklayers", "-Path", com.to_win(vdoc)).splitlines()[-1].startswith("B 2")
    o, k = _layers_ops()
    k_id = com.apply(vdoc, o)[k]

    def check(doc):
        pg = doc.pages[0]
        assert pg.layers == {"data": {"visible": True, "printable": True},
                             "control": {"visible": False, "printable": True},
                             "review": {"visible": True, "printable": False}}
        a, con = pg.shapes[1], pg.shapes[k_id]
        assert sorted(a.layers) == ["data", "review"] and a.link == "Detail"
        assert pg.shapes[2].layers == [] and pg.shapes[2].link is None
        assert con.layers == ["control"] and con.link is None
        assert con.line["weight_pt"] == pytest.approx(1.5, abs=0.01)
        assert con.line["pattern"] == 2 and con.line["color"] == "#808080" and con.line["end_arrow"] == 13
        jsonschema.validate(json.loads(doc.to_json()), SCHEMA)

    check(com.read(vdoc))

    # the PNG export renders only visible layers: control hidden vs shown differs exactly where the connector is
    hidden, shown, hidden2 = (str(tmp_path / f"{n}.png") for n in ("hidden", "shown", "hidden2"))
    com.export_png(vdoc, 1, hidden)
    assert "Visible 1" in ps("-Cmd", "layervis", "-Path", com.to_win(vdoc), "-Row", "control", "-Cell", "1")
    com.export_png(vdoc, 1, shown)
    box = _png_diff_bbox(hidden, shown)
    assert box is not None, "showing the control layer changed nothing in the export: hidden layers are being rendered"
    assert box[0] >= 0.12 and box[2] <= 0.88 and box[3] - box[1] <= 0.2, box   # a thin band in the gap between A and B: the connector only, not a rectangle
    assert "Visible 0" in ps("-Cmd", "layervis", "-Path", com.to_win(vdoc), "-Row", "control", "-Cell", "0")
    com.export_png(vdoc, 1, hidden2)
    assert _png_diff_bbox(hidden, hidden2) is None

    # SaveAs + reopen from disk: layers (incl. the hidden one), memberships, link and line style all survive
    assert "Reopened" in ps("-Cmd", "reopen", "-Path", com.to_win(vdoc))
    check(com.read(vdoc))
    reopened = str(tmp_path / "reopened.png")
    com.export_png(vdoc, 1, reopened)
    assert _png_diff_bbox(hidden, reopened) is None   # still hidden after the reopen


def test_layer_op_errors_name_the_problem(vdoc):
    ps("-Cmd", "mklayers", "-Path", com.to_win(vdoc))
    o = Ops()
    o.add("layer_assign", shape=1, layer="nope")
    with pytest.raises(com.ComError, match="nope"):
        com.apply(vdoc, o)
    o = Ops()
    o.add("hyperlink", shape=1, page_name="Nowhere")
    with pytest.raises(com.ComError, match="Nowhere"):
        com.apply(vdoc, o)
    o = Ops()
    o.add("layer_add", page=1, name="x", visible=True)
    o.add("layer_add", page=1, name="x", visible=True)
    with pytest.raises(com.ComError, match="already exists"):
        com.apply(vdoc, o)
