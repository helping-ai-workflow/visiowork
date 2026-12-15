"""Root conftest: puts the repo root on sys.path.

tests/visio needs Windows Visio via WSL (powershell.exe + wslpath): off WSL (e.g. Linux CI) the directory is not collected
at all, because its modules translate paths at import. That is an environment capability, not a hidden failure.
"""
import shutil

collect_ignore = [] if (shutil.which("wslpath") and shutil.which("powershell.exe")) else ["tests/visio"]
