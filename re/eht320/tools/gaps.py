"""gaps.py: time between A-MPDUs of a long queue under different contention settings (TRANSMITS; dummy loads)."""
from ampdu import *
import numpy as np
def times(t, us=250, n=30):
    c0 = t.rd(0x8328c084) & 0xffff; ops = [rf.rmw32(ARB, 256, 0)]
    for _ in range(n): ops += [rf.delay(us), rf.r32(0x81060068), rf.r32(0x8328c084)]
    v = t.w.run(ops)[1:]; t.off(); tt = np.array(v[1::3], np.int64); c = (np.array(v[2::3])-c0) & 0xffff; return [(int((a-tt[0]) & 0xffffffff)+us, int(b)) for a, b in zip(tt, c)][::3]
with Tx() as t:
    t.limits(16); t.no_report(); t.rate(0x3cd); t.put([A.X.frame_bytes(n=4063, seq=k) for k in range(16)])
    save = t.w.run([rf.r32(0x830e3030+4*i) for i in range(68)])
    def restore(): t.wr([(0x830e3030+4*i, v) for i, v in enumerate(save)])
    for name, f in (('default', lambda: None), ('030-06c = 1', lambda: t.wr([(0x830e3030+4*i, 1) for i in range(16)])), ('030-06c = 0', lambda: t.wr([(0x830e3030+4*i, 0) for i in range(16)])),
                    ('0b0-13c = 1', lambda: t.wr([(0x830e30b0+4*i, 1) for i in range(32)])), ('all = 1', lambda: t.wr([(0x830e3030+4*i, 1) for i in range(16)]+[(0x830e30b0+4*i, 1) for i in range(32)])), ('070-084 = 1', lambda: t.wr([(0x830e3074+4*i, 1) for i in range(5)]))):
        restore(); f(); t.queue(copies=20)
        try: print(name, times(t), 'err', hex(t.err()[1]), flush=True)
        except Exception as e: print(name, repr(e)[:120])
    restore()
