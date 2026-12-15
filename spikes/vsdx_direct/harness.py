"""Spike S1 harness: own headless Visio (own.ps1) + visiowork's COM layer routed through vw_spike.ps1 (cannot create instances)."""
from __future__ import annotations

import os
import pathlib
import re
import subprocess

from visiowork import com  # noqa: E402  (win_tmp() is resolved before VISIOWORK_TMP is pointed at the spike's own folder)

WIN_TMP = com.win_tmp().rstrip("\\") + "\\spike-s1"
os.environ["VISIOWORK_TMP"] = WIN_TMP
os.environ["VISIOWORK_FORCE_NEW_INSTANCE"] = "1"
os.environ["WSLENV"] = ":".join([x for x in os.environ.get("WSLENV", "").split(":") if x] + ["VISIOWORK_FORCE_NEW_INSTANCE"])
os.environ.pop("VISIOWORK_SHOW", None)

HERE = pathlib.Path(__file__).resolve().parent
com.SCRIPT = HERE / "vw_spike.ps1"
OWN = HERE / "own.ps1"
TMP = pathlib.Path(com.to_wsl(WIN_TMP))
TMP.mkdir(parents=True, exist_ok=True)


def ps(*args, timeout=1800) -> str:
    r = subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", com.to_win(str(OWN)), *args],
                       capture_output=True, timeout=timeout)
    out = r.stdout.decode("utf-8", "replace")
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode("utf-8", "replace") + out)
    return out.strip()


def visio_procs() -> str:
    r = subprocess.run(["powershell.exe", "-NoProfile", "-Command",
                        "Get-CimInstance Win32_Process -Filter \"Name='VISIO.EXE'\" | ForEach-Object { \"$($_.ProcessId) $($_.CreationDate.ToString('s')) $([int]([string]$_.CommandLine -match '/Invisible'))\" }"],
                       capture_output=True)
    return r.stdout.decode().strip()


class Own:
    """An own InvisibleApp with `path` open (created when missing)."""

    def __init__(self, path: str, alert: int = 1, timeout: float = 1800):
        self.path = path
        try:
            out = ps("-Cmd", "launch", "-Path", com.to_win(path), "-Alert", str(alert), timeout=timeout)
        except subprocess.TimeoutExpired:
            print("open timed out (modal dialog?):", ps("-Cmd", "kill", "-Path", com.to_win(path)))
            raise
        self.pid = int(re.search(r"PID (\d+)", out).group(1))
        m = re.search(r"OPEN_MS (\d+)", out)
        self.open_ms = int(m.group(1)) if m else None

    def settle(self) -> str:
        return ps("-Cmd", "settle", "-Path", com.to_win(self.path))

    def heal(self) -> str:
        return ps("-Cmd", "heal", "-Path", com.to_win(self.path))

    def save(self):
        ps("-Cmd", "save", "-Path", com.to_win(self.path))

    def formulas(self, page: int, out: str) -> str:
        ps("-Cmd", "formulas", "-Path", com.to_win(self.path), "-Page", str(page), "-Out", com.to_win(out))
        return pathlib.Path(out).read_text(encoding="utf-8")

    def close(self):
        ps("-Cmd", "quit", "-Path", com.to_win(self.path))

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()
