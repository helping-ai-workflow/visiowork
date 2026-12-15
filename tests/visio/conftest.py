"""Visio tests: tool-created instances are headless by default (Visio.InvisibleApp); tests never reuse a user instance.

Leak guard: VISIO pids present at session start are never touched. Only Visio processes this pytest session's own scripts
created are ever reaped: every script that creates an InvisibleApp appends its ProcessID to the registry file named by
VISIOWORK_PID_LOG (set below, forwarded to powershell through WSLENV). At session end a registered pid that is still alive,
started after the session began, carries /Invisible and has no visible main window is reaped and the session FAILS loudly.
A new /Invisible Visio that is NOT in the registry (a parallel session's instance) is only reported, never killed.
VISIOWORK_NO_REAP=1 disables reaping altogether (report only).
Document Recovery hygiene: after the reap, own entries (documents under %TEMP%\\visiowork) are scrubbed from Visio's AutoRecover11.ini, the
count is reported, and the session FAILS if any own line is still there afterwards.
"""
import os
import subprocess
import uuid

from visiowork import com

_REG = os.path.join(com.to_wsl(com.win_tmp()), f"pidlog-{uuid.uuid4().hex[:8]}.txt")
os.makedirs(os.path.dirname(_REG), exist_ok=True)
os.environ["VISIOWORK_PID_LOG"] = _REG

os.environ["VISIOWORK_FORCE_NEW_INSTANCE"] = "1"
_w = [x for x in os.environ.get("WSLENV", "").split(":") if x]
# VISIOWORK_SHOW=1 (opt-in, watch mode): InvisibleApp made visible without activation / focus-stealing; any other value = off
if os.environ.get("VISIOWORK_SHOW") != "1":
    os.environ.pop("VISIOWORK_SHOW", None)
for _n in ("VISIOWORK_FORCE_NEW_INSTANCE", "VISIOWORK_SHOW", "VISIOWORK_PID_LOG/p"):
    if _n not in _w:
        _w.append(_n)
os.environ["WSLENV"] = ":".join(_w)

_LIST = ("Get-Process VISIO -ErrorAction SilentlyContinue | ForEach-Object { $c = (Get-CimInstance Win32_Process -Filter \"ProcessId=$($_.Id)\").CommandLine; "
         "\"$($_.Id),$($_.StartTime.ToUniversalTime().Ticks),$([int]($c -match '/Invisible')),$([int]($_.MainWindowHandle -ne 0))\" }")


def _visio_procs() -> dict:
    r = subprocess.run(["powershell.exe", "-NoProfile", "-Command", _LIST], capture_output=True)
    out = {}
    for ln in r.stdout.decode("utf-8", "replace").split():
        if ln.count(",") == 3:
            a, b, c, w = ln.split(",")
            out[int(a)] = (int(b), c == "1", w == "1")   # (start ticks, /Invisible instance, has a visible main window)
    return out


_BEFORE: dict = {}
_LEAKED: list = []
_RAN = []
_SCRUBBED: list = []
_RECOVERY_LEFT: list = []


def pytest_runtest_setup(item):
    if item.get_closest_marker("visio"):
        _RAN.append(item.nodeid)


def pytest_sessionstart(session):
    _BEFORE.update(_visio_procs())


def _registered() -> set:
    try:
        with open(_REG, encoding="ascii", errors="ignore") as f:
            return {int(x) for x in f.read().split() if x.isdigit()}
    except OSError:
        return set()


def _own_recovery_lines() -> list:
    ini = com.recovery_ini()
    if not ini or not os.path.isfile(ini):
        return []
    with open(ini, "rb") as f:
        text = f.read().decode("utf-8", "surrogateescape")
    return [ln for ln in text.splitlines() if com.scrub_recovery_text(ln, com.win_tmp())[1]]


def _scrub_and_check() -> None:
    """After the reap: drop our own Document Recovery entries, then prove none is left (the scrub worked)."""
    _SCRUBBED.append(com.scrub_recovery())
    left = _own_recovery_lines()
    if left:
        _RECOVERY_LEFT.extend(left)


def pytest_sessionfinish(session, exitstatus):
    try:
        if not _RAN:
            return
        now = _visio_procs()
        new = [p for p, v in now.items() if p not in _BEFORE or v[0] != _BEFORE[p][0]]   # pid reuse -> start time differs
        foreign = [p for p in new if not now[p][1] or now[p][2]]   # a GUI Visio the user started / a visible watch instance: not reaped
        new = [p for p in new if now[p][1] and not now[p][2]]
        if foreign:
            print(f"\nnote: new non-/Invisible Visio pid(s) {foreign} appeared during the session; not touched")
        mine = [p for p in new if p in _registered()]
        others = [p for p in new if p not in mine]
        if others:
            print(f"\nnote: new /Invisible Visio pid(s) {others} are not from this session's scripts (a parallel session?); not reaped")
        if mine and os.environ.get("VISIOWORK_NO_REAP") == "1":
            print(f"\nnote: this session's Visio pid(s) {mine} are still running; VISIOWORK_NO_REAP=1: not reaped")
            mine = []
        if mine:
            _LEAKED.extend(mine)
            ids = ",".join(str(i) for i in mine)
            subprocess.run(["powershell.exe", "-NoProfile", "-Command", f"Stop-Process -Id {ids} -Force -ErrorAction SilentlyContinue"], capture_output=True)
            session.exitstatus = 1
        _scrub_and_check()
        if _RECOVERY_LEFT and os.environ.get("VISIOWORK_NO_REAP") != "1":
            session.exitstatus = 1
    finally:
        try:
            os.remove(_REG)
        except OSError:
            pass


def pytest_terminal_summary(terminalreporter):
    if _SCRUBBED:
        terminalreporter.write_line(f"visiowork: scrubbed {_SCRUBBED[0]} own Document Recovery entr{'y' if _SCRUBBED[0] == 1 else 'ies'} from AutoRecover11.ini")
    if _RECOVERY_LEFT and os.environ.get("VISIOWORK_NO_REAP") != "1":
        terminalreporter.section("VISIO RECOVERY LIST", red=True)
        terminalreporter.write_line(f"{len(_RECOVERY_LEFT)} own entr(ies) still in AutoRecover11.ini after the scrub: {_RECOVERY_LEFT[:5]}")
    if _LEAKED:
        terminalreporter.section("VISIO LEAK GUARD", red=True)
        terminalreporter.write_line(f"tests leaked {len(_LEAKED)} Visio process(es): {_LEAKED} (reaped; pre-existing pids {sorted(_BEFORE)} untouched)")
