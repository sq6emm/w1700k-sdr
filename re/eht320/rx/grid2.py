import numpy as np, sys
sys.path.insert(0, '/work/ehtmodel')
import eht_sel as E
z = np.load(sys.argv[1])
b = E.band(E.EHTParams()); dt = b.data_tones + 2048
D = z['Dm'][:, dt]; var = z['var'][dt]
snr = np.abs(D) ** 2 / var
km = E.kmod(12)
H = np.abs(z['H'][dt])
even = (dt % 2 == 0)
for par, nm in ((even, 'even'), (~even, 'odd')):
    for q in (50, 80, 95):
        sel = par[None, :] & (H >= np.percentile(H, q))[None, :]
        x = np.concatenate([D[sel].real, D[sel].imag])
        ss = np.linspace(0.8, 1.25, 901) * km
        met = [-np.mean(np.cos(np.pi * x / s)) for s in ss]
        i = int(np.argmax(met)); s = ss[i]
        r = x / s; e = r - (2 * np.round((r - 1) / 2) + 1)
        print(f'{nm} tones, |H| above p{q}: n={sel.sum()} scale/kmod {s/km:.4f} grid metric {met[i]:.3f} rms off-grid {np.sqrt(np.mean(e**2)):.3f}')
