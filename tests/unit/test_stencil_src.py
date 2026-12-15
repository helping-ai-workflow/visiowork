"""Stencil source (YAML) checks — no Visio needed."""
import re

import pytest

from visiowork.stencil import build
from visiowork.stencil.schema import MasterSrc, StencilSrcError

CP_RULES = {
    "gate": {f"in{i}" for i in range(1, 9)} | {"out"},
    "ff": {"d", "clk", "en", "q", "qn", "set", "clr"},
    "sync_cell": {"d", "clk", "rst", "q"},
    "port": {"p", "x"},
    "junction": {"c", "r"},
    "WaveBlock": {"l", "r", "lt", "lb", "rt", "rb"},
    "WaveLane": set(), "WaveDiagram": set(), "WaveFrame": set(), "WaveTail": set(), "WaveName": set(), "WaveBlockPhase": set(), "WaveHeader": set(), "WaveSpan": set(),
    "WaveEdge": set(), "Module": set(), "Text": set(),
}


@pytest.fixture(scope="module")
def srcs():
    return {m.name: m for m in build.load_sources(build.SRC_DIR)}


@pytest.fixture(scope="module")
def masters():
    return build.expand(build.load_sources(build.SRC_DIR))


def test_every_family_present(srcs):
    assert set(srcs) == set(CP_RULES)


def test_every_master_has_named_cps(srcs):
    for name, m in srcs.items():
        names = [c.name for c in m.cps]
        assert names or CP_RULES[name] == set(), name
        assert all(re.fullmatch(r"[a-z][a-z0-9]*", n) for n in names), (name, names)
        assert len(names) == len(set(names)), (name, names)
        assert set(names) == CP_RULES[name], (name, names)


def test_gate_preallocates_8_inputs(srcs):
    g = srcs["gate"]
    ins = [c for c in g.cps if c.name.startswith("in")]
    assert [c.name for c in ins] == [f"in{i}" for i in range(1, 9)]
    assert all(c.noshow for c in ins), "unused inputs must be NoShow-able, not deleted"
    assert g.props["Inputs"].format == "2;3;4;5;6;7;8"
    assert g.props["Type"].format == "AND;OR;XOR;BUF"
    # one lead line per input pre-drawn
    assert sum(1 for s in g.geometry if s.role.startswith("lead_in")) == 8


def test_sync_cell_has_single_rst_pin(srcs):
    s = srcs["sync_cell"]
    names = [c.name for c in s.cps]
    assert names.count("rst") == 1
    assert not any(n in names for n in ("set", "clr", "srst")) and not any(re.fullmatch(r"rst\d+", n) for n in names)
    assert set(s.props) >= {"Stages", "ResetValue", "Width", "Expand"}
    assert s.props["Stages"].format == "2;3"


def test_presets_only_override_props(srcs):
    for m in srcs.values():
        for p in m.presets:
            assert set(p.raw) <= {"name", "label", "prompt", "props"}, (m.name, p.name, p.raw)
            for k, v in p.props.items():
                assert k in m.props, (m.name, p.name, k)
                fmt = m.props[k].format
                if m.props[k].type == "list":
                    assert str(v) in fmt.split(";"), (m.name, p.name, k, v)


def test_expected_presets(masters):
    names = {m.name for m in masters}
    assert {"AND2", "NAND2", "OR2", "NOR2", "XOR2", "XNOR2", "INV", "BUF",
            "DFF", "DFF-CLR", "DFF-SET", "DFFE"} <= names
    by = {m.name: m for m in masters}
    assert by["NAND2"].props["InvertOut"].default == "1"
    assert by["INV"].props["Type"].default == "BUF"
    assert by["DFF-CLR"].props["Reset"].default == "ACLR"
    # a preset differs from its base only in prop defaults (and naming)
    base = by["gate"]
    for n in ("AND2", "NOR2", "INV"):
        assert by[n].geometry == base.geometry and by[n].cps == base.cps and by[n].actions == base.actions


def test_gate_types_are_ansi_only(srcs):
    # IEC rectangular symbols label the body "&" / "≥1" / "=1"; ANSI distinctive shapes carry no such text.
    for m in srcs.values():
        texts = [m.label, m.prompt, *(l.text or "" for l in m.labels)]
        texts += [p.format or "" for p in m.props.values()] + [p.label for p in m.props.values()]
        texts += [a.menu for a in m.actions] + [p.label or "" for p in m.presets]
        for t in texts:
            assert "≥1" not in t and ">=1" not in t and "=1" != t.strip(), (m.name, t)
            assert not re.search(r"(^|\s)&(\s|$)", t), (m.name, t)
    assert set(srcs["gate"].props["Type"].format.split(";")) == {"AND", "OR", "XOR", "BUF"}


def test_visible_masters_have_bilingual_label_and_prompt(masters):
    vis = [m for m in masters if not m.hidden]
    assert len(vis) >= 15
    for m in vis:
        assert re.search(r"[\u4e00-\u9fff]", m.label), (m.name, m.label)
        assert m.label.startswith(m.name), (m.name, m.label)
        assert re.search(r"[\u4e00-\u9fff]", m.prompt), (m.name, m.prompt)
    hidden = {m.name for m in masters if m.hidden}
    assert {"gate", "ff"} <= hidden


def test_every_master_has_inst_and_domain(masters):
    for m in masters:
        if m.name == "Module":             # container: Inst / Title / Omit, no domain colouring
            assert {"Inst", "Title", "Omit", "DomainColor"} <= set(m.props)
            continue
        if m.name == "Text":     # Text: free text, never linted
            assert not {"Inst", "Domain", "DomainColor"} & set(m.props), m.name
            continue
        if m.name.startswith("Wave"):      # waveform masters have their own Shape Data (common: false)
            assert not {"Inst", "Domain", "DomainColor"} & set(m.props), m.name
            continue
        assert {"Inst", "Domain", "DomainColor"} <= set(m.props), m.name


def test_user_facing_switches_are_fixed_lists(srcs):
    want = {"gate": ["Type", "Inputs", "InvertOut"], "ff": ["Type", "Reset", "Edge", "Outputs", "SyncStage"],
            "sync_cell": ["Stages", "ResetValue", "Expand"], "port": ["Dir", "NC", "Hidden"]}
    for fam, props in want.items():
        for p in props:
            assert srcs[fam].props[p].type == "list", (fam, p)
            assert srcs[fam].props[p].default in srcs[fam].props[p].format.split(";"), (fam, p)


def test_actions_use_setf_getref_only(srcs):
    for m in srcs.values():
        for a in m.actions:
            if m.name == "WaveBlock":
                continue   # live-wave menu: flyout parent (0), SETF(Prop.Value / User.Ign / lane Clip) + DOCMD list insert / data dialog (own test below)
            if m.name == "WaveLane":
                continue   # lane menu: flyout parent (0) + SETF / DOCMD insert chains (own test below)
            if a.action:
                assert a.action.startswith("SETF(GetRef(Prop."), (m.name, a.name, a.action)
                assert "RUNADDON" not in a.action and "CALLTHIS" not in a.action


def test_domain_colors_come_from_theme(masters):
    theme = build.load_theme(build.SRC_DIR)
    keys = [d["key"] for d in theme["domains"]]
    for m in masters:
        if m.name.startswith("Wave") or m.name in ("Module", "Text"):
            continue
        assert m.props["DomainColor"].format == ";".join(keys)
        assert "Prop.DomainColor" in m.cells["LineColor"], m.name


def test_build_spec_parks_noshow_cps_and_flags_them(masters):
    spec = build.build_spec(masters)
    g = next(x for x in spec["masters"] if x["name"] == "gate")
    users = {u["name"]: u["formula"] for u in g["user"]}
    assert "ns_in5" in users and "5>User.N" in users["ns_in5"].replace(" ", "")
    cp = next(c for c in g["cps"] if c["name"] == "in5")
    assert cp["x"].startswith("IF(User.ns_in5,")
    assert "out" in [c["name"] for c in g["cps"]] and "ns_out" not in users
    # every formula is fully expanded (no template tokens left besides {P} in labels)
    blob = repr(spec).replace("{P}", "").replace("{LQ}", "").replace("{REFS}", "").replace("{S}", "")   # the wave_tail composite fills these in at build time
    assert not re.search(r"\{[A-Za-z_.]+\}", blob), re.findall(r"\{[A-Za-z_.]+\}", blob)[:5]


def test_invalid_source_is_rejected(tmp_path):
    (tmp_path / "_theme.yaml").write_text((build.SRC_DIR / "_theme.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "bad.yaml").write_text("name: bad\nsize: {w: 1, h: 1}\ncps: [{name: x, x: 0, y: 0}, {name: x, x: 1, y: 0}]\n",
                                       encoding="utf-8")
    with pytest.raises(StencilSrcError, match="duplicate"):
        build.load_sources(tmp_path)


def test_masters_are_msrc():
    assert all(isinstance(m, MasterSrc) for m in build.load_sources(build.SRC_DIR))


def test_row_names_unique_case_insensitively(masters):
    # Visio matches row names case-insensitively across a shape: cp "d" next to User.D was silently renamed "D".
    for m in masters:
        names = list(m.user) + list(m.props) + [c.name for c in m.cps] + [a.name for a in m.actions]
        names += [f"ns_{c.name}" for c in m.cps if c.noshow] + ([] if "One" in m.user else ["One"])
        low = [n.lower() for n in names]
        assert len(low) == len(set(low)), (m.name, sorted({n for n in low if low.count(n) > 1}))


def test_committed_stencil_matches_yaml():
    # staleness guard: the build writes the hash of the normalized build spec (+ COM builder) next to the .vssx
    f = build.hash_path(build.OUT_VSSX)
    assert f.exists(), "stencil not built: python -m visiowork.stencil.build"
    assert f.read_text().split()[0] == build.spec_hash(), "stencil/visiowork.vssx is stale: rebuild it"


def test_spec_hash_tracks_yaml_changes(tmp_path):
    import shutil
    for p in build.SRC_DIR.glob("*.yaml"):
        shutil.copy(p, tmp_path / p.name)
    h0 = build.spec_hash(tmp_path)
    assert h0 == build.spec_hash()
    g = tmp_path / "gate.yaml"
    g.write_text(g.read_text(encoding="utf-8").replace("size: {w: 1.0,", "size: {w: 1.1,"), encoding="utf-8")
    assert build.spec_hash(tmp_path) != h0


def test_inverted_pins_keep_cp_x(srcs):
    # ANSI: the bubble touches the body and the lead runs outwards from it; the cp stays at the lead end
    # whether or not the pin is inverted (inversion never moves a connection point).
    for fam, pins in {"gate": [f"in{i}" for i in range(1, 9)] + ["out"], "ff": ["clk", "en", "d", "q", "qn"]}.items():
        for p in pins:
            x = srcs[fam].cp(p).x
            assert "Mask" not in x and "Inv" not in x, (fam, p, x)


WAVE_VISIBLE = {"WaveDiagram", "WaveSpan", "WaveEdge"}
WAVE_HIDDEN = {"WaveBlock", "WaveName", "WaveBlockPhase", "WaveLane", "WaveHeader", "WaveFrame", "WaveTail"}


def test_wave_stencil_visibility_and_naming(srcs):
    assert {n for n in srcs if n.startswith("Wave")} == WAVE_VISIBLE | WAVE_HIDDEN
    for n in WAVE_HIDDEN:
        assert srcs[n].hidden, n
    for n in WAVE_VISIBLE:
        m = srcs[n]
        assert not m.hidden and m.prompt and re.search(r"[\u4e00-\u9fff]", m.prompt), n
        assert re.search(r"[\u4e00-\u9fff]", m.label) and m.label.startswith(n), n


def _follow_ok(m, xt):
    """a lane member follows its lane with ABSOLUTE self-correcting SETF targets, only while a top-level shape (TL=1)."""
    for k in ("TL", "Go", "PX", "PT", "Fy", "Fx", "LL", "Lo", "LK", "LP"):
        assert k in m.user, (m.name, k)
    assert "SETF(GetRef(PinY),LISTSHEETREF()!User.PT-Height+LocPinY)" in m.user["Fy"]          # absolute, not PinY+delta
    assert f"SETF(GetRef(PinX),({xt})+LocPinX)+SETF(GetRef(User.LL)," in m.user["Fx"]               # absolute target, page coords
    assert "User.TL=1" in m.user["Fx"] and "User.TL=1" in m.user["Fy"]
    assert m.size["w"].startswith("GUARD(") and m.cells["Height"].startswith("GUARD(IF(AND(User.TL>=0,IFERROR(LISTSHEETREF()!User.Del=1,FALSE)),0.002,")


def test_wave_block_contract(srcs):
    b = srcs["WaveBlock"]
    assert list(b.props) == ["Value", "Label", "Node"]                      # the block carries its own value; no Entry (edges are live), Cycles not Shape Data
    assert b.props["Value"].format == "0;1;x;z;=;p;n;|" and b.props["Value"].default == ""   # explicit values only: never "."
    assert b.user["msvShapeCategories"] == '"WaveBlock"' and "Entry" not in b.props
    assert "LISTSHEETREF()!User.U" in b.size["w"] and "LISTSHEETREF()!User.Per" in b.size["w"]
    # publish into the lane slot (per-slot write) and read the predecessor back from the lane's Join
    assert 'SETF("Sheet."&LISTSHEETREF()!ID()&"!User.Sl"&User.Idx' in b.user["Out"]
    assert "LISTSHEETREF()!User.Join" in b.user["Pb"] and "User.TL>=0" in b.user["Pb"] and "LISTORDER()" in b.user["Ord"]
    # the cell index is the rank among the cells, from the pad's published order PdO and the phase spacer's PhO (robust to LISTORDER holes)
    assert b.user["Idx"] == "User.Ord-IFERROR(LISTSHEETREF()!User.PdO,2)-IF(User.Ord>IFERROR(LISTSHEETREF()!User.PhO,3),1,0)"
    _follow_ok(b, "LISTSHEETREF()!User.PX+0.00001+LISTSHEETREF()!User.NC+LISTSHEETREF()!Prop.Phase*LISTSHEETREF()!User.U+(User.Idx-1)*Width")
    assert b.geometry[0].noshow == "IFERROR(LISTSHEETREF()!User.Del=1,FALSE)"         # the hit area vanishes with a deleted lane
    assert b.cells["LineColorTrans"] == "IFERROR(IF(User.One*LISTSHEETREF()!User.Del=1,1,0),0)"
    assert b.cells["Char.ColorTrans"] == "IF(AND(User.Show,IFERROR(LISTSHEETREF()!User.Del=0,TRUE)),0,1)" and b.text["field"] == "User.FLab"
    assert "LISTSHEETREF()!User.Clip" in b.user["Mat"]
    # typed text that is just the field-displayed label is not typing (a label 0/1/x/z must stay data)
    assert "NOT(STRSAME(User.Tx,User.FLab))" in b.user["UseTx"]
    # character classes: u/h = high, d/l = low (WaveDrom level letters), data digits 2-9 = data
    assert '"1hHuU"' in b.user["Ke"] and '"0lLdD"' in b.user["Ke"] and '"1hHuU"' in b.user["Kp"] and '"0lLdD"' in b.user["Kp"]
    roles = [g.role for g in b.geometry]
    assert roles == ["hit", "level_high", "level_low", "edge_rise", "edge_fall", "edge_cross", "edge_z", "level_z", "data",
                     "unknown", "clock_p", "clock_n", "gap"]
    # the right-click menu is ONE top-level "visiowork" item with flyout children in a fixed order (設為 data between z and 設 data…)
    acts = {a.name: a for a in b.actions}
    top = [a for a in b.actions if not a.flyout]
    assert [a.menu for a in top] == ["visiowork"] and top[0].sort == "00"
    kids = sorted((a for a in b.actions if a.flyout), key=lambda a: a.sort)
    assert [a.menu for a in kids] == ["設為 0", "設為 1", "設為 x", "設為 z", "設為 data", "設 data…", "插入下一格", "插入上一格"]
    assert [a.sort for a in kids] == ["01", "02", "03", "04", "05", "06", "07", "08"]
    assert "DOCMD(1312)" in acts["Vd"].action and "DOCMD(2271)" in acts["InsNext"].action and "DOCMD(2270)" in acts["InsPrev"].action
    for n, v in (("V0", "0"), ("V1", "1"), ("Vx", "x"), ("Vz", "z"), ("Vd", "=")):
        assert f'SETF(GetRef(Prop.Value),"""{v}""")' in acts[n].action and "User.Ign" in acts[n].action, n
    # 設為 data (no dialog): Value "=", label = the previous cell's label when that cell is data, else empty
    vq = acts["Vq"].action
    assert 'IF(STRSAME(LEFT(User.Pi,1),"="),MID(User.Pi,2,99),"")' in vq and 'SETF(GetRef(Prop.Value),"""=""")' in vq and "DOCMD" not in vq
    # 設 data…: the Shape Data dialog opens pre-filled with the label the cell shows now
    assert acts["Vd"].action.startswith('SETF(GetRef(Prop.Label),"""" & User.Lbl & """")+') and acts["Vd"].action.index("Prop.Label") < acts["Vd"].action.index("DOCMD")
    assert all("RUNADDON" not in a.action and "CALLTHIS" not in a.action for a in b.actions)
    # a geometry section only reads the block's own User cells, except the deleted-lane switch of the hit area
    for g in b.geometry:
        for r in g.rows:
            assert "LISTSHEETREF" not in (r.x + r.y) and "Sheet." not in (r.x + r.y)
        assert "LISTSHEETREF" not in g.noshow or g.role == "hit"


def test_wave_pad_phase_and_tail_follow_their_lane(srcs):
    n, p, t = srcs["WaveName"], srcs["WaveBlockPhase"], srcs["WaveTail"]
    _follow_ok(n, "LISTSHEETREF()!User.PX+0.00001")
    _follow_ok(p, "LISTSHEETREF()!User.PX+0.00001+LISTSHEETREF()!User.NC")
    _follow_ok(t, "LISTSHEETREF()!User.PX")
    assert not n.geometry and n.text.get("clear")                         # no geometry, no text: never a hit target (the name is the lane's text)
    assert "User.PdO" in n.user["PD"] and "User.TL=1" in n.user["PD"]    # the pad publishes its list order, only as a top-level shape
    assert "User.PhO" in p.user["PO"]                                     # the phase spacer publishes its list order
    assert p.cells["LineColorTrans"] == "IFERROR(IF(User.One*LISTSHEETREF()!User.Del=1,1,0),0)"
    assert p.user["Ld"] and "Lo" in p.user and p.user["Lo"] == "-1"       # lead-low and the order tracker are different rows (Visio rows are case-insensitive)
    assert "User.One*LISTSHEETREF()" in n.size["w"] and "User.One*LISTSHEETREF()" in p.size["w"]


def test_wave_lane_contract(srcs):
    l = srcs["WaveLane"]
    assert l.hidden and l.base["master"] == "Entity" and l.base["stencil"] == "DBUML_M.VSSX" and l.base["delete_subshapes"] == [3, 2]
    assert l.base["delete_all_actions"] and l.base["pre_delete_user_rows"] == ["msvSDListItemMaster*"]
    # ONE list per lane (no list inside a list): a real List from the start, the text is the signal name
    assert l.user["msvStructureType"] == '"List"' and l.user["Booted"] == "1" and l.cells["EventDrop"] == "0"
    assert l.cells["EventDblClick"] == "OPENTEXTWIN()" and l.cells["HideText"] == "FALSE"
    assert l.user["msvSDListDirection"] == "0" and l.text.get("clear")
    # real-UI fixes (headless COM hides all of them)
    assert l.user["msvSDContainerRequiredCategories"] == '"WaveBlock"'    # the UI adds any overlapping shape to a container
    assert l.cells["SelectMode"] == "0" and l.cells["LockDelete"] == "1"
    assert l.user["PhO"] == "3" and l.user["PdO"] == "2"
    assert "ABS(User.PT-User.TY)" in l.user["Fy"] and "SETF(GetRef(PinY),User.TY-Height+LocPinY)" in l.user["Fy"] and "User.Live=1" in l.user["Fx"]
    assert l.cells["Char.ColorTrans"] == "IF(User.Del=1,1,0)"
    body = l.base["subshape_cells"]["1"]
    assert body["FillForegndTrans"] == "1" and "User.Del=1,0" in body["Width"] and "User.TL=1" in body["FillPattern"]
    assert [l.user[f"msvSDListItemMaster{i}"] for i in (1, 2, 3, 4, 68)] == \
        ['USE("WaveName")', 'USE("WaveName")', 'USE("WaveBlockPhase")', 'USE("WaveBlock")', 'USE("WaveBlock")']
    assert "msvSDListItemMaster69" not in l.user
    # the lane reads Unit / NameCol of its diagram through its own D references (fallback 0.5 / 1.5 outside a diagram)
    assert {"Lane", "Period", "Phase", "Src", "Async", "Color", "Weight"} <= set(l.props) and not {"Unit", "NameCol"} & set(l.props)
    assert "User.DU" in l.user["U"] and "User.DNC" in l.user["NC"]
    cap = int(build.load_theme(build.SRC_DIR)["wave"]["cap"])
    assert cap == 400 and l.user["Cap"] == "400"                              # spec 5.6 limit
    assert [f"Sl{i}" for i in range(1, cap + 1)] == [k for k in l.user if re.fullmatch(r"Sl\d+", k)]
    chunks = [k for k in l.user if re.fullmatch(r"Join\d+", k)]
    assert len(chunks) == 8 and max(len(l.user[c]) for c in chunks) < 1500
    assert l.user["Join"] == '&"~"&'.join(f"User.{c}" for c in chunks)
    assert l.icon_draw and l.icon_draw["strokes"] and l.after == "WaveBlock"
    # registration (live slot of D), publication and the soft delete
    assert "User.DFree<=32" in l.user["Reg"] and 'SETF("Sheet."&User.DID&"!User.P"&User.DFree' in l.user["Reg"]
    assert "LISTMEMBERCOUNT()-3-User.Sp" in l.user["Pub"]
    assert l.user["PubPos"].startswith("IF(User.Del=1,1000000000,")


def test_wave_lane_menu_order_and_q10_action_chains(srcs):
    l = srcs["WaveLane"]
    top = [a for a in l.actions if not a.flyout]
    assert [a.menu for a in top] == ["visiowork"] and top[0].sort == "00"
    kids = sorted((a for a in l.actions if a.flyout), key=lambda a: a.sort)
    assert [a.menu for a in kids] == ["在下方新增訊號", "在上方新增訊號", "刪除這條訊號"]
    ins = {a.menu: a.action for a in kids}
    for k in ("在下方新增訊號", "在上方新增訊號"):
        a = ins[k]
        # Bring Forward (1045) runs first while the clicked lane alone is selected (Ctrl+Z gives it back selected), then 2219 (members only,
        # primary = pad), 2271 (fresh tail copy), 1052 (ungroup -> a top-level lane), 2499 (build its members), then the grow chain for > 8 cells
        assert "+DOCMD(1045)+DOCMD(2219)+DOCMD(2271)+DOCMD(1052)+DOCMD(2499)+" in a
        assert a.index("DOCMD(1045)") < a.index("DOCMD(2219)") < a.index("DOCMD(2271)") < a.index("DOCMD(1052)") < a.index("DOCMD(2499)")
        assert a.count("DOCMD(2271)") == 1 + 57 and "IF(User.SpNeed>=64,DOCMD(2271),0)" in a
        assert "RUNADDON" not in a and "CALLTHIS" not in a
    assert "User.NpB" in ins["在下方新增訊號"] and "User.Row+1" in ins["在下方新增訊號"]
    assert "User.NpA" in ins["在上方新增訊號"] and "SETF(GetRef(User.SpRow),User.Row)" in ins["在上方新增訊號"]
    assert ins["刪除這條訊號"] == "SETF(GetRef(User.Del),1)"                   # soft delete: the lane collapses, the tool sweeps it
    inv = {a.menu: a.invisible for a in kids}
    assert inv["刪除這條訊號"] == "OR(User.InD=0,User.Del=1,User.NL<=1)"       # the last signal cannot be deleted


def test_wave_frame_registry(srcs):
    f = srcs["WaveFrame"]
    assert f.hidden and f.user["msvShapeCategories"] == '"WaveDiagram"' and list(f.props) == ["Unit", "NameCol"]
    # D never is a click target: no fill, no line
    assert f.cells["FillPattern"] == "0" and f.cells["LinePattern"] == "0"
    # a live slot registry of 32 lanes; no order string and no counter is stored
    for i in (1, 32):
        for k in ("P", "I", "N", "W", "A", "Q", "R", "Nx", "Pv"):
            assert f"{k}{i}" in f.user, (k, i)
    assert "P33" not in f.user
    assert f.user["A5"] == "IFERROR(IF(AND(User.I5>0,User.P5>500,User.P5<100000000),1,0),0)"
    assert f.user["NL"].count("User.A") == 32 and f.user["Free"].startswith("MIN(IF(User.A1=0,1,99)")
    assert f.user["R2"].count("IF(User.Q") == 32 and f.user["Nx1"].startswith("MIN(") and f.user["Pv1"].startswith("MAX(")
    assert not {"Seq", "Order", "Count"} & set(f.user)
    assert f.size["w"] == "GUARD(User.M*2+MAX(User.MaxW,1))" and f.size["h"] == "GUARD(User.M*2+MAX(User.NL,1)*0.4)"


def test_wave_tail_and_diagram_composites(srcs):
    t, d = srcs["WaveTail"], srcs["WaveDiagram"]
    assert t.composite["kind"] == "wave_tail" and t.composite["tail_width"] == "0.00001" and t.after == "WaveLane"
    assert "{REFS}" in t.composite["go"] and "User.Ord>=2" in t.composite["go"]    # only the transient copy (order 2) hands out the references
    assert d.composite["kind"] == "wave_diagram" and d.after == "WaveTail" and not d.hidden and d.icon_draw
    assert d.composite["event_drop"] == "DOCMD(1052)+DOCMD(2219)"                 # lanes are never pre-selected after the drop
    assert [(x["name"], x["value"]) for x in d.composite["lanes"]] == [("clk", "pppppppp"), ("rst_n", "00111111")]
    spec = build.build_spec(build.expand(build.load_sources(build.SRC_DIR)))
    names = [m["name"] for m in spec["masters"]]
    assert names.index("WaveTail") > names.index("WaveLane") > names.index("WaveBlock") and names.index("WaveDiagram") > names.index("WaveTail")
    assert names.index("WaveFrame") < names.index("WaveTail")                    # composites are built last, in `after` order
    assert [e[0] for e in spec["wave_dref"]][-1] == "DSeq"                        # D's User.On is last: it switches the lane on


def test_wave_span_is_a_1d_rectangle_between_its_glued_ends(srcs):
    s = srcs["WaveSpan"]
    assert s.kind == "1d" and [g.role for g in s.geometry] == ["band"] and len(s.geometry[0].rows) == 5
    blob = " ".join(r.x + r.y for r in s.geometry[0].rows)
    assert all(t in blob for t in ("BeginX", "BeginY", "EndX", "EndY"))
    assert s.cells["FillPattern"] == "1" and set(s.props) == {"Label", "Color"}


def test_every_visible_wave_and_text_master_has_a_drawn_or_rendered_icon(srcs):
    for n in ("Text", "WaveHeader", "WaveLane", "WaveDiagram"):
        assert srcs[n].icon_draw and len(srcs[n].icon_draw["strokes"]) >= 2, n    # hand-drawn: an invisible box renders blank


def test_wave_name_phase_widths_use_list_ref_with_local_dependency(srcs):
    for n in ("WaveName", "WaveBlockPhase"):
        m = srcs[n]
        assert "User.One*LISTSHEETREF()" in m.size["w"]    # User.One keeps the formula live when mastered


def test_module_subshapes_use_domain_colour_of_the_container():
    """The Module sub-shapes (body / heading) read DomainColor / fill through {P} (the container sheet)."""
    m = next(x for x in build.load_sources(build.SRC_DIR) if x.name == "Module")
    body, head = m.base["subshape_cells"]["1"], m.base["subshape_cells"]["2"]
    assert "{P}!Prop.DomainColor" in body["LineColor"] and "{P}!Prop.DomainColor" in body["FillForegnd"]
    assert "{P}!Prop.DomainColor" in head["Char.Color"] and body["LinePattern"] == "2" and head["Para.HorzAlign"] == "0"
    theme = build.load_theme(build.SRC_DIR)
    assert all(d["fill"] in body["FillForegnd"] for d in theme["domains"][:-1])


def test_wave_span_default_fill_is_the_reference_reset_shading_from_the_theme(srcs):
    s = srcs["WaveSpan"]
    assert (s.user["R"], s.user["G"], s.user["B"]) == ("255", "225", "225")        # #ffe1e1, not the old yellow
    assert s.cells["FillForegndTrans"] == "0.5"


def test_committed_stencil_carries_no_personal_author_name():
    import zipfile
    from visiowork.stencil import build
    core = zipfile.ZipFile(build.OUT_VSSX).read("docProps/core.xml").decode("utf-8")
    assert "<dc:creator>visiowork</dc:creator>" in core and "<cp:lastModifiedBy>visiowork</cp:lastModifiedBy>" in core
