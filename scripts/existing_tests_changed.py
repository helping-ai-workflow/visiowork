#!/usr/bin/env python3
"""List every EXISTING test file the current branch changed, with what it took out (CLAUDE.md, "Existing tests").

    python3 scripts/existing_tests_changed.py [--base origin/main] [--repo DIR]

The checkout that is judged is the one the command is run in (a `git worktree` too), wherever this script lies; --repo names
another one.

A test file is "existing" when it is on the merge base of HEAD and the base ref. For each one the branch (the commits of
HEAD, not the working tree) modified, deleted or renamed, one line: the status, the path, and how many of the REMOVED lines
contain `assert`, `==`, `pytest.raises`, `skip`, `xfail` or `def test_`, and how many ADDED lines contain `skip` / `xfail`
(a test switched off is an added line). A deleted file counts all its lines as removed. New test files are not listed: they
are free.

A test file: any path under tests/ (fixtures are expectations too), and test_*.py / *_test.py / conftest.py / pytest.ini
anywhere. It reports and always exits 0 when it could read the repository: the numbers say where to look, a person judges
each change against the PR's `## Existing tests changed` section. Exit 2: the base ref (or git) cannot be read."""
from __future__ import annotations

import argparse
import fnmatch
import pathlib
import subprocess
import sys

REMOVED = ("assert", "==", "pytest.raises", "skip", "xfail", "def test_")
ADDED = ("skip", "xfail")
NAMES = ("test_*.py", "*_test.py", "conftest.py", "pytest.ini")


def git(repo, *args):
    return subprocess.run(["git", "-c", "core.quotepath=off", *args], cwd=repo, capture_output=True, check=True).stdout.decode("utf-8", "replace")


def is_test_file(path):
    base = path.rsplit("/", 1)[-1]
    return path.startswith("tests/") or any(fnmatch.fnmatch(base, n) for n in NAMES)


def count(lines, words):
    return {w: sum(w in ln for ln in lines) for w in words}


def changed(repo, base="origin/main"):
    """(merge base, [{status, path, old, binary, removed: {word: n}, added: {word: n}}]) for the existing test files HEAD changed."""
    mb = git(repo, "merge-base", base, "HEAD").strip()
    rows = []
    fields = git(repo, "diff", "-M", "--name-status", "-z", "--diff-filter=MDRT", mb, "HEAD").split("\0")
    i = 0
    while i < len(fields) and fields[i]:
        status = fields[i][0]
        old = fields[i + 1]
        new = fields[i + 2] if status == "R" else old
        i += 3 if status == "R" else 2
        if not is_test_file(old):
            continue
        minus, plus, binary = [], [], False
        if status == "D":
            raw = subprocess.run(["git", "show", f"{mb}:{old}"], cwd=repo, capture_output=True, check=True).stdout
            binary = b"\0" in raw[:8000]
            minus = [] if binary else raw.decode("utf-8", "replace").splitlines()
        else:
            body = False
            for ln in git(repo, "diff", "-M", "-U0", mb, "HEAD", "--", old, new).splitlines():
                if ln.startswith("@@"):
                    body = True
                elif ln.startswith("Binary files "):
                    binary = True
                elif body and ln.startswith("-"):
                    minus.append(ln[1:])
                elif body and ln.startswith("+"):
                    plus.append(ln[1:])
        rows.append({"status": status, "path": new, "old": old, "binary": binary,
                     "removed": count(minus, REMOVED), "added": count(plus, ADDED)})
    return mb, sorted(rows, key=lambda r: r["old"])


def report(base, mb, rows):
    head = f"existing test files changed against {base} (merge base {mb[:10]}): "
    if not rows:
        return head + "none"
    out = [head + str(len(rows))]
    for r in rows:
        name = r["path"] if r["status"] != "R" else f"{r['old']} -> {r['path']}"
        nums = ("binary" if r["binary"] else
                "removed: " + " ".join(f"{w}:{n}" for w, n in r["removed"].items())
                + " | added: " + " ".join(f"{w}:{n}" for w, n in r["added"].items()))
        out.append(f"{r['status']} {name}  {nums}")
    return "\n".join(out)


def default_repo():
    """The checkout the command is run in (git finds its top level; in a worktree .git is a file), else the script's own."""
    try:
        return git(".", "rev-parse", "--show-toplevel").strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return str(pathlib.Path(__file__).resolve().parents[1])


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base", default="origin/main", help="the ref the branch is judged against (default: origin/main)")
    ap.add_argument("--repo", help="the checkout to judge (default: the one the command is run in, a git worktree included; "
                                   "outside any repository, the one this script lies in)")
    a = ap.parse_args(argv)
    try:
        mb, rows = changed(a.repo or default_repo(), a.base)
    except (subprocess.CalledProcessError, FileNotFoundError) as e:
        err = getattr(e, "stderr", b"") or b""
        print(f"cannot compare with {a.base}: {err.decode('utf-8', 'replace').strip() or e}", file=sys.stderr)
        return 2
    print(report(a.base, mb, rows))
    return 0


if __name__ == "__main__":
    sys.exit(main())
