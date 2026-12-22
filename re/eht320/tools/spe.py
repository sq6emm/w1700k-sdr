"""spe.py: LWTBL SPE_IDX 0..31: which PPDUs reach band 1's receiver, and how strong. TRANSMITS (dummy loads)."""
import sys; _A = sys.argv[1:]; sys.argv = sys.argv[:1]
from runs import *; import iq, gapcap
def go():
    gapcap.recv(40000000)
    with Stream() as t:
        setup(t, 20, secs=300); time.sleep(.2); alive(t)
        for k in range(32):
            t.lw[6] = t.lw[6] & ~0xf80 | k << 7; t.tables(); time.sleep(.05); p = np.concatenate([env(np.asarray(iq.grab(256)[2]), 20) for _ in range(3)]); h = np.histogram(p, bins=np.arange(-58, -20, 3))
            print('SPE', k, {int(b): round(float(n/len(p)), 2) for n, b in zip(*h) if n > .02*len(p)}, flush=True)
        t.stop()
persist(go)
