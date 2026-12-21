import numpy as np, zlib
import eht_sel as E
from short2 import get
b = E.bits_to_bytes(get('out/eq_cttxp_off512_uc996_scr.npy', 1039))
host = bytes(np.load('vec/vec_cttxp_off512_uc996.npz')['psdu_wo_fcs'])
mm = b[4:1000]; ok = np.array([x == y for x, y in zip(mm, host)])
print('delim', b[:4].hex(), 'header', mm[:12].hex(' '))
print('match per 64 B block:', ' '.join(str(ok[i:i+64].sum()) for i in range(0, 996, 64)))
bad = np.flatnonzero(~ok); print('mismatches:', len(bad), bad[:12], '...', bad[-6:])
m = bytearray(b[4:1004]); print('FCS valid:', zlib.crc32(bytes(m[:-4])).to_bytes(4, 'little') == bytes(m[-4:]), ' tail', b[1004:1012].hex(' '))
