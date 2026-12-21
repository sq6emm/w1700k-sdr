import numpy as np
import eht_sel as E
from short2 import get
b = E.bits_to_bytes(get('out/eq_cttxp_uc1500_scr.npy', 1529)); host = bytes(np.load('vec/vec_cttxp_uc1500.npz')['psdu_wo_fcs'])
mm = b[4:1504]; ok = np.array([x == y for x, y in zip(mm, host)])
print('uc1500 bad indices < 512:', np.flatnonzero(~ok[:512]))
print('uc1500 bad indices > 831:', np.flatnonzero(~ok[832:]) + 832)
print('on air 0..64 :', mm[:64].hex(' ')); print('host   0..64 :', host[:64].hex(' '))
print('on air 440..520:', mm[440:520].hex(' ')); print('host   440..520:', host[440:520].hex(' '))
s96 = E.bits_to_bytes(get('out/eq_cttxp_uc996_scr.npy', 1039))[4:324]
print('uc1500 bad block 512-831 vs uc996 bad block 0-319: bit diff %.3f' % np.mean(E.bytes_to_bits(mm[512:832]) != E.bytes_to_bits(s96)))
print('  on air 512..560:', mm[512:560].hex(' '))
