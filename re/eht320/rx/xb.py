import numpy as np, sys
sys.path.insert(0, '/work/ehtmodel')
import eht_sel as E
a = np.load('out/eq_mcs0gi08_996_scr.npy'); b = np.load('out/eq_mcs0_996_scr.npy')
x = E.bits_to_bytes((a ^ b)[16:16 + 8*1039])
for o in range(0, 128, 32): print('%4d' % o, x[o:o+32].hex(' '))
print('tail', x[-48:].hex(' '))
