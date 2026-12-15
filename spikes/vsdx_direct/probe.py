"""Open a generated document N times (own headless Visio each time) and print the lane probe: determinism of the on-load recalc."""
import sys
import time

from spikes.vsdx_direct.harness import TMP, Own, com, ps
from spikes.vsdx_direct.open_read import retry


def once(name, wait=0, read=False):
    path = str(TMP / f"{name}.vsdx")
    with Own(path) as v:
        a = ps("-Cmd", "probe", "-Path", com.to_win(path))
        time.sleep(wait)
        b = ps("-Cmd", "probe", "-Path", com.to_win(path))
        c = ""
        if read:
            com.read(path, 1)
            c = ps("-Cmd", "probe", "-Path", com.to_win(path))
        return v.open_ms, f"{a}\n.. after {wait}s:\n{b}\n.. after read:\n{c}"


if __name__ == "__main__":
    for i in range(int(sys.argv[2])):
        ms, out = retry(once, sys.argv[1], float(sys.argv[3]) if len(sys.argv) > 3 else 0, "--read" in sys.argv)
        print(f"--- open {i + 1}: {ms} ms\n{out}", flush=True)
