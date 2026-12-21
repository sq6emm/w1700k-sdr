import numpy as np, sys
sys.path.insert(0, '/work/ehtmodel')
import eht_sel as E
from gf2 import bm
scr = np.load(sys.argv[1]); cap = np.load(sys.argv[2])
m = bytes(cap['psdu_wo_fcs'])
# A1..A3 only (18 bytes, offsets 4..21 in MPDU): independent of FC/duration guesses
tgt = m[4:22]
res = []
for order in ('lsb', 'msb'):
    e = E.bytes_to_bits(tgt, order)
    for off in range(0, len(scr) - len(e)):
        L = bm(scr[off:off+len(e)] ^ e)[0]
        if L < 40: res.append((L, order, off, (off - 16) / 8 - 4))
res.sort()
print(res[:10])
