"""longrun.py SECONDS [NSYM]: level, spacing and gap of the endless stream over a long run. TRANSMITS (dummy loads)."""
import sys; _A = sys.argv[1:]; sys.argv = sys.argv[:1]
from runs import *; import iq, gapcap
def go():
    gapcap.recv(40000000); ns = int(_A[1]) if len(_A) > 1 else 380
    with Stream() as t:
        setup(t, ns, secs=float(_A[0])); alive(t); t0 = time.time(); last = None
        while time.time()-t0 < float(_A[0])-3:
            p = env(np.asarray(iq.grab(256)[2]), 10); a = t.w.run([rf.r32(0x81060068), rf.r32(0x8328c084)]+[rf.r32(0x8328fd00+4*i) for i in range(3)]+[rf.r32(0x8328a830), rf.r32(0x8328a858)]); hi = round(float(np.percentile(p, 90)), 1); on = round(float((p > hi-6).mean()), 2)
            if last is None or abs(hi-last) > 1 or int(time.time()-t0) % 10 == 0: print(round(time.time()-t0, 1), 's level', hi, 'on', on, 'floor', round(float(p.min()), 1), 'ppdus', a[1] & 0xffff, [hex(x) for x in a[2:]], flush=True)
            last = hi; time.sleep(.5)
        print(t.status(), t.err()); t.stop()
persist(go)
