"""contrast.py CAPTURE.npz NSYM [MASK.npy] [min_snr]: per-tone power contrast of painted bars.
For every PPDU (L-LTF SNR >= min_snr) with 2x EHT-LTF, GI 0.8: per data symbol, |Y|^2/|H_LTF|^2 on the
data tones; reports mean power on-bars / off-bars in dB per symbol (median over PPDUs), plus the
reference L-LTF->EHT-LTF calibrated ratio.  MASK default: 20 MHz on/off bars (out/pb_*_mask.npy)."""
import sys, numpy as np
import rxlib as R, ppdu as P, eht_sel as E
fn, nsym = sys.argv[1], int(sys.argv[2])
p = E.EHTParams(mcs=0, gi_us=0.8); b = E.band(p); dt = b.data_tones + 2048
on = np.load(sys.argv[3]) if len(sys.argv) > 3 else (((dt) // 256) % 2 == 0)
min_snr = float(sys.argv[4]) if len(sys.argv) > 4 else 25
d, snaps = R.load(fn)
US, GI = R.US, 256
res = []
for si, t0, snr in P.good_ppdus(snaps, min_snr):
    x = snaps[si]
    t_ltf = t0 + 44 * US; t_d = t_ltf + 256 + 2048
    if t_d + nsym * (GI + 4096) + 64 > len(x):
        continue
    Y2 = R.eht_sym(x, t_ltf, 256, 2048)
    G = np.zeros(4096); G[0::2] = np.abs(Y2) ** 2 * 2
    G[1:-1:2] = 0.5 * (G[0:-2:2] + G[2::2])          # odd tones: neighbour average
    g = G[dt]; ok = g > 0
    row = []
    for n in range(nsym):
        Y = R.eht_sym(x, t_d + n * (GI + 4096), GI, 4096)
        q = np.abs(Y[dt]) ** 2 / np.where(ok, g, 1)
        row.append(10 * np.log10(np.mean(q[on & ok]) / np.mean(q[~on & ok])))
    res.append(row)
res = np.array(res)
print(f'{fn}: {len(res)} PPDUs; contrast on/off per symbol (dB), median [min..max]:')
for n in range(nsym):
    print(f'  sym {n}: {np.median(res[:, n]):6.2f}  [{res[:, n].min():.2f} .. {res[:, n].max():.2f}]')
