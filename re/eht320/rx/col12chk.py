import numpy as np, sys
sys.argv = ['img2d.py', 'x']
import rxlib as R, ppdu as P, eht_sel as E
US, GI = R.US, 256
p = E.EHTParams(mcs=0, gi_us=0.8); b = E.band(p); dt = b.data_tones + 2048
def per_tone(fn, nsym=1, all_syms=False):
    d, snaps = R.load(fn); Q = []; L = []
    for si, t0, snr in P.good_ppdus(snaps, 25):
        x = snaps[si]; t_ltf = t0 + 44 * US; t_d = t_ltf + 256 + 2048
        if t_d + nsym * (GI + 4096) + 64 > len(x): continue
        Y2 = R.eht_sym(x, t_ltf, 256, 2048)
        G = np.zeros(4096); G[0::2] = np.abs(Y2) ** 2 * 2; G[1:-1:2] = 0.5 * (G[0:-2:2] + G[2::2])
        g = G[dt]
        for n in range(nsym if all_syms else 1):
            Y = R.eht_sym(x, t_d + n * (GI + 4096), GI, 4096)
            Q.append(np.abs(Y[dt]) ** 2 / np.where(g > 0, g, np.inf))
        L.append(len(x[t0:]) and (t0, si))
    return np.median(np.array(Q), 0), len(Q)
ref, _ = per_tone('vec/vec_mcs13_9790_s5d.npz', 2, True); ref = np.maximum(ref, 1e-6)
masks = [np.load(f'out/col_{i:02d}_mask.npy') for i in range(15)]
seq = [int(l.split()[1][4:6]) for l in open('out/col_seq.txt') if not l.startswith('#')]
for c in [17, 18, 19, 23, 24, 28, 30, 34, 12, 0]:
    q, n = per_tone(f'vec/vec_col_{c:02d}.npz'); db = 10 * np.log10(np.maximum(q / ref, 1e-4))
    cor = [np.corrcoef(db, m.astype(float))[0, 1] if m.std() > 0 else np.nan for m in masks]
    best = int(np.nanargmax(cor))
    print(f'col {c:2d} (body {seq[c]:2d}): {n} PPDUs  median {np.median(db):6.1f} dB  p10/p90 {np.percentile(db,10):6.1f}/{np.percentile(db,90):5.1f}  best mask col_{best:02d} r={cor[best]:.2f}  r(own)={cor[seq[c]]:.2f}')
print('--- 20 MHz-binned dB profile (low->high freq) and time-domain stats of the data symbol')
f = b.data_tones * 0.078125
for c in [18, 19, 12, 17]:
    q, n = per_tone(f'vec/vec_col_{c:02d}.npz'); db = 10 * np.log10(np.maximum(q / ref, 1e-4))
    prof = [np.median(db[(f >= lo) & (f < lo + 20)]) for lo in range(-160, 160, 20)]
    d, snaps = R.load(f'vec/vec_col_{c:02d}.npz'); pk, rm, rl = [], [], []
    for si, t0, snr in P.good_ppdus(snaps, 25)[:8]:
        x = snaps[si]; s = x[t0 + int(51.2 * US) + 256: t0 + int(51.2 * US) + 256 + 4096]; l = x[t0 + 8 * US: t0 + 16 * US]
        pk.append(np.abs(s).max()); rm.append(np.sqrt(np.mean(np.abs(s) ** 2))); rl.append(np.sqrt(np.mean(np.abs(l) ** 2)))
    print(f'col {c}: ' + ' '.join('%5.1f' % v for v in prof) + f' | data rms/L-LTF rms {np.median(np.array(rm)/np.array(rl)):.2f}  PAPR {20*np.log10(np.median(np.array(pk)/np.array(rm))):.1f} dB')
