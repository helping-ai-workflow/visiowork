import re
import json
import pathlib
import shutil

import pytest
import yaml

from tests.unit.test_schem_spec import base
from visiowork import __main__ as cli
from visiowork import audit as audit_mod
from visiowork import com
from visiowork.ops import Ops
from visiowork.sim import FakeVisio

FIX = pathlib.Path(__file__).resolve().parents[1] / "fixtures" / "vcd" / "example_p1.vcd"
DOC = r"C:\x\fig.vsdx"


@pytest.fixture
def fake(monkeypatch, tmp_path):
    """Fake COM: read/apply/export_png monkeypatched onto a FakeVisio document."""
    f = FakeVisio()
    log = {"apply": [], "export": [], "read": 0}

    def apply(path, ops, page=1):
        log["apply"].append((path, page))
        return f.apply(ops, page)

    def read(path, page=None):
        log["read"] += 1
        log.setdefault("read_pages", []).append(page)
        return f.doc

    def export_png(path, page, out):
        log["export"].append((page, out))
        return out

    monkeypatch.setattr(com, "apply", apply)
    monkeypatch.setattr(com, "read", read)
    monkeypatch.setattr(com, "export_png", export_png)
    monkeypatch.setattr(com, "page_names", lambda path: (log.__setitem__("names", log.get("names", 0) + 1), [p.name for p in f.doc.pages])[1])
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path))
    if not shutil.which("wslpath"):     # COM is faked here; a repo path outside /mnt/<drive> has no Windows form without WSL
        monkeypatch.setattr(com, "to_win", lambda p: "X:\\" + str(p).lstrip("/").replace("/", "\\"))
    f.log = log
    return f


def test_cli_help_lists_commands(capsys):
    with pytest.raises(SystemExit) as e:
        cli.main(["--help"])
    assert e.value.code == 0
    out = capsys.readouterr().out
    for c in ("attach", "read", "wave", "schem", "audit", "export"):
        assert c in out
    with pytest.raises(SystemExit):
        cli.main(["wave", "--help"])
    out = capsys.readouterr().out
    for c in ("import", "readback", "set-period", "set-phase", "set-unit", "insert-cycle"):
        assert c in out


def test_write_commands_run_audit(fake, tmp_path, capsys):
    wd = tmp_path / "w.json"
    wd.write_text(json.dumps({"signal": [{"name": "clk", "wave": "p...."}, {"name": "d", "wave": "01.0."}]}))
    rc = cli.main(["wave", "import", "--via", "com", "--page", "1", "--doc", DOC, "--wavedrom", str(wd)])
    out = capsys.readouterr().out
    assert rc in (0, 1)
    assert fake.log["apply"] == [(DOC, 1)]
    assert fake.log["read"] == 1                       # audit ran on the live doc
    assert len(fake.log["export"]) == 1 and fake.log["export"][0][1].endswith(".png")
    assert "status:" in out and fake.log["export"][0][1] in out


def test_schem_build_runs_audit(fake, tmp_path, capsys):
    sp = tmp_path / "s.yaml"
    sp.write_text(yaml.safe_dump(base()))
    cli.main(["schem", "build", "--via", "com", "--doc", DOC, "--spec", str(sp)])
    assert fake.log["apply"] and fake.log["read"] == 1 and len(fake.log["export"]) == 1
    assert fake.log["read_pages"] == [1]               # the post-write audit reads only the written page


def test_wave_edit_runs_audit(fake, tmp_path):
    wd = tmp_path / "w.json"
    wd.write_text(json.dumps({"signal": [{"name": "d", "wave": "01.0."}]}))
    cli.main(["wave", "import", "--via", "com", "--page", "1", "--doc", DOC, "--wavedrom", str(wd)])
    lane = next(s.id for s in fake.doc.pages[0].shapes.values() if "Join" in s.user)         # a lane: no master, User.Join
    fake.log["apply"].clear()
    fake.log["export"].clear()
    cli.main(["wave", "set-period", "--doc", DOC, "--lane", str(lane), "--period", "2"])
    assert fake.log["apply"] == [(DOC, 1)] and len(fake.log["export"]) == 1
    assert fake.doc.pages[0].shapes[lane].data["Period"] == "2"
    cli.main(["wave", "set-phase", "--doc", DOC, "--lane", str(lane), "--phase", "1", "--lead", "0"])
    assert fake.doc.pages[0].shapes[lane].data["Phase"] == "1"


def test_wave_insert_cycle_and_set_unit(fake, tmp_path, capsys):
    wd = tmp_path / "w.json"
    wd.write_text(json.dumps({"signal": [{"name": "a", "wave": "0101"}, {"name": "b", "wave": "1.01"}]}))
    cli.main(["wave", "import", "--via", "com", "--page", "1", "--doc", DOC, "--wavedrom", str(wd)])
    fake.log["export"].clear()
    assert cli.main(["wave", "insert-cycle", "--doc", DOC, "--page", "1", "--col", "2"]) == 0
    assert len(fake.log["export"]) == 1
    cli.main(["wave", "insert-cycle", "--doc", DOC, "--col", "0", "--lanes", "b"])
    capsys.readouterr()
    cli.main(["wave", "readback", "--doc", DOC, "--page", "1"])
    sig = json.loads(capsys.readouterr().out)["signal"]
    assert [len(s["wave"]) for s in sig] == [5, 6]
    cli.main(["wave", "set-unit", "--doc", DOC, "--unit-in", "0.2", "--name-col", "2"])
    dg = next(s for s in fake.doc.pages[0].shapes.values() if "IsWD" in s.user)
    assert (dg.data["Unit"], dg.data["NameCol"]) == ("0.2", "2")
    assert cli.main(["wave", "insert-cycle", "--doc", DOC, "--col", "99"]) == 2          # out of range = error, nothing applied
    assert cli.main(["wave", "insert-cycle", "--doc", DOC, "--col", "1", "--lanes", "nope"]) == 2
    with pytest.raises(SystemExit):
        cli.main(["wave", "set-unit", "--doc", DOC])
    with pytest.raises(SystemExit):
        cli.main(["wave", "set-period", "--doc", DOC, "--lane", "5", "--diagram", "1", "--period", "2"])


def test_wave_set_period_per_diagram(fake, tmp_path):
    wd = tmp_path / "w.json"
    wd.write_text(json.dumps({"signal": [{"name": "a", "wave": "01"}, {"name": "b", "wave": "10"}]}))
    cli.main(["wave", "import", "--via", "com", "--page", "1", "--doc", DOC, "--wavedrom", str(wd)])
    cli.main(["wave", "set-period", "--doc", DOC, "--all", "--period", "3"])
    assert [s.data["Period"] for s in fake.doc.pages[0].shapes.values() if "Join" in s.user] == ["3", "3"]


def test_wave_add_lane_delete_lane_and_sweep(fake, tmp_path, capsys):
    wd = tmp_path / "w.json"
    wd.write_text(json.dumps({"signal": [{"name": "a", "wave": "0101"}, {"name": "b", "wave": "1.01"}]}))
    cli.main(["wave", "import", "--via", "com", "--page", "1", "--doc", DOC, "--wavedrom", str(wd)])
    assert cli.main(["wave", "add-lane", "--doc", DOC, "--after", "a", "--name", "mid", "--cycles", "4", "--value", "1"]) == 0
    capsys.readouterr()
    cli.main(["wave", "readback", "--doc", DOC, "--page", "1"])
    assert [s["name"] for s in json.loads(capsys.readouterr().out)["signal"]] == ["a", "mid", "b"]
    fake.log["export"].clear()
    assert cli.main(["wave", "delete-lane", "--doc", DOC, "--lane", "mid"]) == 0
    assert len(fake.log["export"]) == 1
    capsys.readouterr()
    cli.main(["wave", "readback", "--doc", DOC, "--page", "1"])
    assert [s["name"] for s in json.loads(capsys.readouterr().out)["signal"]] == ["a", "b"]
    assert not [s for s in fake.doc.pages[0].shapes.values() if "Join" in s.user and s.user.get("Del") == "1"]    # swept, not left soft-deleted
    assert cli.main(["wave", "delete-lane", "--doc", DOC, "--lane", "nope"]) == 2              # unknown lane = error, nothing applied
    assert cli.main(["wave", "sweep", "--doc", DOC]) == 0


def test_wave_readback_prints_wavedrom(fake, tmp_path, capsys):
    wd = tmp_path / "w.json"
    wd.write_text(json.dumps({"signal": [{"name": "d", "wave": "01.0."}]}))
    cli.main(["wave", "import", "--via", "com", "--page", "1", "--doc", DOC, "--wavedrom", str(wd)])
    capsys.readouterr()
    assert cli.main(["wave", "readback", "--doc", DOC, "--page", "1"]) == 0
    assert '"d"' in capsys.readouterr().out


def test_cli_readback_diagram_flag(fake, tmp_path, capsys):
    for i, y in enumerate(("1,8", "1,4")):
        wd = tmp_path / f"w{i}.json"
        wd.write_text(json.dumps({"signal": [{"name": f"s{i}", "wave": "01"}]}))
        assert cli.main(["wave", "import", "--via", "com", "--page", "1", "--doc", DOC, "--wavedrom", str(wd), "--origin", y]) == 0
    capsys.readouterr()
    assert cli.main(["wave", "readback", "--doc", DOC, "--page", "1"]) == 2
    assert "2 wave diagrams: name one with --diagram <id>" in capsys.readouterr().err
    from visiowork.wave import struct as st
    ids = [d.id for d in st.diagrams(fake.doc.pages[0])]
    for i, d in enumerate(ids):
        assert cli.main(["wave", "readback", "--doc", DOC, "--page", "1", "--diagram", str(d)]) == 0
        assert [s["name"] for s in json.loads(capsys.readouterr().out)["signal"]] == [f"s{i}"]


def test_audit_subcommand_and_module_entry(fake, tmp_path):
    rep = tmp_path / "r.yaml"
    cli.main(["audit", "--doc", DOC, "--report", str(rep)])
    assert yaml.safe_load(rep.read_text())["status"] in ("PASS", "FAIL")
    from visiowork import audit
    rep2 = tmp_path / "r2.yaml"
    common = str(pathlib.Path(__file__).parents[2] / "skills/auditing-visio-figure/rules.common.yaml")
    audit.main(["--doc", DOC, "--rules", common, "--report", str(rep2)])
    assert rep2.exists()


def test_export(fake, tmp_path):
    out = tmp_path / "o.png"
    assert cli.main(["export", "--doc", DOC, "--page", "2", "--png", str(out)]) == 0
    assert fake.log["export"] == [(2, str(out))]


def test_read_out(fake, tmp_path):
    out = tmp_path / "m.json"
    cli.main(["read", "--doc", DOC, "--out", str(out)])
    assert json.loads(out.read_text())["pages"]


def test_attach(monkeypatch):
    seen = []
    monkeypatch.setattr(com, "attach", seen.append)
    assert cli.main(["attach", "--doc", DOC]) == 0 and seen == [DOC]


def test_vcd_import_options(fake, capsys):
    rc = cli.main(["wave", "import", "--via", "com", "--page", "1", "--doc", DOC, "--vcd", str(FIX), "--signals", "tb.clk_a", "tb.pulse_a",
                   "--clocks", "tb.clk_a", "--t-start", "1000", "--t-end", "150000"])
    assert rc in (0, 1) and fake.log["apply"]


def test_dry_run_wave_no_com(monkeypatch, tmp_path, capsys):
    for n in ("read", "apply", "export_png", "attach"):
        monkeypatch.setattr(com, n, lambda *a, **k: pytest.fail("COM touched"))
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path))
    rc = cli.main(["wave", "import", "--via", "com", "--page", "1", "--vcd", str(FIX), "--signals", "tb.clk_a", "tb.pulse_a",
                   "--clocks", "tb.clk_a", "--t-start", "1000", "--t-end", "150000", "--dry-run"])
    out = capsys.readouterr().out
    assert rc in (0, 1) and "status:" in out
    p = [l.split(": ", 1)[1] for l in out.splitlines() if l.startswith("ops:")][0]
    assert json.loads(pathlib.Path(p).read_text())


def test_dry_run_schem_no_com(monkeypatch, tmp_path, capsys):
    for n in ("read", "apply", "export_png", "attach"):
        monkeypatch.setattr(com, n, lambda *a, **k: pytest.fail("COM touched"))
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path))
    sp = tmp_path / "s.yaml"
    sp.write_text(yaml.safe_dump(base()))
    rc = cli.main(["schem", "build", "--spec", str(sp), "--dry-run"])
    out = capsys.readouterr().out
    assert rc in (0, 1) and "ops:" in out and "status:" in out


def test_lane_too_long_asks_user(fake, monkeypatch, capsys):
    from visiowork.wave import vcd

    def boom(*a, **k):
        raise vcd.LaneTooLong("pulse_a", 900)
    monkeypatch.setattr(vcd, "quantize", boom)
    rc = cli.main(["wave", "import", "--via", "com", "--page", "1", "--doc", DOC, "--vcd", str(FIX), "--signals", "tb.clk_a", "tb.pulse_a",
                   "--clocks", "tb.clk_a"])
    assert rc == 2 and not fake.log["apply"]
    assert "400" in capsys.readouterr().err


EXAMPLE = pathlib.Path(__file__).parents[2] / "skills" / "drawing-logic-schematic" / "example-sync2.yaml"


def test_example_spec_passes_dry_run(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path))
    assert cli.main(["schem", "build", "--spec", str(EXAMPLE), "--dry-run"]) == 0
    assert "status: PASS" in capsys.readouterr().out


def test_example_cdc_check_is_live(monkeypatch, tmp_path, capsys):
    """Swapping the sync cell for a loose DFF in another domain must trip the CDC rule (domains are tagged)."""
    d = yaml.safe_load(EXAMPLE.read_text())
    for i in d["instances"]:
        if i["inst"] == "u_sync":
            i["master"] = "DFF"
    for n in d["nets"]:
        n["sinks"] = [s.replace("u_sync.rst", "u_sync.clr") for s in n["sinks"]]
    sp = tmp_path / "bad.yaml"
    sp.write_text(yaml.safe_dump(d))
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path))
    assert cli.main(["schem", "build", "--spec", str(sp), "--dry-run"]) == 1
    assert "S006" in capsys.readouterr().out


def test_masters_listing(capsys):
    assert cli.main(["masters"]) == 0
    out = capsys.readouterr().out
    for w in ("SYNC2", "DFF-CLR", "AND2", "PortIn", "pin offsets", "Stages", "SyncStage"):
        assert w in out


def test_rtl_elaborated_once(fake, monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(audit_mod, "rtl_from_args", lambda ap, a: calls.append(1))
    cli.main(["schem", "build", "--via", "com", "--doc", DOC, "--spec", str(EXAMPLE)])
    assert calls == [1]


def test_rtl_define_reaches_elaboration(monkeypatch):
    """--define K[=V] is forwarded to yosys (string chparam is impossible there; e.g. SIM_MODEL selects the behavioural chain)."""
    import argparse
    seen = {}
    import visiowork.rtl.yosys as y
    monkeypatch.setattr(y, "elaborate", lambda files, top, params=None, incdirs=None, defines=None: seen.update(d=defines, p=params))
    ap = argparse.ArgumentParser()
    audit_mod.add_rtl_args(ap)
    a = ap.parse_args(["--rtl-files", "x.sv", "--top", "t", "--param", "W=3", "--define", "SIM_MODEL", "--define", "N=2"])
    audit_mod.rtl_from_args(ap, a)
    assert seen == {"d": {"SIM_MODEL": None, "N": "2"}, "p": {"W": 3}}


def test_live_build_refers_to_the_plugin_stencil_by_absolute_path(fake, tmp_path, monkeypatch, capsys):
    """A bare `visiowork.vssx` is only found when it is open / beside the document: live builds name the plugin's own file."""
    seen = []
    real = com.apply
    monkeypatch.setattr(com, "apply", lambda path, ops, page=1: (seen.append(ops), real(path, ops, page))[1])
    sp = tmp_path / "s.yaml"
    sp.write_text(yaml.safe_dump(base()))
    cli.main(["schem", "build", "--via", "com", "--doc", DOC, "--spec", str(sp)])
    wd = tmp_path / "w.json"
    wd.write_text(json.dumps({"signal": [{"name": "d", "wave": "01"}]}))
    cli.main(["wave", "import", "--via", "com", "--page", "1", "--doc", DOC, "--wavedrom", str(wd)])
    drops = [op["master"] for ops in seen for op in ops.ops if op["kind"] == "drop"]
    assert len(seen) == 2 and drops
    assert all(m.split("!")[0].lower().endswith("visiowork.vssx") and m.split("!")[0] != "visiowork.vssx" for m in drops)


# ---- final-review fixes
def test_wave_import_requires_page(fake, tmp_path, capsys):
    wd = tmp_path / "w.json"
    wd.write_text(json.dumps({"signal": [{"name": "clk", "wave": "p...."}]}))
    with pytest.raises(SystemExit) as e:
        cli.main(["wave", "import", "--via", "com", "--doc", DOC, "--wavedrom", str(wd)])
    assert e.value.code == 2


def test_page_add_and_size(fake, capsys):
    assert cli.main(["page", "add", "--via", "com", "--doc", DOC, "--name", "N1", "--width", "20", "--height", "7"]) == 0
    assert cli.main(["page", "add", "--via", "com", "--doc", DOC]) == 0
    assert [p.name for p in fake.doc.pages] == ["Page-1", "N1", "Page-3"]
    assert cli.main(["page", "size", "--via", "com", "--doc", DOC, "--page", "2", "--width", "30", "--height", "9"]) == 0
    assert (fake.doc.pages[1].width, fake.doc.pages[1].height) == (30, 9)
    assert cli.main(["page", "size", "--via", "com", "--doc", DOC, "--page", "9", "--width", "3", "--height", "9"]) == 2


def test_dry_run_auto_adds_pages(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path))
    wd = tmp_path / "w.json"
    wd.write_text(json.dumps({"signal": [{"name": "clk", "wave": "p...."}]}))
    assert cli.main(["wave", "import", "--wavedrom", str(wd), "--page", "3", "--dry-run"]) in (0, 1)


def test_errors_map_to_rc2(monkeypatch, tmp_path, capsys):
    from visiowork.rtl.yosys import YosysError
    bad = tmp_path / "bad.yaml"
    bad.write_text("a: [unclosed\n")
    assert cli.main(["schem", "build", "--spec", str(bad), "--dry-run"]) == 2
    assert "error" in capsys.readouterr().err
    monkeypatch.setattr(audit_mod, "rtl_from_args", lambda ap, a: (_ for _ in ()).throw(YosysError("boom")))
    sp = tmp_path / "s.yaml"
    from tests.unit.test_schem_spec import base
    sp.write_text(yaml.safe_dump(base()))
    assert cli.main(["schem", "build", "--spec", str(sp), "--dry-run", "--rtl-files", "x.sv", "--top", "t"]) == 2
    assert "boom" in capsys.readouterr().err


def test_audit_prints_summary_and_fix_exports(fake, tmp_path, capsys):
    rep = tmp_path / "r.yaml"
    cli.main(["audit", "--doc", DOC, "--report", str(rep)])
    out = capsys.readouterr().out
    assert "status:" in out and "errors:" in out
    from visiowork.lint import runner
    orig = runner.run

    def run(doc, rules, ctx=None, fix=False):
        r = orig(doc, rules, ctx, fix)
        r.fixed_pages.append(1) if fix else None
        return r

    monkeypatch_run = pytest.MonkeyPatch()
    monkeypatch_run.setattr(runner, "run", run)
    try:
        cli.main(["audit", "--doc", DOC, "--report", str(rep), "--fix"])
    finally:
        monkeypatch_run.undo()
    assert fake.log["export"] and fake.log["export"][0][0] == 1
    assert "png:" in capsys.readouterr().out


def test_wave_import_colors_option(fake, tmp_path, capsys):
    wd = tmp_path / "w.json"
    wd.write_text(json.dumps({"signal": [{"name": "d", "wave": "01.0."}]}))
    cli.main(["wave", "import", "--page", "1", "--doc", DOC, "--wavedrom", str(wd), "--colors", "d=#1450be", "--dry-run"])
    out = capsys.readouterr().out
    ops = pathlib.Path(re.search(r"ops: (\S+)", out).group(1))
    assert '"Color": "#1450be"' in ops.read_text(encoding="utf-8")
    assert cli.main(["wave", "import", "--page", "1", "--doc", DOC, "--wavedrom", str(wd), "--colors", "nope=#fff", "--dry-run"]) == 2
    assert "nope" in capsys.readouterr().err


def test_wave_import_non_adjacent_span_exits_2(fake, tmp_path, capsys):
    wd = tmp_path / "w.json"
    wd.write_text("{signal:[{name:'a',wave:'01'},{name:'b',wave:'01'},{name:'c',wave:'01'}],"
                  "visiowork:{spans:[{lanes:['a','c'],start:0,end:1,label:'x',color:'red'}]}}")
    assert cli.main(["wave", "import", "--via", "com", "--page", "1", "--doc", DOC, "--wavedrom", str(wd)]) == 2
    assert "not adjacent" in capsys.readouterr().err


def test_wave_add_lane_and_target_required(fake, tmp_path, capsys):
    wd = tmp_path / "w.json"
    wd.write_text(json.dumps({"signal": [{"name": "a", "wave": "01"}, {"name": "b", "wave": "10"}]}))
    cli.main(["wave", "import", "--via", "com", "--page", "1", "--doc", DOC, "--wavedrom", str(wd)])
    fake.log["export"].clear()
    assert cli.main(["wave", "add-lane", "--doc", DOC, "--after", "a", "--name", "c", "--cycles", "2", "--value", "x"]) == 0
    assert len(fake.log["export"]) == 1
    capsys.readouterr()
    cli.main(["wave", "readback", "--doc", DOC, "--page", "1"])
    sig = json.loads(capsys.readouterr().out)["signal"]
    assert [(s["name"], s["wave"]) for s in sig] == [("a", "01"), ("c", "x."), ("b", "10")]
    assert cli.main(["wave", "add-lane", "--doc", DOC, "--after", "nope", "--name", "z"]) == 2
    with pytest.raises(SystemExit):
        cli.main(["wave", "set-period", "--doc", DOC, "--period", "2"])              # no target: refuse
    assert cli.main(["wave", "insert-cycle", "--doc", DOC, "--col", "1", "--count", "2", "--lanes", "a"]) == 0


def test_cli_schem_build_offset_scope_dry_run(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path))
    sp = tmp_path / "s.yaml"
    sp.write_text(yaml.safe_dump(base()))
    rc = cli.main(["schem", "build", "--spec", str(sp), "--dry-run", "--offset", "0,9", "--scope", "a"])
    out = capsys.readouterr().out
    assert rc in (0, 1) and "status:" in out
    p = [l.split(": ", 1)[1] for l in out.splitlines() if l.startswith("ops:")][0]
    ops = json.loads(pathlib.Path(p).read_text())["ops"]
    drops = [o for o in ops if o["kind"] == "drop"]
    assert drops and all(o["data"]["Scope"] == "a" for o in drops)
    assert min(o["y"] for o in drops) > 9
    sim = FakeVisio()
    o = Ops()
    o.ops = ops
    sim.apply(o, 1)
    assert all(s.data.get("Scope") == "a" for s in sim.doc.pages[0].shapes.values())


def test_cli_offset_off_page_and_bad_format(tmp_path, capsys):
    sp = tmp_path / "s.yaml"
    sp.write_text(yaml.safe_dump(base()))
    assert cli.main(["schem", "build", "--spec", str(sp), "--dry-run", "--offset=-5,0"]) == 2
    assert "off page" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        cli.main(["schem", "build", "--spec", str(sp), "--dry-run", "--offset", "abc"])


def test_audit_scope_flag_and_post_audit_uses_scope(fake, tmp_path, capsys):
    from visiowork.model import Connect, Shape
    def shp(i, x, y, master, data, one_d=False):
        return Shape(i, f"S{i}", master, "", data, {}, (x, y), (1.0, 0.6), one_d, 1)
    pg = fake.doc.pages[0]
    for s in (shp(9001, 1, 5, "DFF", {"Inst": "a", "Scope": "a"}), shp(9002, 7, 5.5, "DFF", {"Inst": "b", "Scope": "a"}),
              shp(9050, 0, 0, None, {"Net": "nA", "Primary": "b.d", "Role": "data", "Scope": "a"}, True)):
        pg.shapes[s.id] = s
    pg.connects += [Connect(9050, "begin", 9001, "q", x=2.0, y=5.0), Connect(9050, "end", 9002, "d", x=6.0, y=5.5)]
    sp = tmp_path / "s.yaml"
    sp.write_text(yaml.safe_dump(base()))
    cli.main(["schem", "build", "--via", "com", "--doc", DOC, "--spec", str(sp), "--scope", "b", "--offset", "0,9"])
    assert "nA" not in capsys.readouterr().out                      # scope a's violation is not b's business
    rep = tmp_path / "r.yaml"
    cli.main(["audit", "--doc", DOC, "--scope", "a", "--report", str(rep)])
    assert "nA" in rep.read_text()
    cli.main(["audit", "--doc", DOC, "--scope", "b", "--report", str(rep)])
    assert "nA" not in rep.read_text()
    cli.main(["audit", "--doc", DOC, "--report", str(rep)])          # no scope: every scope on its own, a's violation is there
    assert "nA" in rep.read_text()


BLOCK_EX = pathlib.Path(__file__).parents[2] / "skills" / "drawing-block-diagram"


@pytest.mark.parametrize("name", ["example-small.yaml", "example-large.yaml"])
def test_cli_block_build_dry_run_examples(monkeypatch, tmp_path, capsys, name):
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path))
    assert cli.main(["block", "build", "--spec", str(BLOCK_EX / name), "--dry-run"]) == 0
    assert "status: PASS" in capsys.readouterr().out


def test_dry_run_rejects_long_labels(monkeypatch, tmp_path, capsys):
    d = yaml.safe_load((BLOCK_EX / "example-small.yaml").read_text())
    d["edges"][0]["label"] = "x" * 21
    sp = tmp_path / "long.yaml"
    sp.write_text(yaml.safe_dump(d))
    monkeypatch.setattr(cli, "OUT_DIR", str(tmp_path))
    assert cli.main(["block", "build", "--spec", str(sp), "--dry-run"]) == 2
    assert "label longer than 20" in capsys.readouterr().err
    d = yaml.safe_load((BLOCK_EX / "example-small.yaml").read_text())
    d["blocks"][0]["note"] = "n" * 25
    sp.write_text(yaml.safe_dump(d))
    assert cli.main(["block", "build", "--spec", str(sp), "--dry-run"]) == 2
    assert "note longer than 24" in capsys.readouterr().err


def test_build_refuses_nonempty_page(fake, capsys):
    ex = str(BLOCK_EX / "example-small.yaml")
    assert cli.main(["block", "build", "--via", "com", "--doc", DOC, "--spec", ex]) in (0, 1)
    n = len(fake.log["apply"])
    assert n == 1 and fake.log["export"]
    capsys.readouterr()
    assert cli.main(["block", "build", "--via", "com", "--doc", DOC, "--spec", ex]) == 2
    assert "page already has a block diagram; use the edit commands" in capsys.readouterr().err
    assert len(fake.log["apply"]) == n                       # nothing drawn


def test_block_build_links_only_existing_pages(fake, capsys):
    fake.apply(_page_ops_named("alarm_hub"), 1)
    assert cli.main(["block", "build", "--via", "com", "--doc", DOC, "--spec", str(BLOCK_EX / "example-large.yaml")]) in (0, 1)
    assert [s.link for s in fake.doc.pages[0].shapes.values() if s.link] == ["alarm_hub"]


def test_block_post_audit_reads_one_page_and_names_only(fake, capsys):
    fake.apply(_page_ops_named("alarm_hub"), 1)
    fake.log["read_pages"] = []
    assert cli.main(["block", "build", "--via", "com", "--doc", DOC, "--spec", str(BLOCK_EX / "example-small.yaml"), "--page", "2"]) in (0, 1)
    # I6: the empty-page check reads only the target page (never the whole document) + a names-only call; the post-audit reads the page again
    assert fake.log["read_pages"] == [2, 2] and fake.log["names"] == 2


def test_block_post_audit_b010_uses_names(fake, capsys):
    fake.apply(_page_ops_named("other"), 1)
    assert cli.main(["block", "build", "--via", "com", "--doc", DOC, "--spec", str(BLOCK_EX / "example-large.yaml")]) in (0, 1)
    out = capsys.readouterr().out
    assert "B010" in out and "alarm_hub" in out          # the link target page does not exist


def _page_ops_named(name):
    o = Ops()
    o.add("add_page", name=name, width=11, height=8.5)
    return o


def test_block_build_two_scopes_on_one_page(fake, capsys):
    ex = str(BLOCK_EX / "example-small.yaml")
    assert cli.main(["block", "build", "--via", "com", "--doc", DOC, "--spec", ex, "--scope", "a"]) in (0, 1)
    assert cli.main(["block", "build", "--via", "com", "--doc", DOC, "--spec", ex, "--scope", "b", "--offset", "0,12"]) in (0, 1)
    assert len(fake.log["apply"]) == 2 and len(fake.doc.pages[0].layers) == 3
