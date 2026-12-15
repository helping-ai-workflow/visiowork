"""P1-P2 source: run tb.sv (RTL: pulse_sync_* from ./rtl) under Verilator and keep the VCD.

The VCD itself is the product (visiowork `wave import --vcd` reads it).  RTL parameters: SYNC_STAGES=2, RESET_VALUE=1
(set in tb.sv and, for the yosys cross-check, in RTL_PARAMS).
"""
from __future__ import annotations

import pathlib
import re
import shutil
import subprocess

HERE = pathlib.Path(__file__).resolve().parent
RTL_DIR = HERE / "rtl"
RTL_FILES = [RTL_DIR / f"{n}.sv" for n in ("pulse_sync_chain", "pulse_sync_tx", "pulse_sync_rx", "pulse_sync_example")]
TOP = "pulse_sync_example"
TB = HERE / "tb.sv"
RTL_PARAMS = {"SYNC_STAGES": 2, "RESET_VALUE": 1}   # yosys chparam (ints)
RTL_DEFINES: dict = {}
TS_PS = 1                             # VCD timescale 1 ps
RST_END_PS = 22000                    # tb.sv: both resets release at 22 ns (power-on reset, asserted at 0.5 ns)
T_START_PS = 500                      # just after tb.sv's 0.5 ns reset-assert artifact: earlier samples fold into the initial level

# name -> (clk_b half period ns, trigger edges ns, end ns, title)
SCENARIOS = {
    "P1": (7, [55, 125, 195, 265, 335], 400, "P1 slow destination clock (clk_b 14 ns), 5 pulses"),
    "P2": (3, [55, 85, 115, 145, 175, 205], 300, "P2 fast destination clock (clk_b 6 ns), 6 pulses 30 ns apart"),
}
SIGNALS = ["tb.clk_a", "tb.rst_a_n", "tb.pulse_a", "tb.u_dut.toggle_a",
           "tb.clk_b", "tb.rst_b_n", "tb.u_dut.u_rx.toggle_b", "tb.u_dut.u_rx.toggle_b_q", "tb.pulse_b"]
CLOCKS = ["tb.clk_a", "tb.clk_b"]


def available() -> bool:
    return shutil.which("verilator") is not None


def build(workdir: pathlib.Path) -> pathlib.Path:
    """Compile tb.sv + RTL into workdir/obj/tbsim."""
    workdir.mkdir(parents=True, exist_ok=True)
    cmd = ["verilator", "--binary", "--timing", "--trace", "-Wno-fatal", "-Wno-lint", "-Wno-style", "--top-module", "tb",
           "-Mdir", str(workdir / "obj"), "-o", "tbsim", str(TB), *map(str, RTL_FILES)]
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=workdir)
    exe = workdir / "obj" / "tbsim"
    if r.returncode != 0 or not exe.exists():
        raise RuntimeError(f"verilator failed:\n{r.stdout}\n{r.stderr}")
    return exe


def run(exe: pathlib.Path, name: str, workdir: pathlib.Path) -> tuple:
    """Simulate scenario `name`; returns (vcd path, RESULT line). Asserts pulse_b count == trigger count (no fake, no loss)."""
    hb, trig, tend, _title = SCENARIOS[name]
    d = workdir / name
    d.mkdir(parents=True, exist_ok=True)
    args = [str(exe), f"+HB={hb}", f"+TEND={tend}"] + [f"+T{i}={t}" for i, t in enumerate(trig)]
    r = subprocess.run(args, capture_output=True, text=True, cwd=d)
    line = next((x for x in r.stdout.splitlines() if x.startswith("RESULT")), "")
    m = re.match(r"RESULT trig=(\d+) pulse_b=(\d+)", line)
    if not m or int(m[1]) != len(trig) or int(m[2]) != len(trig):
        raise RuntimeError(f"{name}: unexpected {line!r}\n{r.stdout}{r.stderr}")
    return d / "wave.vcd", line
