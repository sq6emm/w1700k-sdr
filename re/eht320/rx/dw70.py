import numpy as np, zlib
import eht_sel as E
from short2 import get
w = bytes.fromhex('efbffdf7df73f7ffdfffcdfffbeb776afffe7affff7eeffffffd7fffeff7ff3b'
                  'fffffe7befdefffeffffcdffff7ff7fbfffe9f3ffffefffdf7df9ff7deffdf3f')
b = E.bits_to_bytes(get('out/eq_cttxp_dw70_uc996_scr.npy', 1039)); host = bytes(np.load('vec/vec_cttxp_dw70_uc996.npz')['psdu_wo_fcs'])
mm = b[4:1000]; ok = np.array([x == y for x, y in zip(mm, host)])
m = bytearray(b[4:1004])
print('delim', b[:4].hex(), 'per-64B ok:', ' '.join(str(ok[i:i+64].sum()) for i in range(0, 996, 64)), 'FCS ok', zlib.crc32(bytes(m[:-4])).to_bytes(4, 'little') == bytes(m[-4:]))
print('head', mm[:64].hex(' '))
print('bitdiff first 64 vs 0x1fff read %.3f' % np.mean(E.bytes_to_bits(mm[:64]) != E.bytes_to_bits(w)))
s96 = E.bits_to_bytes(get('out/eq_cttxp_uc996_scr.npy', 1039))[4:324]
print('bitdiff 0-319 vs uc996 stale block %.3f' % np.mean(E.bytes_to_bits(mm[:320]) != E.bytes_to_bits(s96)))
