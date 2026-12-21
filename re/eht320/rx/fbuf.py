import numpy as np, zlib
import eht_sel as E
from short2 import get
for t, n, L in [('uc996', 996, 1039), ('uc1500', 1500, 1529)]:
    b = E.bits_to_bytes(get(f'out/eq_fbuf_{t}_scr.npy', L)); host = bytes(np.load(f'vec/vec_fbuf_{t}.npz')['psdu_wo_fcs'])
    mm = b[4:4 + n]; ok = np.array([x == y for x, y in zip(mm, host)]); m = bytearray(b[4:4 + n + 4])
    print(t, 'delim', b[:4].hex(), 'bad idx', np.flatnonzero(~ok)[:20], 'n_bad', (~ok).sum(), 'FCS ok', zlib.crc32(bytes(m[:-4])).to_bytes(4, 'little') == bytes(m[-4:]), 'tail', b[4+n+4:4+n+12].hex(' '))
    print('  head', mm[:28].hex(' '))
