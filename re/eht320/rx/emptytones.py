import numpy as np, sys
sys.path.insert(0, '/work/ehtmodel')
import eht_sel as E
z = np.load(sys.argv[1])
b = E.band(E.EHTParams()); dt = b.data_tones
D = z['Dm'][:4, dt + 2048]
m = np.mean(np.abs(D.real), 0)
H = np.abs(z['H'][dt + 2048])
print('histogram of per-tone mean |Re D| (0..2 step .1):', np.histogram(m, bins=20, range=(0, 2))[0])
low = m < 0.5
print('low tones', low.sum(), 'of', len(dt))
k = dt[low]
print('low tone indices (first 120):', k[:120])
# relation with |H|
print('median |H| low vs all', np.median(H[low]), np.median(H))
# position within 80 MHz subblock
rel = ((dt + 2048) % 1024) - 512
print('rel pos hist of low tones (per 64-tone bins, -512..512):', np.histogram(rel[low], bins=16, range=(-512, 512))[0])
print('rel pos hist of all tones:', np.histogram(rel, bins=16, range=(-512, 512))[0])
