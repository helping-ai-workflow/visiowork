import pathlib
import re

import pytest

SKILLS = pathlib.Path(__file__).parents[2] / "skills"
NAMES = ["using-visiowork", "drawing-logic-schematic", "drawing-timing-waveform", "auditing-visio-figure"]


def front(name):
    t = (SKILLS / name / "SKILL.md").read_text(encoding="utf-8")
    m = re.match(r"---\n(.*?)\n---\n", t, re.S)
    assert m, name
    import yaml
    return yaml.safe_load(m.group(1)), t


@pytest.mark.parametrize("name", NAMES)
def test_skill_frontmatter(name):
    fm, _ = front(name)
    assert fm["name"] == name
    assert fm["description"].startswith("Use when")
    assert len(fm["description"]) < 500


def test_skill_docs_mention_golden_rules():
    _, t = front("using-visiowork")
    assert "不自動存檔" in t and "只有一份 golden" in t
    assert "VISIOWORK_SHOW" in t and "set-period" in t


def test_skills_do_not_restate_rule_ids():
    for n in ("drawing-logic-schematic", "drawing-timing-waveform"):
        _, t = front(n)
        assert not re.search(r"\b[SW]00\d\b", t), n


def test_schematic_skill_asks_for_the_hierarchy_first():
    """Issue #14: the drawn hierarchy is the user's decision; the skill prints the RTL instance tree and asks before writing a spec."""
    _, t = front("drawing-logic-schematic")
    assert "schem tree" in t and "submodules:" in t and "example-blackbox.yaml" in t
    assert re.search(r"[Aa]sk the user", t) and "black box" in t


def test_schematic_skill_mentions_qualified_crossings():
    _, t = front("drawing-logic-schematic")
    cdc = t.split("## Clock domains / CDC", 1)[1].split("\n## ", 1)[0]
    assert "qualified: true" in cdc


def test_using_skill_looks_before_drawing_many_pages():
    """Issue #26 items 6-7: preview every generated page (no Visio), and with the style left open show one sample page and ask before
    drawing the rest."""
    _, t = front("using-visiowork")
    assert "visiowork preview" in t or "`preview" in t
    sec = t.split("## Looking at what you drew", 1)[1].split("\n## ", 1)[0]
    assert "approximation" in sec and "sample page" in sec and re.search(r"[Aa]sk the user", sec)
