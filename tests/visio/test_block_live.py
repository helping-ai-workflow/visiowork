"""Live-Visio smoke: `block build` of both generic examples (own InvisibleApp via the vdoc fixture), PNG per page."""
import os
import pathlib

import pytest

from tests.visio.test_stencil import vdoc  # noqa: F401  (fixture)
from visiowork import __main__ as cli
from visiowork import audit as audit_mod
from visiowork import com
from visiowork.lint import runner
from visiowork.ops import Ops

pytestmark = pytest.mark.visio
EX = pathlib.Path(__file__).resolve().parents[2] / "skills" / "drawing-block-diagram"


def test_block_build_examples_live(vdoc, capsys):  # noqa: F811
    out = com._tmpdir()
    cli.OUT_DIR = out
    try:
        seed = Ops()                 # the fixture document starts with a plain seed shape "A" on page 1: a user shape inside the figure would be B001
        seed.add("delete", shape=1)
        com.apply(vdoc, seed, 1)
        assert cli.main(["page", "add", "--via", "com", "--doc", vdoc, "--name", "alarm_hub"]) == 0
        assert cli.main(["page", "add", "--via", "com", "--doc", vdoc, "--name", "large"]) == 0
        assert cli.main(["block", "build", "--via", "com", "--doc", vdoc, "--spec", str(EX / "example-small.yaml"), "--page", "1"]) in (0, 1)
        assert cli.main(["block", "build", "--via", "com", "--doc", vdoc, "--spec", str(EX / "example-large.yaml"), "--page", "3"]) in (0, 1)
        assert cli.main(["block", "build", "--via", "com", "--doc", vdoc, "--spec", str(EX / "example-small.yaml"), "--page", "1"]) == 2
    finally:
        cli.OUT_DIR = None
    doc = com.read(vdoc)
    small, link, large = doc.pages
    assert small.layers["control"]["visible"] and not small.layers["review"]["visible"]
    assert large.layers["data"]["visible"] and not large.layers["control"]["visible"]
    assert [s.link for s in large.shapes.values() if s.link] == ["alarm_hub"]
    assert len([s for s in small.shapes.values() if s.one_d]) == 9 and len([s for s in large.shapes.values() if s.one_d]) == 4
    routed = [s for pg in (small, large) for s in pg.shapes.values() if s.one_d]
    assert routed and all(s.verts and len(s.verts) >= 2 for s in routed)         # real routed connectors, so B004 / B005 really ran
    rep = runner.run(doc, audit_mod.default_rules("block"), runner.LintCtx(kind="block"))
    msgs = [(v.rule, v.page, v.message) for v in rep.violations if v.rule.startswith("B") and v.severity in ("error", "warn")]
    print("B-FINDINGS", msgs)
    assert not msgs
    assert "B014" not in {v.rule for v in rep.violations}
    names = com.page_names(vdoc)                      # names-only read: no shapes
    assert names == [p.name for p in doc.pages] and "alarm_hub" in names
    one = com.read(vdoc, 3)                           # the post-audit shape: one page + the names
    assert len(one.pages) == 1
    ok = runner.run(one, audit_mod.default_rules("block"), runner.LintCtx(kind="block", page_names=set(names))).violations
    assert not [v for v in ok if v.rule == "B010"]
    gone = runner.run(one, audit_mod.default_rules("block"), runner.LintCtx(kind="block", page_names=set(names) - {"alarm_hub"})).violations
    assert [v.severity for v in gone if v.rule == "B010"] == ["warn"]
    title = next(s for s in small.shapes.values() if s.data.get("BkId") == "title")      # text-only look reads back as patterns 0 / 0
    assert (title.style.get("FillPattern"), title.style.get("LinePattern")) == ("0", "0")
    blk = next(s for s in small.shapes.values() if s.data.get("BkKind") == "block")
    assert blk.style.get("FillPattern") == "1" and blk.style.get("LinePattern") != "0"
    print("PNGS", [f for f in os.listdir(out) if f.startswith("visiowork-block")])
    print(capsys.readouterr().out)
