"""timeline.py [NSYM] [KEEP]: spacing of the endless stream's PPDUs, off the WM's 1 MHz clock. TRANSMITS (dummy loads)."""
import sys, subprocess; MYA = sys.argv[1:]; sys.argv = sys.argv[:1]
from stream import *
import numpy as np
def spacing(t, n=12):
    T = []
    for _ in range(n):
        ops = []
        for _ in range(40): ops += [rf.delay(500), rf.r32(0x81060068), rf.r32(0x8328c084)]
        v = t.w.run(ops); tt = np.array(v[1::3], np.int64); c = np.array(v[2::3]) & 0xffff; e = [int(tt[i]) for i in range(1, len(c)) if c[i] != c[i-1]]; T += list(np.diff(e))
    return T
def setup(t, ns, np_=None, secs=8, **kw):
    L, F = lens_for(ns); per = len(F); np_ = np_ or max(1, min(8, 4096//per))
    t.memory([A.X.frame_bytes(n=26, seq=1+k % per)+os.urandom(F[k % per]-26) for k in range(per*np_)]); t.start(per, per*np_, F[0], F[-1], secs, ns*13.6+60+2.05*per, **kw)
class Dead(Exception): pass
def alive(t):
    """the load still transmits, or Dead (reload with acload.sh)"""
    a = t.rd(0x8328c084); time.sleep(.05)
    if (t.rd(0x8328c084)-a) & 0xffff == 0: raise Dead('no PPDUs: dead load')
def persist(fn, tries=6):
    """fn() again after a reload each time the load turns out dead"""
    import subprocess
    for _ in range(tries):
        try: return fn()
        except Dead as e: print(e, '- reloading', flush=True); subprocess.run(['./acload.sh'], capture_output=True)
if __name__ == '__main__':
    for a in MYA:                                    # NSYM[:PACE[:KEEP]]
        ns, pace, keep = (list(map(int, a.split(':')))+[0, 200])[:3] if a.count(':') < 2 else map(int, a.split(':'))
        with Stream() as t:
            setup(t, ns, keep=keep or 200, pace=pace); time.sleep(.3); T = np.array(spacing(t) or [0]); print(f'{ns} symbols {ns*13.6:.0f} us, pace {pace}: spacing mean {T.mean():.0f} us ({T.min()}..{T.max()})', t.status(), [hex(x) for x in t.err()], flush=True); t.stop()
        if not T.any(): sys.exit(3)
