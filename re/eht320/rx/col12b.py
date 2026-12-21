import numpy as np, zlib, sys
sys.path.insert(0, 'model')
import rxlib as R, ppdu as P, eht_sel as E
from pbgen import delimiter
US = R.US
hdr = bytearray(bytes(np.load('vec/vec_fbufev_uc996.npz')['psdu_wo_fcs'][:26])); hdr[1] |= 8
p = E.EHTParams(mcs=10, gi_us=0.8); b = E.band(p); dt = b.data_tones + 2048
def model_pow(i):
    body = open(f'out/col_{i:02d}.bin', 'rb').read(); m = bytes(hdr) + body
    ps = delimiter(len(m) + 4) + m + zlib.crc32(m).to_bytes(4, 'little')
    X = E.encode(ps, p); return np.mean(np.abs(X['X'][0, dt]) ** 2), X['x']
seq = [int(l.split()[1][4:6]) for l in open('out/col_seq.txt') if not l.startswith('#')]
mp = {i: model_pow(i) for i in set(seq)}
print('col body  model<|X|^2>  model PAPR  meas data/L-LTF rms  meas PAPR')
for c in range(36):
    d, snaps = R.load(f'vec/vec_col_{c:02d}.npz'); rr, pk = [], []
    for si, t0, snr in P.good_ppdus(snaps, 25)[:10]:
        x = snaps[si]; s = x[t0 + int(51.2 * US) + 256: t0 + int(51.2 * US) + 256 + 4096]; l = x[t0 + 8 * US: t0 + 16 * US]
        if len(s) < 4096: continue
        rr.append(np.sqrt(np.mean(np.abs(s) ** 2) / np.mean(np.abs(l) ** 2))); pk.append(np.abs(s).max() / np.sqrt(np.mean(np.abs(s) ** 2)))
    xm = mp[seq[c]][1]; xs = xm[-4096:]
    print(f'{c:3d} {seq[c]:4d}  {mp[seq[c]][0]:8.3f}  {20*np.log10(np.abs(xs).max()/np.sqrt(np.mean(np.abs(xs)**2))):8.1f}   {np.median(rr):10.2f}   {20*np.log10(np.median(pk)):8.1f}')
