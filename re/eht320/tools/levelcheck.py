"""levelcheck.py [NSYM...]: after a start, is every PPDU on air? TRANSMITS (dummy loads)."""
import sys; _A = sys.argv[1:]; sys.argv = sys.argv[:1]
from runs import *; import iq, gapcap
def go():
    gapcap.recv(40000000)
    for ns in map(int, _A or ['20', '100', '380', '100', '100']):
        with Stream() as t:
            setup(t, ns, secs=60); alive(t); p = np.concatenate([env(np.asarray(iq.grab(256)[2]), 10) for _ in range(12)]); print(ns, 'symbols: on air', round(float((p > -40).mean()), 3), 'held after', t.held, t.status(), [hex(x) for x in t.err()], flush=True); t.stop()
persist(go)
