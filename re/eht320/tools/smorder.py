"""smorder.py NSYM: the AGG state machine's order in time around the end of a PPDU (0 us: PHY TXD_END count). TRANSMITS (dummy loads)."""
import sys; _A = sys.argv[1:]; sys.argv = sys.argv[:1]
from timeline import *
from collections import Counter, defaultdict
NS = int((_A or [100])[0]); H = defaultdict(Counter); FR = defaultdict(list); n = 0
with Stream() as t:
    setup(t, NS, secs=100); time.sleep(.2)
    for _ in range(250):
        ops = []
        for _ in range(25): ops += [rf.delay(int(os.environ.get('DT', 20))), rf.r32(0x81060068), rf.r32(0x8328c084), rf.r32(0x830e22f0), rf.r32(P+0x3a0)]
        v = np.array(t.w.run(ops), np.int64).reshape(-1, 5)[:, 1:]
        for sh, nm in ((0, 'end'), (16, 'txv')):
            c = v[:, 1] >> sh & 0xffff; e = np.flatnonzero(np.diff(c))
            if len(e):
                t0 = v[e[0]+1, 0]
                for g, _, s, f in v: H[nm, int((g-t0)//40)*40][int(s) & 0x337777] += 1; FR[nm, int((g-t0)//40)*40].append(int(f) & 0xfff)
    t.stop()
for k in sorted(H): print(k, [(hex(s), n) for s, n in H[k].most_common(3)], 'free', int(np.mean(FR[k])))
