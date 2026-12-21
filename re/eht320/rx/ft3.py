import numpy as np
import eht_sel as E
from short2 import get
u = get('out/eq_ft3_uc64_scr.npy', 121)
for f in ['out/eq_single_uc64_scr.npy', 'out/eq_len64_scr.npy', 'out/eq_zero_s5d_scr.npy']:
    print(f, 'bit diff %.3f' % np.mean(u != get(f, 121)))
# correlate with the PLE window read (96 bytes given), as dwords LE or BE, any byte offset, bitwise
w = bytes.fromhex('efbffdf7df73f7ffdfffcdfffbeb776afffe7affff7eeffffffd7fffeff7ff3b'
                  'fffffe7befdefffeffffcdffff7ff7fbfffe9f3ffffefffdf7df9ff7deffdf3f'
                  '008126c08346f0b6150a2841db62586bc845e46cecafe70fb08e05341bd3494b')
variants = {'asis': w, 'dwswap': b''.join(w[i:i+4][::-1] for i in range(0, len(w), 4))}
air = E.bits_to_bytes(u)
best = []
for name, v in variants.items():
    vb = E.bytes_to_bits(v)
    for order in ('lsb', 'msb'):
        vb = E.bytes_to_bits(v, order)
        for o in range(0, len(u) - 64):
            n = min(len(vb), len(u) - o)
            best.append((np.mean(vb[:n] != u[o:o + n]), name, order, o / 8))
best.sort()
print('best bitwise matches of the window read vs on-air bits (frac diff, variant, bit order, byte offset):', best[:4])
print('ones density: on air %.2f, window first 64 B %.2f, last 32 B %.2f' % (u.mean(), E.bytes_to_bits(w[:64]).mean(), E.bytes_to_bits(w[64:]).mean()))
