import numpy as np, sys
sys.path.insert(0, '/work/ehtmodel')
import eht_sel as E
a = np.load('out/eq_mcs0gi08_996_scr.npy'); b = np.load('out/eq_mcs0_996_scr.npy')
x = a ^ b
p = E.EHTParams(mcs=0, gamma_on_data=False); pl = E.plan(1039, p); mp = E.ldpc_maps(pl, p)
for i in range(pl['ncw']):
    s = mp['info_cw'] == i
    xi = x[s]
    print('cw', i, 'info bits', s.sum(), 'diff', xi.sum(), ' density per 81-bit block:', [int(v) for v in np.add.reduceat(xi, np.arange(0, len(xi), 81))])
