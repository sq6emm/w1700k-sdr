"""order.py DIR CAPTURES.npz [PROCS]: the order of the transmissions in captures at 40 MS/s (play.py --rate 40000000 --captures), 13 ms each, against encode.py --check's expect.cs16."""
import json, sys
from multiprocessing import Pool
import numpy as np
from scipy.fft import fft, ifft, next_fast_len
SY, WN = 4224, 40
G = {}
def ref(p):
    a = G['s'][p*G['ns']*SY:(p*G['ns']+WN)*SY]; F = fft(a[:, 0].astype(float)+1j*a[:, 1]); n = len(F); m = n//8; return ifft(np.r_[F[:m//2], F[n-m//2:]])
def look(a):
    f = a[:, 0].astype(float)+1j*a[:, 1]; f -= f.mean(); M = next_fast_len(len(f)+WN*SY//8); F = fft(f, M); o = []
    for p in range(G['cnt']):
        z = ref(p); c = abs(ifft(F*fft(z, M).conj()))[:len(f)-len(z)]; j = int(c.argmax()); q = c[j]/np.median(c)
        if q > 12: o.append((j/40, p, round(float(q))))
    return sorted(o)
def main(d, cap, procs=8):
    with open(d+'/plan.json') as f: q = json.load(f)
    G.update(ns=q['symbols'], cnt=q['count'], s=np.memmap(d+'/expect.cs16', '<i2', 'r').reshape(-1, 2)); K = np.load(cap)['iq']
    with Pool(int(procs)) as po: R = po.map(look, list(K), 1)
    n = bad = 0; T = []; seen = set()
    for r in R:
        seen |= {p for _, p, _ in r}
        for a, b in zip(r, r[1:]): n += 1; bad += b[1] != (a[1]+1) % q['count']; T.append(b[0]-a[0])
    print(f'{len(K)} captures, {len(seen)} of {q["count"]} transmissions seen, {n} changes, {bad} out of order, spacing {min(T):.1f}..{max(T):.1f} us' if T else 'nothing recognised')
if __name__ == '__main__': main(*sys.argv[1:])
