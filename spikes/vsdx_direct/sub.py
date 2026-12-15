import sys
from spikes.vsdx_direct.harness import TMP, Own, com, ps
from spikes.vsdx_direct.open_read import retry
def f(name, ids):
    p=str(TMP/f"{name}.vsdx")
    with Own(p):
        return "\n".join(f"-- {i}\n" + ps("-Cmd","sub","-Path",com.to_win(p),"-Page","1","-Out",i) for i in ids)
print(retry(f, sys.argv[1], sys.argv[2:]))
