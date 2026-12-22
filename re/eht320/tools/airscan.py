"""airscan.py GROUP...: which bit makes every PPDU of the endless stream go on air (normally 8 on, 8 off)? Groups: lw tmac agg phy. TRANSMITS (dummy loads). airscan.json"""
import sys; _A = sys.argv[1:]; sys.argv = sys.argv[:1]
import gapscan as G
from runs import *; import iq, gapcap, subprocess
def frac(n=2):
    o = []
    for _ in range(n): p = env(np.asarray(iq.grab(256)[2]), 20); o.append((p > -42).mean())
    return round(float(np.mean(o)), 2)
OUT = 'airscan.json'; done = json.load(open(OUT)) if os.path.exists(OUT) else {}; jobs = []
B2 = 0x83280000
G.GROUPS['phy'] = [B2+o for o in (0xb000, 0xb004, 0xb008, 0xb00c, 0xb014, 0xb018, 0xb01c, 0xb020, 0xb024, 0xb028, 0xb02c, 0xb030, 0xb034, 0xb038, 0xb03c, 0xb040, 0xb044, 0xb048, 0xb04c, 0xa000, 0xa0f0)]
for g in _A: jobs += [('lw', d, b) for d in (6, 5, 3, 9, 7, 4, 28, 30, 31, 2) for b in range(32)] if g == 'lw' else [('reg', a, b) for a in G.GROUPS[g] for b in range(32)]
jobs = [j for j in jobs if repr(j) not in done]; print(len(jobs), 'bits', flush=True)
while jobs:
    try:
        gapcap.recv(40000000)
        with Stream() as t:
            setup(t, 20, secs=900); time.sleep(.2); alive(t); base = frac(4); print('base', base, 'LW', [hex(x) for x in t.lw[:12]], flush=True)
            while jobs:
                k, a, b = jobs.pop(0)
                if k == 'lw': l = list(t.lw); l[a] ^= 1 << b; t.tables(lw=l); f = frac(); t.tables(); st = 1
                else: o = t.rd(a); t.wr([(a, o ^ 1 << b)]); st = (t.rd(a) ^ o) >> b & 1; f = frac() if st else base; t.wr([(a, o)])
                done[repr((k, a, b))] = (st, f); json.dump(done, open(OUT, 'w'))
                if st and (f > .62 or f < .2): g = frac(3); print(k, hex(a), 'bit', b, 'on air', f, 'restored', g, flush=True); alive(t)
            t.stop()
    except Exception as e: print('lost', repr(e)[:100], flush=True)
    if jobs: subprocess.run(['./acload.sh'], capture_output=True)
