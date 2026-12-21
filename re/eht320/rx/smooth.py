import numpy as np, sys
z = np.load(sys.argv[1]); H = z['H'].mean(0)
k = np.flatnonzero(H != 0)
d = np.abs(H[k[1:]] - H[k[:-1]]) / np.abs(H[k[1:]] + H[k[:-1]]) * 2
adj = np.diff(k) <= 2
print('relative step |dH|/|H| median %.3f, frac > 1: %.4f' % (np.median(d[adj]), np.mean(d[adj] > 1)))
