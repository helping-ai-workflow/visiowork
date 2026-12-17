import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_versions_agree():
    from visiowork import __version__

    plugin = json.loads((ROOT / ".claude-plugin/plugin.json").read_text("utf-8"))
    market = json.loads((ROOT / ".claude-plugin/marketplace.json").read_text("utf-8"))
    pkg = json.loads((ROOT / "package.json").read_text("utf-8"))
    assert plugin["version"] == "0.6.11"
    assert market["plugins"][0]["version"] == "0.6.11"
    assert pkg["version"] == "0.6.11"
    assert __version__ == "0.6.11"
