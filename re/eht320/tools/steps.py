"""steps.py SECONDS: tools/txiq.py's own path with a file whose 8 transmissions each hold one tone (-14, -10 .. +14 MHz): are they on air in order, all the time? TRANSMITS (dummy loads)."""
import sys; _A = sys.argv[1:]; sys.argv = sys.argv[:1]
from txiq import *; import iq, gapcap
def order(x):
    x = x-x.mean(); n = 40*100; o = []
    for i in range(0, len(x)-n, n):
        X = abs(np.fft.fft(x[i:i+n]*np.hanning(n)))**2; f = np.fft.fftfreq(n, 1/40.); p = [X[abs(f-(-14+4*k)) < 1.3].sum() for k in range(8)]; k = int(np.argmax(p)); o.append(k if p[k] > 6*np.median(p) else -1)
    s = []
    for k in o:
        if not s or s[-1][0] != k: s.append([k, 0])
        s[-1][1] += .1
    return [(k, round(d, 1)) for k, d in s if d >= .3]
def go():
    gapcap.recv(40000000); fr, per, ns = frames(); secs = float(_A[0])
    with Stream() as t:
        play(t, fr, per, ns, secs); t0 = time.time(); ok = n = 0; first = None
        while t.status()['state'] == 1:
            s = order(np.asarray(iq.grab(256)[2])); q = [k for k, _ in s if k >= 0]; good = len(q) > 1 and all((b-a) % 8 == 1 for a, b in zip(q, q[1:])); ok += good; n += 1
            if not good or n % 12 == 0: print(round(time.time()-t0, 1), 's', s, flush=True)
            time.sleep(.3)
        s = t.status(); print('captures in order', ok, 'of', n, 'over', round(time.time()-t0, 1), 's;', s, [hex(x) for x in t.err()]); t.stop()
persist(go)
