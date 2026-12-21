import numpy as np, zlib
import eht_sel as E
from short2 import get
from delim import crc8, bits_lsb
print('pad delimiter 00 00 crc:', hex(crc8(bits_lsb(b'\x00\x00'), 0xff, 0xff, True)))
a = E.bits_to_bytes(get('out/eq_cttxp_uc64_scr.npy', 121))
m = a[4:72]
print('uc64 FCS over on-air MPDU (Retry set) valid:', zlib.crc32(m[:-4]).to_bytes(4, 'little') == m[-4:])
b = E.bits_to_bytes(get('out/eq_cttxp_uc996_scr.npy', 1039))
host = bytes(np.load('vec/vec_cttxp_uc996.npz')['psdu_wo_fcs'])
mm = b[4:1000]
ok = np.array([x == y for x, y in zip(mm, host)])
print('uc996 match per 64 B block:', ''.join('%d ' % ok[i:i+64].sum() for i in range(0, 996, 64)))
w = bytes.fromhex('efbffdf7df73f7ffdfffcdfffbeb776afffe7affff7eeffffffd7fffeff7ff3b')
print('uc996 on-air first 32 vs 0x1fff window read: equal bytes', sum(x == y for x, y in zip(b[4:36], w)), ' bit diff %.3f' % np.mean(E.bytes_to_bits(b[4:36]) != E.bytes_to_bits(w)))
print('uc996 mismatch indices (first 30):', np.flatnonzero(~ok)[:30])
good = np.flatnonzero(ok)
run = [i for i in range(len(ok) - 16) if ok[i:i + 16].all()]
print('uc996: first index of a 16-byte matching run:', run[0], ' last mismatches:', np.flatnonzero(~ok)[-8:])
print('MPDU bytes', run[0] - 8, '..', run[0] + 8, 'on air', mm[run[0]-8:run[0]+8].hex(' '), ' host', host[run[0]-8:run[0]+8].hex(' '))
print('uc996 delimiter + FCS area:', b[:4].hex(), b[1000:1008].hex(' '))
