import numpy as np, sys
sys.path.insert(0, '/work/ehtmodel')
import eht_sel as E
z = np.load(sys.argv[1])
p = E.EHTParams(mcs=0, gi_us=0.8, gamma_on_data=False)
b = E.band(p); dt = b.data_tones + 2048
slot, bitpos = E.symbol_layout(p)
D = z['Dm'][:, dt]
H = np.abs(z['H'][dt])
strong = H > np.percentile(H, 50)
n = 4
j = np.arange(len(slot))
for lo, hi in ((0, 984), (984, 3920)):
    tones = slot[lo:hi]
    s = strong[tones]
    print(f'last symbol, coded bits {lo}..{hi}: mean |D| on strong tones {np.mean(np.abs(D[n, tones][s])):.3f}, mean |Re D| {np.mean(np.abs(D[n, tones][s].real)):.3f}')
print('symbol 0 mean |D| strong', np.mean(np.abs(D[0][strong])))
