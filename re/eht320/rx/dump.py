import numpy as np, sys
sys.path.insert(0, '/work/ehtmodel')
import eht_sel as E
scr = np.load(sys.argv[1])
ks = E.lfsr(E.state_from_keystream(scr[:11], 'eht11'), 'eht11', len(scr))
raw = scr ^ ks
by = E.bits_to_bytes(raw[16:16 + (len(raw) - 16) // 8 * 8])
for o in range(0, len(by), 32): print('%04d' % o, by[o:o+32].hex(' '))
