import numpy as np, sys
sys.path.insert(0, '/work/ehtmodel')
import eht_sel as E
z = np.load(sys.argv[1])
b = E.band(E.EHTParams()); dt = b.data_tones + 2048
D = z['Dm'][:, dt]
H = np.abs(z['H'][dt])
even = dt % 2 == 0
for par, nm in ((even, 'even'), (~even, 'odd')):
    for q in (0, 50, 80, 95):
        sel = par & (H >= np.percentile(H, q))
        d = D[:, sel]
        a = np.mean(np.abs(d.real))
        err = d - a * np.sign(d.real)
        print(f'{nm} |H|>p{q}: EVM {10*np.log10(np.mean(np.abs(err)**2)/a**2):.1f} dB  (Re-part {10*np.log10(np.mean(err.real**2)/a**2):.1f}, Im-part {10*np.log10(np.mean(err.imag**2)/a**2):.1f})')
