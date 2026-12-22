"""ampchk.py TAG PSDULEN: are the A-MPDU's bytes on air what we predict?  EVM of each data symbol against the encoded prediction, for several layouts."""
import sys, zlib, numpy as np
sys.path.insert(0, 'model')
import eht_sel as E, ppdu as PP, rxlib as R
from pbgen import delimiter
tag, L = sys.argv[1], int(sys.argv[2]); d = np.load(f'vec/amp_{tag}.npz'); o = np.concatenate([[0], np.cumsum(d['lens'])]); fr = [d['bytes'][a:b].tobytes() for a, b in zip(o, o[1:])]; mcs = int(d['mcs'])
def psdu(fr, retry=1, eof=0, endeof=0, sn0=None):
    s = b''
    for q, f in enumerate(fr):
        m = bytearray(f); m[1] |= 8*retry
        if sn0 is not None: m[22:24] = ((sn0+q & 0xfff) << 4).to_bytes(2, 'little')
        m = bytes(m); s += delimiter(len(m)+4, eof)+m+zlib.crc32(m).to_bytes(4, 'little'); s += b'\0'*(-len(s) % 4)
    z = delimiter(0, endeof)
    while len(s) < L: s += z
    return s[:L]
p = E.EHTParams(mcs=mcs, gi_us=.8); b = E.band(p); tones = np.sort(np.concatenate([b.data_tones, b.pilot_tones]))+2048
Y = []; sn = [x-x.mean() for x in d['iq']]
for x in sn:
    pw = (abs(x[:len(x)//320*320])**2).reshape(-1, 320).mean(1); g = .19/np.sqrt(np.median(pw[pw > pw.max()/5])); x = (x*g).astype(np.complex64)
    for t0, snr in [(q[1], q[2]) for q in PP.good_ppdus([x], 10)]: Y.append((x, t0, snr))
print(tag, 'PPDUs', len(Y), 'snr', [round(float(y[2])) for y in Y], 'plan', {k: v for k, v in E.plan(L, p).items() if k in ('nsym', 'a', 'ncw')}, 'delim0', delimiter(0).hex())
for name, kw in (tuple((f'copy {c}', dict(retry=0, sn0=29+len(fr)*c)) for c in range(9)) if len(sys.argv) > 3 and sys.argv[3] == 'fresh' else (('retry', {}),) if len(sys.argv) > 3 else (('retry', {}), ('no retry', dict(retry=0)), ('EOF pad', dict(endeof=1)))):
    X = E.encode(psdu(fr, **kw), p)['X']; n = len(X)
    for x, t0, snr in Y:
        e = []
        for k in range(n):
            t = t0+44*320+2304+k*4352
            if t+4400 > len(x): break
            y = R.eht_sym(x, t, 256, 4096); r = q = 0
            for i in range(0, len(tones), 16):
                kk = tones[i:i+16]; X0 = X[k, kk]; u = np.linspace(-1, 1, len(kk)); M = np.stack([X0, X0*u], 1); c = np.linalg.lstsq(M, y[kk], rcond=None)[0]; r += (abs(y[kk]-M@c)**2).sum(); q += (abs(M@c)**2).sum()
            e.append(round(float(10*np.log10(r/q)), 1))
        print(f'  {name:9s} snr {snr:4.0f}: {e[:120]}', flush=True)
