import numpy as np
import eht_sel as E
from short2 import get
a = E.bits_to_bytes(get('out/eq_fbuf_uc996_scr.npy', 1039))[4:1000]
c = E.bits_to_bytes(get('out/eq_fbuf_uc1500_scr.npy', 1529))[4:1504]
host = bytes(np.load('vec/vec_fbuf_uc996.npz')['psdu_wo_fcs'])
print('ones density', np.mean(E.bytes_to_bits(a)), np.mean(E.bytes_to_bits(c)))
print('uc996 vs uc1500 first 996 B bit diff %.3f' % np.mean(E.bytes_to_bits(a) != E.bytes_to_bits(c[:996])))
for name, h in [('host', host), ('dwswap', b''.join(host[i:i+4][::-1] for i in range(0, len(host) - 3, 4))), ('bitrev', bytes(int('{:08b}'.format(x)[::-1], 2) for x in host))]:
    hits = [k for k in range(0, len(h) - 8, 8) if a.find(h[k:k+8]) >= 0 or c.find(h[k:k+8]) >= 0]
    print(name, '8-byte chunks found anywhere:', len(hits))
s96 = E.bits_to_bytes(get('out/eq_cttxp_uc996_scr.npy', 1039))[4:324]
print('vs 0x1fff stale %.3f' % np.mean(E.bytes_to_bits(a[:320]) != E.bytes_to_bits(s96)))
print('byte histogram top:', np.bincount(np.frombuffer(a, np.uint8), minlength=256).argsort()[::-1][:6])
