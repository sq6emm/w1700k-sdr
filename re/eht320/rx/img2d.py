"""img2d.py [--ref vec/X.npz:NSYM] [--bins 128] [--out plots/paint_2d.png] CAP0.npz CAP1.npz ...
2-D painted picture: one capture per column (column order = argument order), each holding several PPDUs of
that column's 1-symbol body (2x EHT-LTF, GI 0.8).  Column value per tone = median over PPDUs of
|Y_data|^2 / |H_LTF|^2, divided by the per-tone data/LTF gain of an unpainted reference capture (REF), NOT
normalised per column (so all-off / all-on columns keep their level).  Binned to --bins frequency bins
(median of dB).  Target shown alongside from out/col_img.npy (written by model/colgen.py).
Example:  ./run.sh img2d.py $(ls vec/vec_col_*.npz | sort)"""
import sys, os, argparse, numpy as np
import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
import rxlib as R, ppdu as P, eht_sel as E
ap = argparse.ArgumentParser(); ap.add_argument('caps', nargs='+')
ap.add_argument('--ref', default='vec/vec_mcs13_9790_s5d.npz:2'); ap.add_argument('--bins', type=int, default=128)
ap.add_argument('--out', default='plots/paint_2d.png'); ap.add_argument('--target', default='out/col_img.npy')
ap.add_argument('--min_snr', type=float, default=25)
a = ap.parse_args()
US, GI = R.US, 256
p = E.EHTParams(mcs=0, gi_us=0.8); b = E.band(p); dt = b.data_tones + 2048; f = b.data_tones * 0.078125

def per_tone(fn, nsym=1, all_syms=False):
    d, snaps = R.load(fn); Q = []
    for si, t0, snr in P.good_ppdus(snaps, a.min_snr):
        x = snaps[si]; t_ltf = t0 + 44 * US; t_d = t_ltf + 256 + 2048
        if t_d + nsym * (GI + 4096) + 64 > len(x): continue
        Y2 = R.eht_sym(x, t_ltf, 256, 2048)
        G = np.zeros(4096); G[0::2] = np.abs(Y2) ** 2 * 2; G[1:-1:2] = 0.5 * (G[0:-2:2] + G[2::2])
        g = G[dt]
        for n in range(nsym if all_syms else 1):
            Y = R.eht_sym(x, t_d + n * (GI + 4096), GI, 4096)
            Q.append(np.abs(Y[dt]) ** 2 / np.where(g > 0, g, np.inf))
    return (np.median(np.array(Q), 0) if Q else np.full(len(dt), np.nan)), len(Q)

rf, rn = a.ref.split(':')
ref, _ = per_tone(rf, int(rn), all_syms=True); ref = np.maximum(ref, 1e-6)
edges = np.linspace(-160, 160, a.bins + 1); bi = np.clip(np.digitize(f, edges) - 1, 0, a.bins - 1)
img = np.full((a.bins, len(a.caps)), np.nan)
for c, fn in enumerate(a.caps):
    q, n = per_tone(fn)
    db = 10 * np.log10(np.maximum(q / ref, 1e-4))
    for k in range(a.bins):
        sel = bi == k
        if sel.any(): img[k, c] = np.nanmedian(db[sel])
    print(f'col {c:2d} {fn}: {n} PPDUs, median {np.nanmedian(db):.1f} dB')
img -= np.nanmedian(img)
fig, axs = plt.subplots(1, 2, figsize=(15, 5.5), gridspec_kw=dict(width_ratios=[1, 1]))
ext = [-0.5, len(a.caps) - 0.5, -160, 160]
lo, hi = np.nanpercentile(img, 2), np.nanpercentile(img, 98)
im = axs[0].imshow(img, origin='lower', aspect='auto', extent=ext, cmap='inferno', vmin=lo, vmax=hi, interpolation='nearest')
fig.colorbar(im, ax=axs[0], label='dB (median = 0)')
axs[0].set_title(f'captured: per-tone median power of the painted symbol, {a.bins} bins')
axs[0].set_xlabel('column (capture index)'); axs[0].set_ylabel('frequency offset from 5760 MHz (MHz)')
if os.path.exists(a.target):
    T = np.load(a.target)
    axs[1].imshow(T, origin='upper', aspect='auto', extent=[-0.5, T.shape[1] - 0.5, -160, 160], cmap='inferno', interpolation='nearest')
    axs[1].set_title('target (mask)'); axs[1].set_xlabel('column'); axs[1].set_ylabel('MHz')
fig.suptitle('MT7996 EHT-320 payload painting, 2-D (one MCS10 1-symbol body per column)')
fig.tight_layout(); os.makedirs(os.path.dirname(a.out) or '.', exist_ok=True); fig.savefig(a.out, dpi=130)
print('saved', a.out)
