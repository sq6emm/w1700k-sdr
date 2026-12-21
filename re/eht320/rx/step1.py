import numpy as np, sys
from rxlib import *
fn = sys.argv[1]
d, snaps = load(fn)
pp = find_ppdus(snaps)
print(fn, 'snaps', len(snaps), 'ppdus', len(pp))
for si, t0, L, sc in pp:
    x = snaps[si]
    H, m, nv = lchan(x, t0)
    snr = 10*np.log10(np.mean(np.abs(H[m])**2)/nv)
    print(f' snap {si} t0 {t0:7d} ({t0/US:8.2f}us) burst {L}us score {sc:.2f} LLTF snr {snr:.1f} dB')
