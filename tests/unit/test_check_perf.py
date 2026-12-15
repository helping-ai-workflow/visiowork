"""`visiowork check` speed (v0.6.3): a check run parses the package once and draws each page's preview once, and a build's `--check`
judges only the page it wrote (plus the document-level rules), so building page N does not re-check pages 1..N-1. Counted, not timed."""
import json
import pathlib
import shutil

import pytest

from visiowork import __main__ as cli
from visiowork import check as C
from visiowork import preview as pv
from visiowork.vsdx import effective

FIX = pathlib.Path(__file__).resolve().parents[1] / "fixtures" / "vsdx_ref"
WAVE = {"signal": [{"name": "clk", "wave": "p......."}, {"name": "data", "wave": "01.0.1x."}]}


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("VISIOWORK_NO_VISIO", "1")
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path / "out"))
    effective._LOADED.clear()
    return tmp_path


@pytest.fixture
def parses(monkeypatch):
    """The number of Package parses (constructions) since the fixture started."""
    n = []
    real = effective.Package.__init__

    def counted(self, src):
        n.append(1)
        real(self, src)
    monkeypatch.setattr(effective.Package, "__init__", counted)
    return n


@pytest.fixture
def scenes(monkeypatch):
    """The pages whose preview was built since the fixture started."""
    seen = []
    real = pv.scene

    def counted(src, page=1):
        seen.append(page)
        return real(src, page)
    monkeypatch.setattr(pv, "scene", counted)
    return seen


def _pages(path):
    return len(effective.Package(str(path)).pages)


@pytest.mark.parametrize("name", ["wave_two", "schem_sync2", "block_large"])
def test_a_check_parses_the_document_once_and_draws_each_page_once(env, parses, scenes, name):
    doc = shutil.copy(FIX / name / "ref.vsdx", env / "d.vsdx")
    n = _pages(doc)
    del parses[:]
    C.check(doc)
    assert len(parses) == 1
    assert len(scenes) == len(set(scenes)) <= n


def test_a_rewritten_file_is_parsed_again(env, parses):
    a, b = (FIX / "wave_two" / "ref.vsdx").read_bytes(), (FIX / "wave_small" / "ref.vsdx").read_bytes()
    doc = env / "d.vsdx"
    doc.write_bytes(a)
    first = effective.load(str(doc))
    assert effective.load(str(doc)) is first and len(parses) == 1
    doc.write_bytes(b)                       # rewritten in place (no stat check: the bytes are the key)
    second = effective.load(str(doc))
    assert second is not first and len(parses) == 2 and len(second.pages) == _pages(FIX / "wave_small" / "ref.vsdx")


def _build(env, pages: int) -> str:
    src = env / "w.json"
    src.write_text(json.dumps(WAVE))
    doc = str(env / "multi.vsdx")
    for i in range(1, pages + 1):
        assert cli.main(["page", "add", "--doc", doc, "--name", f"wave_{i}", "--width", "12", "--height", "4"]) == 0
        assert cli.main(["wave", "import", "--doc", doc, "--page", str(i), "--wavedrom", str(src), "--check", "warn"]) == 0
    return doc


def test_a_build_checks_only_the_page_it_wrote(env, scenes, capsys):
    doc = _build(env, 3)
    src = env / "w.json"
    assert cli.main(["page", "add", "--doc", doc, "--name", "wave_4", "--width", "12", "--height", "4"]) == 0
    del scenes[:]
    assert cli.main(["wave", "import", "--doc", doc, "--page", "4", "--wavedrom", str(src), "--check", "warn"]) == 0
    assert set(scenes) == {4}                # pages 1..3 are not drawn again
    assert "check: PASS multi.vsdx" in capsys.readouterr().out


def test_a_page_scoped_check_is_the_full_check_of_that_page(env):
    doc = _build(env, 2)
    full = C.check(doc)
    for n in (1, 2):
        part = C.check(doc, pages=[n])
        key = [(v.rule, v.page, v.message) for v in part.violations]
        assert key == [(v.rule, v.page, v.message) for v in full.violations if v.page == n or v.rule in ("D005", "D007")]


def test_the_document_level_rules_still_see_every_page(env):
    doc = _build(env, 2)
    from visiowork.vsdx import deliver
    d = deliver.open_doc(doc)                # page 2 takes page 1's name: D007 is a document-level rule
    for k in ("NameU", "Name"):
        d.page(2).el.set(k, "wave_1")
    deliver.write(d, doc, 2)
    viols = [v for v in C.check(doc, pages=[2]).violations if v.rule == "D007" and v.severity == "error"]
    assert viols and all("wave_1" in v.message for v in viols)
