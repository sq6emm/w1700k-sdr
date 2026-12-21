import numpy as np, sys
sys.path.insert(0, '/work/ehtmodel')
import eht_sel as E
scr = np.load(sys.argv[1])
ks = E.lfsr(E.state_from_keystream(scr[:11], 'eht11'), 'eht11', len(scr))
raw = (scr ^ ks).astype(int)
n = len(raw)
r = [(np.mean(raw[:n-l] == raw[l:]), l) for l in range(1, 4500)]
r.sort(reverse=True)
print('top agreement lags', [(round(a, 3), l) for a, l in r[:10]])
print('lag 2048: %.3f, 8: %.3f, 16: %.3f, 2047: %.3f' % tuple(np.mean(raw[:n-l] == raw[l:]) for l in (2048, 8, 16, 2047)))
