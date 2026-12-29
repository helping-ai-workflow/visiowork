"""Audit: `python -m visiowork audit ...` (same as `python -m visiowork.audit ...`).

--doc <path> [--rules <yaml>...] [--kind schematic|waveform|block] [--rtl-files ... --top ... --param k=v]
[--define K[=V]] [--scope NAME] [--fix] [--via auto|xml|com] --report out.yaml. A closed local .vsdx is read from its XML (auto). Without --rules: the common rules plus the rules of --kind (every kind if unset).
--fix applies the fix ops in the live document via com.apply and never saves.
"""
from __future__ import annotations

import argparse
import pathlib
import sys

from visiowork import com
from visiowork.lint import runner

SKILLS = pathlib.Path(__file__).resolve().parents[1] / "skills"
RULES = {
    "common": SKILLS / "auditing-visio-figure" / "rules.common.yaml",
    "hand_drawn": SKILLS / "auditing-visio-figure" / "rules.hand.yaml",
    "file": SKILLS / "auditing-visio-figure" / "rules.file.yaml",
    "schematic": SKILLS / "drawing-logic-schematic" / "rules.yaml",
    "waveform": SKILLS / "drawing-timing-waveform" / "rules.yaml",
    "block": SKILLS / "drawing-block-diagram" / "rules.yaml",
}


def default_rules(kind=None) -> list:
    kinds = [kind] if kind else ["schematic", "waveform", "block"]
    return [str(RULES["common"]), str(RULES["hand_drawn"]), str(RULES["file"])] + [str(RULES[k]) for k in kinds]


def add_rtl_args(ap: argparse.ArgumentParser) -> None:
    ap.add_argument("--rtl-files", nargs="*", default=[])
    ap.add_argument("--top")
    ap.add_argument("--param", action="append", default=[], metavar="K=V",
                    help="integer RTL parameter (yosys cannot chparam a string: use --define, e.g. SIM_MODEL)")
    ap.add_argument("--define", action="append", default=[], metavar="K[=V]", help="preprocessor define for the elaboration")


def rtl_from_args(ap: argparse.ArgumentParser, a):
    if not a.rtl_files:
        return None
    if not a.top:
        ap.error("--rtl-files needs --top")
    from visiowork.rtl.yosys import elaborate
    params = {}
    for kv in a.param:
        k, _, v = kv.partition("=")
        params[k] = int(v) if v.lstrip("-").isdigit() else v
    defines = {}
    for kv in getattr(a, "define", None) or []:
        k, eq, v = kv.partition("=")
        defines[k] = v if eq else None
    return elaborate(a.rtl_files, a.top, params, defines=defines or None)


def add_args(ap: argparse.ArgumentParser) -> None:
    ap.add_argument("--doc", required=True)
    ap.add_argument("--rules", nargs="+")
    add_rtl_args(ap)
    ap.add_argument("--kind", choices=["schematic", "waveform", "block"])
    ap.add_argument("--scope", default="", help="schematic rules look only at shapes with Shape Data Scope=NAME (default: every scope, each linted on its own)")
    ap.add_argument("--fix", action="store_true")
    ap.add_argument("--report", required=True)
    ap.add_argument("--via", choices=["auto", "xml", "com"], default="auto",
                    help="auto (default): read a closed local .vsdx from its XML (milliseconds), anything else through Visio; "
                         "--fix always goes through Visio")


def _xml_readable(a) -> bool:
    via = getattr(a, "via", "auto")
    if via == "com" or a.fix:
        return False
    import os
    from visiowork.vsdx import deliver
    local = a.doc.lower().endswith(".vsdx") and os.path.isfile(a.doc)
    if via == "xml":
        if not local:
            raise FileNotFoundError(f"--via xml needs a local .vsdx file: {a.doc}")
        return True
    # an open document may hold unsaved edits: only Visio sees those
    return local and not deliver.lock_file(a.doc).exists()


def run_args(ap: argparse.ArgumentParser, a) -> int:
    rtl = rtl_from_args(ap, a)
    if _xml_readable(a):
        from visiowork.vsdx import read as vread
        doc = vread.read(a.doc)
    else:
        doc = com.read(a.doc)
    rep = runner.run(doc, a.rules or default_rules(a.kind), runner.LintCtx(rtl=rtl, kind=a.kind, scope=a.scope or None), fix=a.fix)
    with open(a.report, "w", encoding="utf-8") as f:
        f.write(rep.to_yaml())
    d = rep.to_dict()
    if rep.hand_drawn:
        print(rep.hand_drawn_line())
        if not _xml_readable(a):
            print("(read through Visio: the rules on their drawn geometry, C008 - C011 and C013, need the saved file: --via xml)")
    print(f"status: {d['status']}  errors: {d['errors']}  warnings: {d['warnings']}  infos: {d['infos']}  "
          f"fixes_applied: {d['fixes_applied']}")
    print(f"report: {a.report}")
    if a.fix and rep.fixed_pages:        # show what the fixes did (never saves)
        from visiowork import __main__ as cli
        import os
        for pg in rep.fixed_pages:
            print(f"png: {com.export_png(a.doc, pg, os.path.join(cli._outdir(), f'visiowork-audit-p{pg}-{cli._tag()}.png'))}")
        print("(not saved: review in Visio, save yourself)")
    return 0 if rep.status == "PASS" else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="visiowork.audit")
    add_args(ap)
    return run_args(ap, ap.parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
