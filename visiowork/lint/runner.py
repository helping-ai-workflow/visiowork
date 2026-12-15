"""Lint framework: rule files (yaml) -> check functions -> Report; optional auto-fix through com.apply (never saves)."""
from __future__ import annotations

import importlib
from dataclasses import dataclass, field
from typing import Optional

import yaml

from visiowork.model import Document
from visiowork.ops import Ops

REQUIRED = ("id", "severity", "check", "applies", "auto_fixable", "message")


@dataclass
class Violation:
    rule: str
    severity: str                 # "error" | "warn" | "info" (info never affects status)
    shape_ids: list
    message: str
    fix: Optional[Ops] = None     # ops that repair it (integer shape ids of `page`)
    page: int = 1

    def to_dict(self) -> dict:
        d = {"rule": self.rule, "severity": self.severity, "page": self.page,
             "shape_ids": list(self.shape_ids), "message": self.message,
             "fixable": self.fix is not None}
        return d


@dataclass
class LintCtx:
    rtl: object = None            # RtlInfo | None
    rules_files: list = field(default_factory=list)
    kind: Optional[str] = None    # "schematic" | "waveform" | "block" | None (= run every rule)
    page_names: Optional[set] = None   # names of every page of the document when `doc` holds only some of them (B010 link targets)
    scope: Optional[str] = None   # schematic rules look only at shapes of this Scope (None = every scope, each on its own)


@dataclass
class Report:
    violations: list = field(default_factory=list)
    fixes_applied: int = 0        # number of fix ops sent to com.apply (the document is NOT saved)
    fixed_pages: list = field(default_factory=list)   # pages com.apply touched (not part of the yaml)

    @property
    def status(self) -> str:
        return "FAIL" if any(v.severity == "error" for v in self.violations) else "PASS"

    def to_dict(self) -> dict:
        return {"status": self.status,
                "errors": sum(v.severity == "error" for v in self.violations),
                "warnings": sum(v.severity == "warn" for v in self.violations),
                "infos": sum(v.severity == "info" for v in self.violations),
                "fixes_applied": self.fixes_applied,
                "violations": [v.to_dict() for v in self.violations]}

    def to_yaml(self) -> str:
        return yaml.safe_dump(self.to_dict(), allow_unicode=True, sort_keys=False)


def resolve(check: str):
    mod, _, fn = check.partition(":")
    if not mod or not fn:
        raise ValueError(f"check must be 'module:function', got {check!r}")
    return getattr(importlib.import_module(mod), fn)


def load_rules(files: list) -> list:
    rules: list = []
    for f in files:
        with open(f, encoding="utf-8") as fh:
            data = yaml.safe_load(fh) or []
        for r in data:
            miss = [k for k in REQUIRED if k not in r]
            if miss:
                raise ValueError(f"{f}: rule {r.get('id')!r} missing {miss}")
            if r["severity"] not in ("error", "warn", "info"):
                raise ValueError(f"{f}: rule {r['id']}: bad severity {r['severity']!r}")
            if r["applies"] not in ("schematic", "waveform", "block", "any"):
                raise ValueError(f"{f}: rule {r['id']}: bad applies {r['applies']!r}")
            rules.append(r)
    return rules


def _merge(fixes: list) -> Ops:
    """One Ops out of several; refs are renumbered so they stay unique and resolvable."""
    out = Ops()
    for ops in fixes:
        remap: dict = {}
        for op in ops.ops:
            kw = {k: v for k, v in op.items() if k not in ("kind", "ref")}
            for k, v in list(kw.items()):
                if isinstance(v, str) and v in remap and k in ("shape", "connector", "list", "container",
                                                               "from_shape", "to_shape"):
                    kw[k] = remap[v]
            remap[op["ref"]] = out.add(op["kind"], **kw)
    return out


# A page without any visiowork-mastered shape (state diagram / table drawn with plain shapes, spec 5.6) is kind "free":
# only connector glue and the off-page / overlap rules apply to it, not membership (C003) or any schematic / waveform rule.
FREE_RULES = {"C001", "C004", "C005"}


def is_free(page) -> bool:
    # plain connectors carry a master of their own; a wave diagram's shapes are ungrouped instances without one: D (User.IsWD) marks it
    return not any(s.master or "IsWD" in s.user for s in page.shapes.values() if not s.one_d)


def run(doc: Document, rules_files: list, ctx: Optional[LintCtx] = None, fix: bool = False) -> Report:
    from visiowork import com
    ctx = ctx or LintCtx()
    ctx.rules_files = list(rules_files)
    rep = Report()
    for r in load_rules(rules_files):
        if ctx.kind is not None and r["applies"] not in ("any", ctx.kind):
            continue
        target = doc
        # block pages are NOT "free": their shapes are Text-master instances, so every rule that is not block-only (the S-rules,
        # the common rules) runs on them; block rules see every page and self-select on Bk* data. Only master-less (free) pages are
        # left out of the non-block rules except FREE_RULES.
        if r["applies"] != "block" and r["id"] not in FREE_RULES and any(is_free(pg) for pg in doc.pages):
            target = Document(doc.path, [pg for pg in doc.pages if not is_free(pg)])
        for v in resolve(r["check"])(target, ctx):
            v.rule, v.severity = r["id"], r["severity"]      # the rule file is authoritative
            if v.fix is not None and not r["auto_fixable"]:
                v.fix = None
            rep.violations.append(v)
    if fix:
        by_page: dict = {}
        for v in rep.violations:
            if v.fix is not None:
                by_page.setdefault(v.page, []).append(v.fix)
        for pg, fixes in sorted(by_page.items()):
            merged = _merge(fixes)
            com.apply(doc.path, merged, pg)                 # applies in the live document; never saves
            rep.fixes_applied += len(merged.ops)
            rep.fixed_pages.append(pg)
    return rep
