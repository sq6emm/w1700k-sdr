import numpy as np
from short2 import get
u = get('out/eq_single_uc64_scr.npy', 121)
for f in ['out/eq_len64_scr.npy', 'out/eq_mcs0gi08_996_scr.npy', 'out/eq_zero_s5d_scr.npy']:
    print(f, 'bit diff %.3f' % np.mean(u != get(f, 121)))
print('random-data expectation 0.5')
