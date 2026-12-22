"""amplong.py TAG PSDULEN: where a long A-MPDU stops matching: pilots (timing) and the hypothesis 'null delimiters from byte B on'."""
import sys, zlib, numpy as np
sys.path.insert(0, 'model')
import eht_sel as E, ppdu as PP, rxlib as R
from pbgen import delimiter
tag, L = sys.argv[1], int(sys.argv[2]); d = np.load(f'vec/amp_{tag}.npz'); o = np.concatenate([[0], np.cumsum(d['lens'])]); fr = [d['bytes'][a:b].tobytes() for a, b in zip(o, o[1:])]; mcs = int(d['mcs'])
def sub(f):
    m = bytearray(f); m[1] |= 8; m = bytes(m); s = delimiter(len(m)+4)+m+zlib.crc32(m).to_bytes(4, 'little'); return s+b'\0'*(-len(s) % 4)
S = [sub(f) for f in fr]; z = delimiter(0); fill = lambda s: (s+z*((L-len(s))//4+1))[:L]
p = E.EHTParams(mcs=mcs, gi_us=.8); b = E.band(p); T = np.sort(np.concatenate([b.data_tones, b.pilot_tones]))+2048; pt = b.pilot_tones+2048
Y = []
for x in d['iq']:
    x = x-x.mean(); pw = (abs(x[:len(x)//320*320])**2).reshape(-1, 320).mean(1); x = (x*.19/np.sqrt(np.median(pw[pw > pw.max()/5]))).astype(np.complex64); Y += [(x, q[1]) for q in PP.good_ppdus([x], 10)]
x, t0 = Y[0]; X = E.encode(fill(b''.join(S)), p)['X']; n = min(len(X), (len(x)-t0-44*320-2304-64)//4352); y = np.array([R.eht_sym(x, t0+44*320+2304+k*4352, 256, 4096) for k in range(n)])
def evm(X0, k):
    r = q = 0
    for i in range(0, len(T), 16):
        kk = T[i:i+16]; u = np.linspace(-1, 1, len(kk)); M = np.stack([X0[kk], X0[kk]*u], 1); c = np.linalg.lstsq(M, y[k][kk], rcond=None)[0]; r += (abs(y[k][kk]-M@c)**2).sum(); q += (abs(M@c)**2).sum()
    return round(float(10*np.log10(r/q)), 1)
H = np.mean([y[k][pt]/X[k][pt] for k in range(8)], 0)
print('pilot correlation with the channel of the first 8 symbols', [round(float(abs(np.vdot(H*X[k][pt], y[k][pt]))/np.linalg.norm(H*X[k][pt])/np.linalg.norm(y[k][pt])), 2) for k in range(n)])
print('all frames     ', [evm(X[k], k) for k in range(n)][:26])
X2 = E.encode(fill(b''), p)['X']; print('null delimiters', [evm(X2[k], k) for k in range(n)][:26])
for keep in range(1, 16):                                     # frames shifted: some frame left out / repeated after 'keep' frames
    for name, seq in (('skip 1', S[:keep]+S[keep+1:]), ('repeat 1', S[:keep]+S[keep-1:]), ('back to 0', S[:keep]+S)):
        k0 = int(sum(map(len, S[:keep]))*8//(3920*7.5))+2
        if k0+3 < n:
            Xs = E.encode(fill(b''.join(seq)), p)['X']; e = [evm(Xs[k], k) for k in range(k0, k0+3)]
            if min(e) < -8: print('  MATCH', keep, name, e)
