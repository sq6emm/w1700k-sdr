import numpy as np
from short2 import get
for t, L in [('cttxp_uc64', 121), ('cttxp_uc996', 1039)]:
    u = get(f'out/eq_{t}_scr.npy', L)
    for f, n in [('out/eq_ft3_uc64_scr.npy', 121), ('out/eq_zero_s5d_scr.npy', 1039), ('out/eq_mcs0gi08_996_scr.npy', 1039)]:
        m = min(L, n) * 8
        print(t, 'vs', f, 'bit diff %.3f' % np.mean(u[:m] != get(f, n)[:m]))
