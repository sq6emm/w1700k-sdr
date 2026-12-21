import numpy as np, sys
from ppdu import *
fn = sys.argv[1]
d, snaps = load(fn)
for si, t0, snr in good_ppdus(snaps):
    x = snaps[si][t0-4*US:t0+150*US]
    p=(np.abs(x)**2).reshape(-1,US//2).mean(1)
    print(si, t0, ' '.join(f'{v*1e3:.0f}' for v in p[::1][:310]))
