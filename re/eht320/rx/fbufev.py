import numpy as np, zlib
import eht_sel as E
from short2 import get
for t, n, L in [('uc996', 996, 1039)]:
    b = E.bits_to_bytes(get(f'out/eq_fbufev_{t}_scr.npy', L)); host = bytes(np.load(f'vec/vec_fbufev_{t}.npz')['psdu_wo_fcs'])
    mm = b[4:4 + n]; ok = np.array([x == y for x, y in zip(mm, host)]); m = bytearray(b[4:4 + n + 4])
    print(t, 'delim', b[:4].hex(), 'bad idx', np.flatnonzero(~ok)[:20], 'n_bad', (~ok).sum(), 'FCS ok', zlib.crc32(bytes(m[:-4])).to_bytes(4, 'little') == bytes(m[-4:]), 'tail', b[4+n+4:4+n+12].hex(' '))
    print('  head', mm[:28].hex(' '))
    print('  per-64B ok:', ' '.join(str(ok[i:i+64].sum()) for i in range(0, n, 64)))
    old = E.bits_to_bytes(get('out/eq_fbuf_uc996_scr.npy', 1039))[4:1000]
    print('  bit diff vs fbuf_uc996 %.3f' % np.mean(E.bytes_to_bits(mm) != E.bytes_to_bits(old)))
