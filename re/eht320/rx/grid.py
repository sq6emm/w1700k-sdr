import numpy as np, sys
sys.path.insert(0, '/work/ehtmodel')
import eht_sel as E
z = np.load(sys.argv[1])
b = E.band(E.EHTParams()); dt = b.data_tones + 2048
D = z['Dm'][:, dt]; var = z['var'][dt]
snr = np.abs(D) ** 2 / var
km = E.kmod(12)
for th in (30, 35, 40):
    sel = (snr >= 10 ** (th / 10))
    x = np.concatenate([D[sel].real, D[sel].imag])
    ss = np.linspace(0.8, 1.2, 801) * km
    met = [-np.mean(np.cos(np.pi * x / s)) for s in ss]
    i = int(np.argmax(met))
    s = ss[i]
    r = x / s
    e = r - (2 * np.round((r - 1) / 2) + 1)
    print(f'SNR>{th}dB tones: {sel.sum()} ({sel.mean():.2f})  best scale/kmod {s/km:.4f} grid metric {met[i]:.3f}  rms offset from odd grid {np.sqrt(np.mean(e**2)):.3f}  max |level| {np.abs(r).max():.1f}')
# histogram of levels on strong tones
sel = snr >= 10 ** 3.5
r = np.concatenate([D[sel].real, D[sel].imag]) / (s)
lv = (2 * np.round((r - 1) / 2) + 1).astype(int)
h = np.bincount(np.clip(lv + 65, 0, 130), minlength=131)
print('level histogram (-65..65 odd):', [int(h[i]) for i in range(0, 131, 2)])
print('fraction of tones with SNR>35dB', np.mean(snr >= 10**3.5), ' >30dB', np.mean(snr >= 1e3), ' median SNR dB', 10*np.log10(np.median(snr)))
