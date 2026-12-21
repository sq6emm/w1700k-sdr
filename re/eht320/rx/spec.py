import numpy as np, sys
z = np.load(sys.argv[1])
Dm = z['Dm']; H = z['H']; YL = z['YLm']
# raw averaged data power = |D H|^2
P = 10*np.log10(np.mean(np.abs(Dm * H)**2, 0) + 1e-12)
PL = 10*np.log10(np.abs(np.nan_to_num(YL))**2 + 1e-12)
def show(a, b):
    print('tones', a, b)
    print(' data', ' '.join('%3.0f' % v for v in P[a+2048:b+2048]))
    print(' ltf ', ' '.join('%3.0f' % v for v in PL[a+2048:b+2048]))
for a, b in [(-1545, -1526), (-1030, -1010), (-20, 8), (495, 530), (2020, 2048)]:
    show(a, b)
