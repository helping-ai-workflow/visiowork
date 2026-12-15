import sys
from spikes.vsdx_direct.harness import TMP, Own, com, ps
from spikes.vsdx_direct.open_read import retry
def f(name):
    p=str(TMP/f"{name}.vsdx")
    with Own(p) as v:
        h = v.heal() if "--heal" in sys.argv else ""
        return h + "\n" + ps("-Cmd","bbox","-Path",com.to_win(p),"-Page","1","-Out","1.45")
for n in [a for a in sys.argv[1:] if not a.startswith('--')]: print('==',n); print(retry(f,n))
