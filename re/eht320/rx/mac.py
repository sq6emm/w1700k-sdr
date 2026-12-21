import numpy as np, zlib
import eht_sel as E
def dec(tag):
    scr = np.load('out/eq_mcs0gi08_996_scr.npy' if tag == '996' else f'out/eq_{tag}_scr.npy')
    st = E.state_from_keystream(scr[:11], 'eht11')
    ks = E.lfsr(st, 'eht11', len(scr))
    return st, E.bits_to_bytes((scr ^ ks)[16:16 + 8 * 1039])
R = {}
for t, seed in [('996', 0x5d), ('zero_s5d', 0x5d), ('ff_s5d', 0x5d), ('cnt_s2a', 0x2a), ('cnt_s7f', 0x7f)]:
    st, by = dec(t); R[t] = by
    print(f'{t:9s} state 0x{st:03x} seed7_to_state 0x{E.seed7_to_state(seed):03x}  delim {by[:4].hex()}  len field {int.from_bytes(by[:2],"little")>>2}  eof {by[0]&1}')
    print('          ', by[4:40].hex(' '))
    print('      tail', by[-40:].hex(' '))
x = bytes(a ^ b for a, b in zip(R['zero_s5d'], R['ff_s5d']))
print('zero^ff from byte 30:', x[30:70].hex(' '), '... distinct values', sorted(set(x[30:1000]))[:10])
open('out/onair_session2.bin', 'wb').write(R['zero_s5d']); open('out/onair_session1_cnt.bin', 'wb').write(R['996'])
