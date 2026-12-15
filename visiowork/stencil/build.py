"""Build stencil/visiowork.vssx from the YAML golden source in stencil/src/.

    python -m visiowork.stencil.build [--out stencil/visiowork.vssx] [--png stencil/preview.png]

YAML templating (expanded here, before anything reaches Visio):
  {T.<key>}  theme value from _theme.yaml `vars` ({T.domain_color} = the generated Domain colour formula)
  {<def>}    the master's own `defs:` entry (may itself use {i}/{v}/{T.x})
  {i} {v}    inside a list item carrying `each: "a..b"` (integers) or `each: [x, y]` ({v} = value, {i} = 1-based index)
  {P}        left as is: in group-master labels it is the group sheet (Sheet.<id>) — replaced by the COM builder
  {LQ} {REFS} {S}  left as is: placeholders the wave_tail composite fills in at build time
  {join:SEP|BODY|a..b}  BODY repeated for $j = a..b, joined with SEP (BODY may hold one level of {..} tokens)
  include: [name]  merge theme `includes.<name>` (user / cells) under the master's own user / cells
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import pathlib
import re
import shutil
import uuid
from dataclasses import replace

import yaml

from visiowork.stencil.schema import PROP_TYPES, MasterSrc, StencilSrcError, parse_master

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC_DIR = ROOT / "stencil" / "src"
OUT_VSSX = ROOT / "stencil" / "visiowork.vssx"
OUT_PNG = ROOT / "stencil" / "preview.png"
BUILDER_PS1 = ROOT / "scripts" / "com" / "stencil.ps1"
ROW_TAGS = {"moveto": 138, "lineto": 139, "arc": 140, "ellarc": 144, "ellipse": 143}
_TOKEN = re.compile(r"\{([A-Za-z_][A-Za-z0-9_.]*)\}")
_TOKEN_I = re.compile(r"\{([iv])\}")


def local_vssx(src=None) -> str:
    """Windows path of a copy of the plugin stencil under the Windows Temp dir (stencil-cache/<sha256[:16]>/visiowork.vssx).

    Visio opens the stencil by this path: opening it straight from the WSL share (\\\\wsl.localhost\\...) is slow and was seen
    to leave the masters unreadable ("master not found: ... WaveLane"). The copy is verified by sha256, reused when it is
    already there with the same hash, and a new stencil version gets a new folder. Outside WSL the file itself is used."""
    from visiowork import com

    src = pathlib.Path(src or OUT_VSSX)
    want = hashlib.sha256(src.read_bytes()).hexdigest()
    base = com.win_tmp()
    if not com._is_win(base):
        return str(src)
    d = pathlib.Path(com.to_wsl(base)) / "stencil-cache" / want[:16]
    dst = d / src.name
    if not (dst.exists() and hashlib.sha256(dst.read_bytes()).hexdigest() == want):
        d.mkdir(parents=True, exist_ok=True)
        tmp = d / f"{src.name}.{uuid.uuid4().hex[:6]}.tmp"
        shutil.copyfile(src, tmp)
        if hashlib.sha256(tmp.read_bytes()).hexdigest() != want:
            tmp.unlink()
            raise RuntimeError(f"stencil copy to {d} is corrupt (sha256 differs)")
        os.replace(tmp, dst)
    return com.to_win(str(dst))


# ---------------- theme + templating ----------------
def load_theme(src_dir=SRC_DIR) -> dict:
    path = pathlib.Path(src_dir) / "_theme.yaml"
    with open(path, encoding="utf-8") as f:
        theme = yaml.safe_load(f)
    doms = theme["domains"]
    formula = doms[-1]["rgb"]
    for d in reversed(doms[:-1]):
        formula = f'IF(STRSAME(Prop.DomainColor,"{d["key"]}"),{d["rgb"]},{formula})'
    theme.setdefault("vars", {})["domain_color"] = formula
    theme["vars"].update({k: str(v) for k, v in (theme.get("fragments") or {}).items()})
    theme["vars"]["domain_keys"] = ";".join(d["key"] for d in doms)
    # the same IF chains reading the DomainColor of the container sheet {P} (for a base master's sub-shapes)
    for var, key in (("domain_color_p", "rgb"), ("domain_fill_p", "fill")):
        f = doms[-1][key]
        for d in reversed(doms[:-1]):
            f = f'IF(STRSAME({{P}}!Prop.DomainColor,"{d["key"]}"),{d[key]},{f})'
        theme["vars"][var] = f
    # net roles: colour of a shape whose Shape Data `Role` picks one entry (the last = data is the default)
    net = theme["net"]
    keys = list(net["roles"])
    f = net["roles"]["data"]
    for k in reversed([k for k in keys if k != "data"]):
        f = f'IF(STRSAME(Prop.Role,"{k}"),{net["roles"][k]},{f})'
    theme["vars"]["role_color"] = f
    theme["vars"]["role_keys"] = ";".join(keys)
    theme["vars"]["net_weight"] = net["weight"]
    theme["vars"]["dot_r"] = f'{net["dot_diameter"] / 2:g} in'
    theme["vars"]["module_pattern"] = str(theme["module"]["line_pattern"])
    theme["vars"]["module_weight"] = theme["module"]["weight"]
    theme["vars"]["module_title_size"] = theme["module"]["title_size"]
    theme["vars"]["note_size"] = theme["text"]["note_size"]
    theme["vars"]["footnote_color"] = theme["text"]["footnote_color"]
    w = theme["wave"]
    theme["vars"]["wave_weight"] = str(w["weight"])
    for ch, v in zip("rgb", w["span_master"]["rgb"]):
        theme["vars"][f"wave_span_{ch}"] = str(v)
    theme["vars"]["wave_span_trans"] = str(w["span_master"]["trans"])
    cap = int(w["cap"])
    theme["vars"]["wave_cap"] = str(cap)
    theme["vars"]["wave_name_size"] = w["name_size"]
    theme["vars"]["wave_name_margin"] = w["name_margin"]
    theme["vars"]["wave_group_size"] = w["group_size"]
    theme["vars"]["wave_sep_color"] = w["sep_color"]
    theme["vars"]["wave_sep_pattern"] = str(w["sep_pattern"])
    theme["vars"]["wave_sep_weight"] = w["sep_weight"]
    # `Prop.Color` ("#rrggbb", empty = black) -> 0..255 channels; the lane / header keep them in User.CR / CG / CB
    hexd = '"0123456789abcdef"'
    for ch, i in (("r", 2), ("g", 4), ("b", 6)):
        hi = f'(IFERROR(FIND(MID(LOWER(Prop.Color),{i},1),{hexd}),1)-1)'
        lo = f'(IFERROR(FIND(MID(LOWER(Prop.Color),{i + 1},1),{hexd}),1)-1)'
        theme["vars"][f"wave_hex_{ch}"] = f"{hi}*16+{lo}"
    return theme


_JOIN = re.compile(r"\{join:([^|{}]*)\|((?:[^{}]|\{[^{}]*\})*?)\|(\d+)\.\.(\d+)\}")


def _expand_join(s: str) -> str:
    def rep(m):
        a, b = int(m.group(3)), int(m.group(4))
        return m.group(1).join(m.group(2).replace("$j", str(j)) for j in range(a, b + 1))
    return _JOIN.sub(rep, s)


def _subst(s: str, ctx: dict, where: str) -> str:
    for _ in range(8):
        s = _expand_join(_TOKEN_I.sub(lambda m: str(ctx[m.group(1)]) if m.group(1) in ("i", "v") and m.group(1) in ctx else m.group(0), s)) if "{join:" in s else s
        def rep(m):
            k = m.group(1)
            if k in ("P", "LQ", "REFS", "S"):
                return m.group(0)
            if k.startswith("T."):
                if k[2:] not in ctx["T"]:
                    raise StencilSrcError(f"{where}: unknown theme var {k}")
                return str(ctx["T"][k[2:]])
            if k in ctx:
                return str(ctx[k])
            raise StencilSrcError(f"{where}: unknown template token {{{k}}}")
        n = _TOKEN.sub(rep, s)
        if n == s:
            return n
        s = n
    raise StencilSrcError(f"{where}: template expansion does not terminate: {s[:80]}")


def _walk(o, ctx, where):
    if isinstance(o, str):
        return _subst(o, ctx, where)
    if isinstance(o, dict):
        return {k: _walk(v, ctx, where) for k, v in o.items()}
    if isinstance(o, list):
        out = []
        for item in o:
            if isinstance(item, dict) and "each" in item:
                for i, v in _each_values(_subst(item["each"], ctx, where) if isinstance(item["each"], str) else item["each"], where):
                    body = {k: x for k, x in item.items() if k != "each"}
                    out.append(_walk(body, {**ctx, "i": i, "v": v}, where))
            else:
                out.append(_walk(item, ctx, where))
        return out
    return o


def _each_values(spec, where):
    if isinstance(spec, str) and re.fullmatch(r"\d+\.\.\d+", spec):
        a, b = (int(x) for x in spec.split(".."))
        return [(i, i) for i in range(a, b + 1)]
    if isinstance(spec, list):
        return [(i + 1, v) for i, v in enumerate(spec)]
    raise StencilSrcError(f"{where}: bad each: {spec!r}")


def _expand_raw(raw: dict, theme: dict, where: str) -> dict:
    raw = copy.deepcopy(raw)
    for inc in raw.pop("include", None) or []:
        if inc not in (theme.get("includes") or {}):
            raise StencilSrcError(f"{where}: unknown include {inc!r}")
        part = copy.deepcopy(theme["includes"][inc])
        for sec in ("user", "cells"):
            merged = dict(part.get(sec) or {})
            merged.update(raw.get(sec) or {})
            if merged:
                raw[sec] = merged
    common = copy.deepcopy(theme.get("common") or {}) if raw.get("common", True) else {}
    raw.pop("common", None)
    props = dict(raw.get("props") or {})
    for k, v in (common.get("props") or {}).items():
        props.setdefault(k, v)
    raw["props"] = props
    cells = dict(common.get("cells") or {})
    cells.update(raw.get("cells") or {})
    raw["cells"] = cells
    defs = raw.pop("defs", {}) or {}
    ctx = {"T": theme["vars"], **{k: f"({v})" for k, v in defs.items()}}
    out = _walk(raw, ctx, where)
    # `user_each`: a list of {each: "1..N", name: "Sl{i}", formula: ...} items that become User rows (a dict cannot carry `each`)
    ue = out.pop("user_each", None) or []
    if ue:
        out["user"] = {**(out.get("user") or {}), **{str(i["name"]): i["formula"] for i in ue}}
    # `user_join`: {name: Join, slot: Sl, count: N, chunk: K} -> rows <name>1..<name>ceil(N/K) (each joins K slots with "~") and <name> =
    # <name>1~<name>2~...: one formula holding all N slots would be ~5 KB and a stencil with it fails to save (Visio RPC error)
    uj = out.pop("user_join", None)
    if uj:
        n, k, nm, sl = int(uj["count"]), int(uj.get("chunk", 50)), str(uj["name"]), str(uj["slot"])
        rows = {}
        parts = []
        for c in range(0, n, k):
            rows[f"{nm}{c // k + 1}"] = '&"~"&'.join(f"User.{sl}{i}" for i in range(c + 1, min(c + k, n) + 1))
            parts.append(f"User.{nm}{c // k + 1}")
        rows[nm] = '&"~"&'.join(parts)
        out["user"] = {**(out.get("user") or {}), **rows}
    return out


# ---------------- loading ----------------
def load_sources(src_dir=SRC_DIR) -> list:
    """Every master family (one YAML each, `_*.yaml` excluded), expanded and validated."""
    src_dir = pathlib.Path(src_dir)
    theme = load_theme(src_dir)
    out = []
    for path in sorted(src_dir.glob("*.yaml")):
        if path.name.startswith("_"):
            continue
        with open(path, encoding="utf-8") as f:
            raw = yaml.safe_load(f)
        if not isinstance(raw, dict):
            raise StencilSrcError(f"{path.name}: not a mapping")
        m = parse_master(_expand_raw(raw, theme, path.name), path.name)
        m.family = m.name
        out.append(m)
    names = [m.name for m in out]
    if len(names) != len(set(names)):
        raise StencilSrcError(f"duplicate master names: {names}")
    return out


def expand(srcs: list) -> list:
    """Base masters plus one master per preset (preset = base with other prop defaults)."""
    out = []
    for m in srcs:
        out.append(m)
        for p in m.presets:
            props = dict(m.props)
            for k, v in p.props.items():
                props[k] = replace(props[k], default=v)
            out.append(MasterSrc(p.name, p.label or p.name, p.prompt or m.prompt, False, m.size, props, m.user,
                                 m.cells, m.geometry, m.cps, m.actions, m.text, m.labels, [], m.family, m.icon_w,
                                 m.base, m.kind, m.icon_cells, m.line, m.icon_draw, m.after, m.composite))
    names = [m.name for m in out]
    if len(names) != len(set(names)):
        raise StencilSrcError(f"duplicate master names after presets: {names}")
    return out


# ---------------- spec for the COM builder ----------------
def q(s: str) -> str:
    return '"' + str(s).replace('"', '""') + '"'


def _prop_value(p) -> str:
    if p.type in ("string", "list"):
        return q(p.default)
    if p.type == "bool":
        return "TRUE" if p.default.upper() in ("1", "TRUE") else "FALSE"
    return p.default or "0"


def build_spec(masters: list, src_dir=SRC_DIR) -> dict:
    out = []
    for m in masters:
        user = [{"name": "One", "formula": "1"}] if "One" not in m.user else []
        user += [{"name": k, "formula": v} for k, v in m.user.items()]
        cps = []
        for c in m.cps:
            x, y = c.x, c.y
            if c.noshow:
                user.append({"name": f"ns_{c.name}", "formula": c.noshow})
                # unused points are parked on the body centre (never deleted, so existing glue stays readable)
                x, y = f"IF(User.ns_{c.name},Width*0.5,{x})", f"IF(User.ns_{c.name},Height*0.5,{y})"
            cps.append({"name": c.name, "x": x, "y": y, "dx": c.dx, "dy": c.dy})
        props = [{"name": p.name, "label": p.label, "type": PROP_TYPES[p.type], "format": p.format,
                  "value": _prop_value(p), "prompt": p.prompt, "sort": f"{i:02d}"}
                 for i, p in enumerate(m.props.values())]
        cells = [] if (m.kind == "1d" or m.base) else [{"cell": "Width", "formula": m.size["w"]},
                                                       {"cell": "Height", "formula": m.size["h"]}]
        cells += [{"cell": k, "formula": v} for k, v in m.cells.items()]
        geo = [{"role": g.role, "noshow": g.noshow, "nofill": g.nofill, "noline": g.noline,
                "rows": [{"tag": ROW_TAGS[r.t], **{k: getattr(r, k) for k in "xyabcd" if getattr(r, k) is not None}}
                         for r in g.rows]} for g in m.geometry]
        acts = [{"name": a.name, "menu": q(a.menu), "action": a.action, "checked": a.checked,
                 "invisible": a.invisible, "flyout": a.flyout, "begin_group": a.begin_group, "sort": a.sort} for a in m.actions]
        labels = [{"name": l.name, "x": l.x, "y": l.y, "text": l.text, "field": l.field, "show": l.show,
                   "align": l.align, "w": l.w, "h": l.h} for l in m.labels]
        out.append({"name": m.name, "label": m.label, "prompt": m.prompt, "hidden": m.hidden, "family": m.family, "icon_w": m.icon_w,
                    "kind": m.kind, "line": list(m.line), "icon_cells": m.icon_cells, "base": m.base, "icon_draw": m.icon_draw,
                    "user": user, "props": props, "cells": cells, "geometry": geo, "cps": cps, "actions": acts,
                    "after": m.after, "composite": m.composite,
                    "text": {"field": m.text.get("field"), "static": m.text.get("static"), "clear": m.text.get("clear", False),
                             "cells": [{"cell": k, "formula": v} for k, v in (m.text.get("cells") or {}).items()]},
                    "labels": labels})
    by = {x["name"]: x for x in out}

    def depth(x, seen=()):   # length of the `after` chain (a master built after another one is built later)
        if not x["after"]:
            return 0
        if x["after"] not in by or x["name"] in seen:
            raise StencilSrcError(f"{x['name']}: bad `after: {x['after']}` (unknown master or a cycle)")
        return 1 + depth(by[x["after"]], seen + (x["name"],))
    out.sort(key=lambda x: (x["composite"] is not None, x["base"] is not None, depth(x)))   # base masters last (their item masters (USE) must already exist); then by `after` depth
    th = load_theme(src_dir)
    theme = th["vars"]
    return {"theme": {"label_size": theme["label_size"], "font": theme["font"]}, "wave_dref": th.get("wave_dref", []), "masters": out}


# ---------------- staleness guard ----------------
def spec_hash(src_dir=SRC_DIR) -> str:
    """sha256 of the normalized build spec plus the COM builder script: changes iff the built .vssx would."""
    spec = build_spec(expand(load_sources(src_dir)), src_dir)
    h = hashlib.sha256(json.dumps(spec, sort_keys=True, ensure_ascii=False).encode("utf-8"))
    h.update(BUILDER_PS1.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()


def hash_path(out_vssx) -> pathlib.Path:
    p = pathlib.Path(out_vssx)
    return p.with_name(p.name + ".spec.sha256")


# ---------------- build ----------------
def scrub_author(vssx: str, name: str = "visiowork") -> None:
    """Visio stamps the Office user name into docProps/core.xml (creator / lastModifiedBy): replace it so the committed .vssx carries no personal name."""
    import re
    import zipfile
    tmp = vssx + ".scrub"
    with zipfile.ZipFile(vssx) as zin, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "docProps/core.xml":
                t = data.decode("utf-8")
                t = re.sub(r"(<dc:creator>)[^<]*(</dc:creator>)", rf"\g<1>{name}\g<2>", t)
                t = re.sub(r"(<cp:lastModifiedBy>)[^<]*(</cp:lastModifiedBy>)", rf"\g<1>{name}\g<2>", t)
                data = t.encode("utf-8")
            zout.writestr(item, data)
    os.replace(tmp, vssx)


def build(out_vssx: str = str(OUT_VSSX), png: str | None = None, src_dir=SRC_DIR) -> dict:
    """Create every master in a Visio instance of our own, save the .vssx, return the manifest read back from it."""
    from visiowork import com

    spec = build_spec(expand(load_sources(src_dir)), src_dir)
    d = com._tmpdir()
    tag = uuid.uuid4().hex[:8]
    f_src = os.path.join(d, f"stencil-src-{tag}.json")
    f_out = os.path.join(d, f"stencil-manifest-{tag}.json")
    tmp_vssx = os.path.join(d, f"visiowork-{tag}.vssx")
    tmp_png = os.path.join(d, f"preview-{tag}.png") if png else None
    with open(f_src, "w", encoding="utf-8") as f:
        json.dump(spec, f, ensure_ascii=False)
    try:
        extra = ["-Src", com.to_win(f_src), "-Out", com.to_win(f_out)]
        if tmp_png:
            extra += ["-Png", com.to_win(tmp_png)]
        com._run("build-stencil", tmp_vssx, *extra)
        with open(f_out, encoding="utf-8-sig") as f:
            manifest = json.load(f)
        os.makedirs(os.path.dirname(os.path.abspath(out_vssx)), exist_ok=True)
        shutil.copyfile(tmp_vssx, out_vssx)
        scrub_author(out_vssx)
        hash_path(out_vssx).write_text(f"{spec_hash(src_dir)}  {pathlib.Path(out_vssx).name}\n", encoding="utf-8")
        if png:
            os.makedirs(os.path.dirname(os.path.abspath(png)), exist_ok=True)
            shutil.copyfile(tmp_png, png)
        return manifest
    finally:
        for x in (f_src, f_out, tmp_vssx, tmp_png):
            if x and os.path.exists(x):
                os.remove(x)


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="python -m visiowork.stencil.build")
    ap.add_argument("--out", default=str(OUT_VSSX))
    ap.add_argument("--png", default=str(OUT_PNG))
    a = ap.parse_args(argv)
    man = build(a.out, a.png)
    vis = [m["name"] for m in man["masters"] if not m["hidden"]]
    print(f"built {a.out}: {len(man['masters'])} masters ({len(vis)} visible: {', '.join(vis)})")


if __name__ == "__main__":
    main()
