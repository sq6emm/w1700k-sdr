import numpy as np, sys, zlib
sys.path.insert(0, '/work/ehtmodel')
import eht_sel as E
scr = np.load(sys.argv[1]); cap = np.load(sys.argv[2])
mpdu_wo = bytes(cap['psdu_wo_fcs'])
for order in ('lsb','msb'):
  for dl in (4, 0, 8):
    off = 16 + 8*dl + 26*8
    exp = E.bytes_to_bits(mpdu_wo[26:], order)
    ks = scr[off:off+len(exp)] ^ exp
    n = len(ks)
    lags = [(l, np.mean(ks[:n-l] == ks[l:])) for l in range(1, 4200)]
    lags.sort(key=lambda t: -abs(t[1]-0.5))
    print(order, dl, 'top lags', [(l, round(v, 3)) for l, v in lags[:6]])
    print('   ks ones frac', ks.mean())
