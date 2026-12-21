import numpy as np, sys
from gf2 import bm
s = np.load(sys.argv[1])
st = 16 + 32 + 26*8 + 8
for lag in (2048, 2047, 2049, 4096, 1024, 256*8*2):
    z = s[st:st+1200] ^ s[st+lag:st+lag+1200]
    print('lag', lag, 'BM', bm(z)[0], 'density', z.mean().round(3))
