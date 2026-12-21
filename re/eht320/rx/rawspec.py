import numpy as np, sys
from ppdu import *
R = extract(sys.argv[1])
Y = R['Y_data']
P = 10*np.log10(np.mean(np.abs(Y)**2, axis=(0,1)) + 1e-12)
YL = np.nan_to_num(R['Y_ltf'])
PL = 10*np.log10(np.mean(np.abs(YL)**2, 0) + 1e-12)
for a, b in [(-1545, -1526), (-1030, -1010), (-20, 8), (495, 530), (2020, 2048)]:
    print('tones', a, b)
    print(' data', ' '.join('%3.0f' % v for v in P[a+2048:b+2048]))
    print(' ltf ', ' '.join('%3.0f' % v for v in PL[a+2048:b+2048]))
