"""check.py DIR IN.cs16 CAPTURES.npz [PROCS]: what band 1's receiver saw (play.py --captures) against the file and against the signal the encoder promised (encode.py --check).
In windows of 40 symbols (0.53 ms) over the whole time of them, prefix, pilot and null tones included; the coupling from transmitter to receiver is one 192-tap
filter a window, fitted on the promised signal. Then the order of the transmissions. Needs scipy; a signal that repeats every few transmissions cannot show the order."""
import json, sys
from multiprocessing import Pool
import numpy as np
from scipy.fft import fft, ifft, next_fast_len
from scipy.linalg import solve_toeplitz
SY, WN, NT, CUT = 4224, 40, 192, 96
db = lambda v: float(10*np.log10(max(v, 1e-30)))
def firfit(s, y):
    M = next_fast_len(len(s)+2*NT); F = fft(s, M); r = ifft(F*F.conj())[:NT].copy(); r[0] *= 1+1e-6; p = ifft(fft(y, M)*fft(np.roll(np.r_[s, np.zeros(M-len(s))], -CUT)).conj())[:NT]; return solve_toeplitz((r, r.conj()), p)
def conv(h, s): M = next_fast_len(len(s)+2*NT); return np.roll(ifft(fft(h, M)*fft(s, M)), -CUT)[:len(s)]
cx = lambda a: a[:, 0].astype(float)+1j*a[:, 1]
G = {}
def window(p, k): i = (p*G['ns']+k)*SY; s = cx(G['s'][i:i+WN*SY]); x = cx(G['x'][i:i+WN*SY]); return s, np.r_[x, np.zeros(len(s)-len(x))]
def look(a):
    f = cx(a); f -= f.mean(); M = next_fast_len(len(f)+WN*SY); FF = fft(f, M); R = []
    for p in range(G['cnt']):
        for k in range(0, G['ns']-WN+1, WN):
            z, _ = window(p, k)
            if not z.any(): continue
            c = abs(ifft(FF*fft(z, M).conj()))[:len(f)-len(z)]; j = int(c.argmax()); q = c[j]/np.median(c)
            if q > 12: R.append((q, j, p, k))
    out = []
    for q, j, p, k in sorted(R, reverse=True):
        if any(abs(j-o[0]) < WN*SY-200 for o in out): continue
        z, x = window(p, k); y = f[j:j+len(z)]; h = firfit(z, y); u = conv(h, z); v = conv(h, x); v = v*np.vdot(v, y)/np.vdot(v, v); out.append((j, p, k, (abs(y-v)**2).sum()/(abs(v)**2).sum(), (abs(y-u)**2).sum()/(abs(u)**2).sum()))
    return sorted(out)
def main(d, src, cap, procs=8):
    with open(d+'/plan.json') as f: q = json.load(f)
    x = np.memmap(src, '<i2', 'r').reshape(-1, 2)
    src_len = len(x)
    if len(x) < q['samples']: x = np.tile(x, (-(-q['samples']//len(x)), 1))
    G.update(ns=q['symbols'], cnt=q['count'], s=np.memmap(d+'/expect.cs16', '<i2', 'r').reshape(-1, 2), x=x); K = np.load(cap)['iq']
    with Pool(int(procs)) as po: R = po.map(look, list(K), 1)
    A = [o for r in R for o in r]; print(f'{len(K)} captures, {len(A)} windows of {WN} symbols, from {len({o[1] for o in A})} of {G["cnt"]} transmissions')
    if not A: return
    keep = [o for o in A if o[4] < 4*np.median([p[4] for p in A])]; m = lambda i: db(np.mean([o[i] for o in keep])); print(f'whole-signal error {m(3):.1f} dB (worst window {db(max(o[3] for o in keep)):.1f}), against the promised signal {m(4):.1f} dB, {len(keep)} windows used')
    tot = bad = 0
    for r in R:
        for a, b in zip(r, r[1:]): tot += a[1] != b[1]; bad += not (b[1] == a[1] and b[2] > a[2] or b[1] == (a[1]+1) % G['cnt'] and b[2] < 2*WN)
    print(f'changes of transmission seen {tot}, out of order {bad}'+(' (the file was repeated: this says nothing)' if len(x) > q['samples'] or q['samples'] % src_len == 0 and q['samples'] > src_len else ''))
if __name__ == '__main__': main(*sys.argv[1:])
