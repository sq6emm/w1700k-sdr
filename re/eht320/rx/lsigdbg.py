import numpy as np, sys
from ppdu import *
from sigdec import LSIG_T
d, snaps = load(sys.argv[1])
si, t0, L, sc = [p for p in find_ppdus(snaps) if p[3] > 0.4][0]
x = snaps[si]
H, m, nv = lchan(x, t0)
for s in range(6):
    Y = pre_sym(x, t0, s)
    rows = []
    for i in range(16):
        c = -480 + 64 * i + 512
        e = Y[c + LSIG_T] / H[c + LSIG_T] * GAMMA320[i]
        rows.append(e)
    rows = np.array(rows)
    ref = rows[5]
    agree = [np.mean(np.sign(r.real) == np.sign(ref.real)) for r in rows]
    print('sym', s, 'frac |Re|>|Im| per subch', np.round([np.mean(np.abs(r.real) > np.abs(r.imag)) for r in rows], 2))
    print('    sign agreement with subch 5:', np.round(agree, 2))
