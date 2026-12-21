import numpy as np, sys, zlib
sys.path.insert(0, '/work/ehtmodel')
import eht_sel as E
from gf2 import bm
scr = np.load(sys.argv[1]); cap = np.load(sys.argv[2]); fc1 = int(sys.argv[3], 0) if len(sys.argv) > 3 else 0x08
m = bytearray(cap['psdu_wo_fcs']); m[1] = fc1
mp = bytes(m) + zlib.crc32(bytes(m)).to_bytes(4, 'little')
ksm = E.lfsr(E.state_from_keystream(scr[:11], 'eht11'), 'eht11', len(scr))
p = E.bytes_to_bits(mp)
off = 48
kst = scr[off:off + len(p)] ^ p
d = kst ^ ksm[off:off + len(p)]
print('ks_true vs LFSR(0x5df) disagreement by 64-bit window:')
print(' '.join(str(int(v)) for v in np.add.reduceat(d, np.arange(0, len(d), 64))[:60]))
print('BM of ks_true over windows:', [bm(kst[a:a+200])[0] for a in (0, 32, 208, 400, 1000, 3000)])
print('first 128 ks_true bits from bit 48:', ''.join(map(str, kst[:128])))
print('first 128 LFSR    bits from bit 48:', ''.join(map(str, ksm[off:off+128])))
