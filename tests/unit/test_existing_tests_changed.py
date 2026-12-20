"""scripts/existing_tests_changed.py: which existing test files a branch changed, and what it took out of them.

Each case builds a small git repository of its own (made-up files) with a `main` and a work branch.
"""
import importlib.util
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "existing_tests_changed.py"

spec = importlib.util.spec_from_file_location("existing_tests_changed", SCRIPT)
etc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(etc)

OLD = '''import pytest


def test_sum():
    assert 1 + 2 == 3


def test_bad_input():
    with pytest.raises(ValueError):
        int("s0")


def test_kept():
    assert "clk".upper() == "CLK"
'''


def git(repo, *args):
    subprocess.run(["git", "-c", "user.name=tester", "-c", "user.email=tester@example.com", "-c", "commit.gpgsign=false", *args],
                   cwd=repo, check=True, capture_output=True)


def write(repo, name, text):
    p = repo / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def commit(repo, msg):
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", msg)


def make_repo(tmp_path):
    """main: two test files, a fixture, a product file; then the work branch `topic` is checked out."""
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    write(repo, "tests/unit/test_pulse_a.py", OLD)
    write(repo, "tests/unit/test_pulse_b.py", "def test_b():\n    assert 2 == 2\n")
    write(repo, "tests/fixtures/xfer_a.json", '{"data": 1}\n')
    write(repo, "pipe_core.py", "def run():\n    return 1 == 1\n")
    commit(repo, "base")
    git(repo, "checkout", "-q", "-b", "topic")
    return repo


def rows(repo):
    return {r["old"]: r for r in etc.changed(repo, "main")[1]}


def test_nothing_changed_reads_none(tmp_path):
    repo = make_repo(tmp_path)
    mb, found = etc.changed(repo, "main")
    assert found == []
    assert etc.report("main", mb, found).endswith(": none")


def test_new_test_file_and_product_change_are_not_listed(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "tests/unit/test_check_unit.py", "def test_new():\n    assert 3 == 3\n")
    write(repo, "pipe_core.py", "def run():\n    return 2\n")
    commit(repo, "new test, product change")
    assert rows(repo) == {}


def test_modified_file_counts_what_was_removed_and_added(tmp_path):
    repo = make_repo(tmp_path)
    new = OLD.replace("assert 1 + 2 == 3", "assert 1 + 2 == 4")
    new = new.replace('    with pytest.raises(ValueError):\n        int("s0")', "    pass")
    new = new.replace("def test_kept():", '@pytest.mark.skip(reason="later")\ndef test_kept():')
    write(repo, "tests/unit/test_pulse_a.py", new)
    commit(repo, "bend the test")
    r = rows(repo)
    assert list(r) == ["tests/unit/test_pulse_a.py"]
    row = r["tests/unit/test_pulse_a.py"]
    assert row["status"] == "M"
    assert row["removed"] == {"assert": 1, "==": 1, "pytest.raises": 1, "skip": 0, "xfail": 0, "def test_": 0}
    assert row["added"] == {"skip": 1, "xfail": 0}


def test_removed_test_function_and_added_xfail(tmp_path):
    repo = make_repo(tmp_path)
    new = OLD.replace("\n\ndef test_sum():\n    assert 1 + 2 == 3\n", "")
    new = new.replace("def test_kept():", "@pytest.mark.xfail\ndef test_kept():")
    write(repo, "tests/unit/test_pulse_a.py", new)
    commit(repo, "drop a test")
    row = rows(repo)["tests/unit/test_pulse_a.py"]
    assert row["removed"]["def test_"] == 1
    assert row["removed"]["assert"] == 1
    assert row["added"] == {"skip": 0, "xfail": 1}


def test_deleted_file_counts_every_line(tmp_path):
    repo = make_repo(tmp_path)
    git(repo, "rm", "-q", "tests/unit/test_pulse_a.py")
    commit(repo, "delete")
    row = rows(repo)["tests/unit/test_pulse_a.py"]
    assert row["status"] == "D"
    assert row["removed"] == {"assert": 2, "==": 2, "pytest.raises": 1, "skip": 0, "xfail": 0, "def test_": 3}


def test_renamed_file_is_listed_under_both_names(tmp_path):
    repo = make_repo(tmp_path)
    git(repo, "mv", "tests/unit/test_pulse_a.py", "tests/unit/test_alarm_hub.py")
    commit(repo, "rename")
    mb, found = etc.changed(repo, "main")
    assert [(r["status"], r["old"], r["path"]) for r in found] == [("R", "tests/unit/test_pulse_a.py", "tests/unit/test_alarm_hub.py")]
    assert sum(found[0]["removed"].values()) == 0
    assert "tests/unit/test_pulse_a.py -> tests/unit/test_alarm_hub.py" in etc.report("main", mb, found)


def test_fixture_under_tests_counts_as_a_test_file(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "tests/fixtures/xfer_a.json", '{"data": 2}\n')
    commit(repo, "regenerate")
    assert list(rows(repo)) == ["tests/fixtures/xfer_a.json"]


def test_only_the_branch_is_judged_not_what_main_did_since(tmp_path):
    """A change main made after the branch point is not the branch's change (the merge base is the reference)."""
    repo = make_repo(tmp_path)
    git(repo, "checkout", "-q", "main")
    write(repo, "tests/unit/test_pulse_b.py", "def test_b():\n    assert 2 == 3\n")
    commit(repo, "main moves")
    git(repo, "checkout", "-q", "topic")
    write(repo, "pipe_core.py", "def run():\n    return 2\n")
    commit(repo, "product only")
    assert rows(repo) == {}


def test_uncommitted_edit_is_not_listed(tmp_path):
    repo = make_repo(tmp_path)
    write(repo, "tests/unit/test_pulse_b.py", "def test_b():\n    pass\n")
    assert rows(repo) == {}


def test_is_test_file():
    assert etc.is_test_file("tests/fixtures/vcd/example.vcd")
    assert etc.is_test_file("conftest.py")
    assert etc.is_test_file("pytest.ini")
    assert etc.is_test_file("pkg/test_part_a.py")
    assert not etc.is_test_file("visiowork/check.py")
    assert not etc.is_test_file("scripts/existing_tests_changed.py")


def test_cli_prints_the_report_and_exits_0(tmp_path):
    repo = make_repo(tmp_path)
    git(repo, "rm", "-q", "tests/unit/test_pulse_b.py")
    commit(repo, "delete")
    p = subprocess.run([sys.executable, str(SCRIPT), "--repo", str(repo), "--base", "main"], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    lines = p.stdout.splitlines()
    assert lines[0].startswith("existing test files changed against main (merge base ") and lines[0].endswith("): 1")
    assert lines[1] == "D tests/unit/test_pulse_b.py  removed: assert:1 ==:1 pytest.raises:0 skip:0 xfail:0 def test_:1 | added: skip:0 xfail:0"


def test_cli_unknown_base_exits_2(tmp_path):
    repo = make_repo(tmp_path)
    p = subprocess.run([sys.executable, str(SCRIPT), "--repo", str(repo), "--base", "no_such_ref"], capture_output=True, text=True)
    assert p.returncode == 2
    assert "cannot compare with no_such_ref" in p.stderr


def test_cli_without_repo_judges_the_worktree_it_is_run_in(tmp_path):
    """Run from inside a `git worktree` (its .git is a file), with the script living somewhere else and no --repo:
    the checkout that is judged is the one the command is run in, found by git itself."""
    repo = make_repo(tmp_path)
    git(repo, "checkout", "-q", "main")
    wt = tmp_path / "wt"
    git(repo, "worktree", "add", "-q", str(wt), "topic")
    assert (wt / ".git").is_file()
    git(wt, "rm", "-q", "tests/unit/test_pulse_b.py")
    commit(wt, "delete in the worktree")
    elsewhere = tmp_path / "elsewhere" / "scripts"
    elsewhere.mkdir(parents=True)
    copy = elsewhere / SCRIPT.name
    copy.write_bytes(SCRIPT.read_bytes())
    for cwd in (wt, wt / "tests" / "unit"):
        p = subprocess.run([sys.executable, str(copy), "--base", "main"], cwd=cwd, capture_output=True, text=True)
        assert p.returncode == 0, p.stderr
        assert p.stdout.splitlines()[1].startswith("D tests/unit/test_pulse_b.py  removed: assert:1 ")


def test_cli_outside_any_repository_falls_back_to_the_scripts_own_checkout(tmp_path):
    p = subprocess.run([sys.executable, str(SCRIPT), "--base", "HEAD"], cwd=tmp_path, capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    assert p.stdout.startswith("existing test files changed against HEAD (merge base ") and p.stdout.rstrip().endswith(": none")
