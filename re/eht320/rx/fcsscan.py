import numpy as np, sys, zlib
import eht_sel as E
for f in sys.argv[1:]:
    scr = np.load(f)
    ks = E.lfsr(E.state_from_keystream(scr[:11], 'eht11'), 'eht11', len(scr))
    raw = scr ^ ks
    by = E.bits_to_bytes(raw[16:16 + 8 * 1039])
    hits = []
    for start in range(0, 40):
        for L in range(8, 1039 - start + 1):
            m = by[start:start + L]
            if zlib.crc32(m[:-4]).to_bytes(4, 'little') == m[-4:]:
                hits.append((start, L))
    print(f, 'valid CRC-32 FCS found at (start, MPDU length incl FCS):', hits)
