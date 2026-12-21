import numpy as np, sys
sys.path.insert(0, '/work/ehtmodel')
import eht_sel as E
from gf2 import bm
from delim import crc8, bits_lsb
scr = np.load(sys.argv[1]); mlen = int(sys.argv[2]) if len(sys.argv) > 2 else 1000
ks = E.lfsr(E.state_from_keystream(scr[:11], 'eht11'), 'eht11', len(scr))
raw = scr ^ ks
eof = bytes([0x01, 0x00, crc8(bits_lsb(b'\x01\x00'), 0xff, 0xff, True), 0x4e])
print('EOF pad delimiter bytes', eof.hex())
by = E.bits_to_bytes(raw[16:16 + (len(raw) - 16) // 8 * 8])
print('raw tail (from PSDU byte %d):' % (4 + mlen), by[4 + mlen:].hex(' '))
# keystream implied by EOF padding at the tail
st = 16 + 8 * (4 + mlen)
pad = (eof * 9)[:len(by) - 4 - mlen]
e = E.bytes_to_bits(pad)
kst = scr[st:st + len(e)] ^ e
print('BM of implied keystream over the pad region (%d bits):' % len(e), bm(kst)[0], ' agreement with LFSR continuation: %.3f' % np.mean(kst == ks[st:st + len(e)]))
# search any byte offset in the PSDU where EOF delimiter pattern appears in raw (with bit errors allowed)
eb = E.bytes_to_bits(eof)
hits = [(int(np.sum(raw[o:o+32] != eb)), (o - 16) / 8) for o in range(16, len(raw) - 32)]
hits.sort()
print('closest EOF-delimiter matches in raw (bit errors, PSDU byte offset):', hits[:6])
