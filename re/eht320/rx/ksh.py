import numpy as np, sys, zlib
sys.path.insert(0, '/work/ehtmodel')
import eht_sel as E
from gf2 import bm
scr = np.load(sys.argv[1]); cap = np.load(sys.argv[2])
m = bytes(cap['psdu_wo_fcs'])
for fc1 in (0x00, 0x08):
  for order in ('lsb','msb'):
    hdr = bytes([0x88, fc1]) + m[2:]
    e = E.bytes_to_bits(hdr[:40], order)
    ks = scr[48:48+len(e)] ^ e
    print(fc1, order, 'BM of ks over FC..: ', [bm(ks[a:a+64])[0] for a in (0, 16, 32, 80, 160, 240)])
