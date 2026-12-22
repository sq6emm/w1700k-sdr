import sys; ARGS = sys.argv[1:]
from ampdu import *
with Tx() as t:
    t.limits(); t.edca(); t.no_report(); print('CTCR0', [hex(v) for v in t.no_fill()])
    for mcs, n, fl in [tuple(int(v) for v in a.split(',')) for a in ARGS]:
        t.rate(0x3c0 | mcs); (t.put_host if os.environ.get('HOST') else t.put)([A.X.frame_bytes(n=fl, seq=k) for k in range(n)]); t.queue(); r = t.go(steps=30, us=700); t.off()
        q = t.w.run([rf.r32(P+0x620-0x20), rf.r32(P+0x800), rf.r32(P+0x3a0)])
        print(f'MCS{mcs} {n} x {fl} B = {n*((fl+11)//4*4)} B: {brief(r)} err {[hex(x) for x in t.err()]} q {[hex(x) for x in q]}', flush=True)
