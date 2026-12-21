import numpy as np, sys
from ppdu import *
from sigdec import USIG_T
d, snaps = load(sys.argv[1])
si, t0, L, sc = [p for p in find_ppdus(snaps) if p[3] > 0.4][0]
x = snaps[si]
H, m, nv = lchan(x, t0)
for i in range(16):
    c = -480 + 64 * i + 512
    H[c - 28:c - 26] = H[c - 26]; H[c + 27:c + 29] = H[c + 26]
for s in (2, 3, 4, 5):
    rows = []
    for i in range(16):
        c = -480 + 64 * i + 512
        rows.append(Y := pre_sym(x, t0, s)[c + USIG_T] / H[c + USIG_T] * GAMMA320[i])
    rows = np.array(rows)
    th = np.angle(np.sum(rows ** 2)) / 2; rows *= np.exp(-1j * th)
    S = np.sign(rows.real)
    A = (S @ S.T) / S.shape[1]
    print('sym', s, 'pairwise sign correlation (rows=subch 0..15):')
    for i in range(16): print('   ', ' '.join('%+.1f' % v for v in A[i]))
