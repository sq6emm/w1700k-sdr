import numpy as np, zlib
import eht_sel as E
from short2 import get
w = bytes.fromhex('efbffdf7df73f7ffdfffcdfffbeb776afffe7affff7eeffffffd7fffeff7ff3b'
                  'fffffe7befdefffeffffcdffff7ff7fbfffe9f3ffffefffdf7df9ff7deffdf3f')
heads = {}
for t, n, L in [('uc300', 300, 366), ('uc600', 600, 611), ('uc996', 996, 1039), ('off512_uc996', 996, 1039), ('uc1500', 1500, 1529)]:
    b = E.bits_to_bytes(get(f'out/eq_cttxp_{t}_scr.npy', L))
    host = bytes(np.load(f'vec/vec_cttxp_{t}.npz')['psdu_wo_fcs'])
    mm = b[4:4 + n]; ok = np.array([x == y for x, y in zip(mm, host)])
    bad = np.flatnonzero(~ok)
    # wrong range = from 0 to last index of a dense bad region (ignore isolated bit errors)
    dense = [i for i in bad if (~ok[max(0, i - 8):i + 8]).sum() > 4]
    m = bytearray(b[4:4 + n + 4])
    print(f'{t:13s} delim {b[:4].hex()} n_bad {len(bad):4d} dense bad range {dense[0] if dense else None}-{dense[-1] if dense else None}  per-64B ok:', ' '.join(str(ok[i:i+64].sum()) for i in range(0, n, 64)), ' FCS ok', zlib.crc32(bytes(m[:-4])).to_bytes(4, 'little') == bytes(m[-4:]))
    heads[t] = mm[:64]
    print('   head', mm[:32].hex(), ' bitdiff vs 0x1fff read %.3f' % np.mean(E.bytes_to_bits(mm[:64]) != E.bytes_to_bits(w)))
