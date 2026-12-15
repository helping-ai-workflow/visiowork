"""The auto-tag workflow tags releases on push to main (cloud sessions cannot push tags).

Plain-text checks so the test needs no YAML parser beyond the dev extras.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github/workflows/auto-tag.yml"


def test_auto_tag_workflow_exists():
    assert WORKFLOW.is_file()


def test_auto_tag_triggers_on_push_to_main():
    text = WORKFLOW.read_text("utf-8")
    assert re.search(r"^on:\s*\n\s+push:\s*\n\s+branches:\s*\[main\]\s*$", text, re.M)


def test_auto_tag_reads_version_from_plugin_json():
    text = WORKFLOW.read_text("utf-8")
    m = re.search(r"^\s+VERSION_CMD:\s*(.+)$", text, re.M)
    assert m, "VERSION_CMD not set"
    cmd = m.group(1)
    assert "python3" in cmd and "json" in cmd
    assert ".claude-plugin/plugin.json" in cmd
    assert '["version"]' in cmd
