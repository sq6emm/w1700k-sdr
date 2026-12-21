import numpy as np, sys
sys.path.insert(0, '/work/ehtmodel')
import eht_sel as E
a = np.load('out/eq_mcs0gi08_996_scr.npy'); b = np.load('out/eq_mcs0_996_scr.npy')
x = a ^ b
print('len', len(a), 'diff bits', x.sum())
nz = np.flatnonzero(x)
print('diff positions', nz[:80])
print('as PSDU byte offsets ((pos-16)/8):', sorted(set(((nz - 16) // 8).tolist()))[:60])
from gf2 import bm
for st in (200, 400, 1000):
    L, taps = bm(x[st:st+1500])
    print('BM of diff from', st, 'L', L, 'taps', taps[:20])
