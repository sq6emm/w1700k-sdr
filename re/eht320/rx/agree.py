import numpy as np, sys
sys.path.insert(0, '/work/ehtmodel')
import eht_sel as E
scr = np.load(sys.argv[1]); cap = np.load(sys.argv[2])
ks = E.lfsr(E.state_from_keystream(scr[:11], 'eht11'), 'eht11', len(scr))
raw = scr ^ ks
body = bytes(cap['psdu_wo_fcs'])[26:]
res = []
for order in ('lsb', 'msb'):
    e = E.bytes_to_bits(body, order)
    for st in range(0, 2000):
        n = min(len(e), len(raw) - st)
        a = np.mean(raw[st:st+n] == e[:n])
        res.append((abs(a - 0.5), a, order, st, (st - 16) / 8))
res.sort(reverse=True)
print(res[:5])
# also agreement against keystream-free (scr itself)
