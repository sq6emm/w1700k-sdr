import numpy as np, sys
sys.path.insert(0, '/work/ehtmodel')
import eht_sel as E
from delim import crc8, bits_lsb
for f in sys.argv[1:]:
    scr = np.load(f)
    ks = E.lfsr(E.state_from_keystream(scr[:11], 'eht11'), 'eht11', len(scr))
    raw = scr ^ ks
    hits = []
    for o in range(16, len(raw) - 32):
        by = E.bits_to_bytes(raw[o:o + 32])
        if by[3] == 0x4e and crc8(bits_lsb(by[:2]), 0xff, 0xff, True) == by[2]:
            v = int.from_bytes(by[:2], 'little')
            hits.append(((o - 16) / 8, by.hex(), v & 1, v >> 2))
    print(f, 'valid delimiters at PSDU byte offsets:', hits)
