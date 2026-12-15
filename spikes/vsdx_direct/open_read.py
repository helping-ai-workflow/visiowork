"""Open an existing .vsdx (under the spike temp dir) in an own headless Visio; read it (visiowork reader) + PNG per page.
usage: python3 -m spikes.vsdx_direct.open_read <name> [--png] [--save]"""
import json
import sys
import time

from spikes.vsdx_direct.harness import TMP, Own, com, visio_procs


def open_read(name, png=True, save=False, settle=False, heal=False):
    path = str(TMP / f"{name}.vsdx")
    tm = {}
    t = time.time()
    with Own(path) as v:
        tm["open_ms_visio"] = v.open_ms
        tm["open_wall"] = time.time() - t
        if heal:
            t = time.time()
            tm["heal_out"] = v.heal()
            tm["heal"] = time.time() - t
        if settle:
            t = time.time()
            tm["settle_out"] = v.settle()
            tm["settle"] = time.time() - t
        t = time.time()
        doc = com.read(path)
        tm["read"] = time.time() - t
        (TMP / f"{name}.model.json").write_text(doc.to_json(), encoding="utf-8")
        if png:
            t = time.time()
            for p in range(1, len(doc.pages) + 1):
                com.export_png(path, p, str(TMP / f"{name}-p{p}.png"))
            tm["export"] = time.time() - t
        if save:
            v.save()
    return tm


def retry(fn, *a, tries=5, **k):
    """Another worker's leak guard reaps new /Invisible Visio pids it did not start (seen: RPC server unavailable mid-run,
    no crash event): retry the whole run."""
    for i in range(tries):
        try:
            return fn(*a, **k)
        except Exception as e:      # noqa: BLE001
            if "RPC server is unavailable" not in str(e) and "0x800706BA" not in str(e) and "0x80010108" not in str(e):
                raise
            print(f"KILLED_EXTERNALLY try {i + 1}: retrying", flush=True)
            time.sleep(15)
    raise RuntimeError("gave up after repeated external kills")


if __name__ == "__main__":
    print("procs before:", visio_procs())
    print("TIMES", json.dumps(retry(open_read, sys.argv[1], "--png" in sys.argv, "--save" in sys.argv, "--settle" in sys.argv, "--heal" in sys.argv)))
    print("procs after:", visio_procs())
