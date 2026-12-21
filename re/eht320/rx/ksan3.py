import numpy as np, sys, zlib
sys.path.insert(0, '/work/ehtmodel')
import eht_sel as E
scr = np.load(sys.argv[1]); cap = np.load(sys.argv[2])
mpdu_wo = bytes(cap['psdu_wo_fcs'])
mpdu = mpdu_wo + zlib.crc32(mpdu_wo).to_bytes(4, 'little')
ks = E.lfsr(E.state_from_keystream(scr[:11], 'eht11'), 'eht11', len(scr))
raw = scr ^ ks
exp = np.concatenate([np.zeros(16, np.uint8), E.bytes_to_bits(bytes([0xa1, 0x0f, 0, 0x4e]) + mpdu)])
e = raw[:len(exp)] ^ exp
for i in range(0, 640, 64):
    print('%4d' % i, ''.join(map(str, e[i:i+64])))
print('error rate by bit index (16+) in chunks of 1000:', [round(e[16+j:16+j+1000].mean(), 3) for j in range(0, 8000, 1000)])
