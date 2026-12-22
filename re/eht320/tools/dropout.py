"""dropout.py: received power of the endless stream over seconds, with the receiver at 40 MS/s. TRANSMITS (dummy loads)."""
import sys; _A = sys.argv[1:]; sys.argv = sys.argv[:1]
from timeline import *
import iq, gapcap
rate = int(_A[0]) if _A else 40000000; gapcap.recv(rate)
def pw(): x = np.asarray(iq.grab(64)[2]); x = x-x.mean(); p = (abs(x[:len(x)//64*64])**2).reshape(-1, 64).mean(1); return round(float(10*np.log10(np.percentile(p, 90)+1e-20)), 1)
for rep in range(2):
    with Stream() as t:
        print('silent', pw()); setup(t, 100, secs=60); t0 = time.time(); L = []
        while time.time()-t0 < 8: L.append((round(time.time()-t0, 1), pw()))
        print(L, t.status(), [hex(x) for x in t.err()], flush=True); t.stop()
