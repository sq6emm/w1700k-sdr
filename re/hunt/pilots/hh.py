"""hh.py: complex channel per tone (up to sign) of a BPSK (MCS 0) one-stream setting, from E[X^2] over the symbols of one burst."""
from bf import *
def H2(tries=12):
    best = None
    for _ in range(tries):
        r = syms(np.asarray(iq.grab(256)[2]))
        if r is None or r[1] < .3: continue
        X = r[0]; h2 = (X**2).mean(0); coh = np.median(abs(h2)/(abs(X)**2).mean(0))
        if best is None or len(X)*coh > best[0]: best = (len(X)*coh, h2, (abs(X)**2).mean(0), len(X), coh)
        if len(X) > 60: break
    return best
def bfset(t, nss, codes, p=1, se=0):
    t.off(); clk(t, 1); put(t, 1, p, 0, tag1(p, 2, nss)); put(t, 2, p, 0, tag2(se)); fill(t, p, codes); clk(t, 0); bfon(t)
def flat(ps, ph=0): return np.full((4, 1024), ps << 9 | ph)
