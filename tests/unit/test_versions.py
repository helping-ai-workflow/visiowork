import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_versions_agree():
    from visiowork import __version__

    plugin = json.loads((ROOT / ".claude-plugin/plugin.json").read_text("utf-8"))
    market = json.loads((ROOT / ".claude-plugin/marketplace.json").read_text("utf-8"))
    pkg = json.loads((ROOT / "package.json").read_text("utf-8"))
    assert plugin["version"] == "0.11.1"
    assert market["plugins"][0]["version"] == "0.11.1"
    assert pkg["version"] == "0.11.1"
    assert __version__ == "0.11.1"


def test_pyproject_and_changelog_carry_the_release():
    """pyproject.toml said 0.6.12 through 0.11.0: nothing compared it."""
    import re

    from visiowork import __version__

    project = (ROOT / "pyproject.toml").read_text("utf-8").split("[project]", 1)[1].split("\n[", 1)[0]
    assert re.findall(r'^version\s*=\s*"([^"]+)"', project, re.M) == [__version__]
    assert re.search(r"^## \[([^\]]+)\]", (ROOT / "CHANGELOG.md").read_text("utf-8"), re.M).group(1) == __version__
