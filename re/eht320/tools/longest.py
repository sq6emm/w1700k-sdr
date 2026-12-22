"""longest.py FRAMES.npz COPIES: one very long A-MPDU per copy, back to back; lengths, timing and leftovers. TRANSMITS (dummy loads)."""
import sys; ARGS = sys.argv[1:]
from ampdu import *
import numpy as np
for a in ARGS[:-1]:
    d = np.load(a); o = np.concatenate([[0], np.cumsum(d['lens'])]); fr = [d['bytes'][x:y].tobytes() for x, y in zip(o, o[1:])]; cop = int(ARGS[-1])
    with Tx() as t:
        t.edca(); t.no_report(); t.no_fill(); t.limits(min(1023, len(fr))); t.rate(0x3cd); t.put_host(fr); t.queue(copies=cop); c0 = t.rd(0x8328c084) & 0xffff; us = int(d['ns'])*13.6*cop*1.3/36+20
        ops = [rf.rmw32(ARB, 256, 0)]
        for _ in range(36): ops += [rf.delay(int(us)), rf.r32(0x81060068), rf.r32(0x8328c084), rf.r32(0x8328a858)]
        v = t.w.run(ops)[1:]; time.sleep(.05); t.off(); T = np.array(v[1::4], np.int64); C = (np.array(v[2::4])-c0) & 0xffff; Ln = [x & 0x3fffff for x in v[3::4]]
        ch = [(int(T[i]-T[0]), int(C[i]), Ln[i]) for i in range(len(C)) if i == 0 or C[i] != C[i-1] or Ln[i] != Ln[i-1]]
        print(a.split('/')[-1], len(fr), 'frames, wanted PSDU', int(d['psdulen']), f'air {int(d["ns"])*13.6/1000:.2f} ms: (us, PPDUs, length)', ch, 'end', (t.rd(0x8328c084)-c0) & 0xffff, 'err', [hex(x) for x in t.err()], flush=True)
