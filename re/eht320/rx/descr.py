"""descr.py SCR.npy CAPTURE [nsym-check]: identify scrambler from SERVICE, descramble, parse PSDU."""
import numpy as np, sys, zlib
sys.path.insert(0, '/work/ehtmodel')
import eht_sel as E
scr = np.load(sys.argv[1]); cap = np.load(sys.argv[2])
mpdu_wo = bytes(cap['psdu_wo_fcs'])
mpdu = mpdu_wo + zlib.crc32(mpdu_wo).to_bytes(4, 'little')
# keystream hypothesis 1: eht11 seeded from SERVICE bits
ks = E.lfsr(E.state_from_keystream(scr[:11], 'eht11'), 'eht11', len(scr))
raw = scr ^ ks
print('SERVICE raw', raw[:16], ' state (bit i-1 = x_i) = 0x%03x' % E.state_from_keystream(scr[:11], 'eht11'))
by = E.bits_to_bytes(raw[16:16 + (len(raw) - 16) // 8 * 8])
print('PSDU decoded (%d bytes):' % len(by))
for o in range(0, min(len(by), 64), 16): print('  %04x' % o, by[o:o+16].hex(' '))
print('  ...')
print('  tail', by[-48:].hex(' '))
print('expected MPDU head', mpdu[:32].hex(' '))
d = by[4:4 + len(mpdu)]
diff = [i for i in range(len(mpdu)) if i < len(d) and d[i] != mpdu[i]]
print('MPDU byte mismatches vs host MPDU+CRC (offsets):', diff[:40], 'count', len(diff))
fcs_ok = zlib.crc32(d[:-4]).to_bytes(4, 'little') == d[-4:]
print('FCS of decoded MPDU valid:', fcs_ok)
print('delimiter bytes', by[:4].hex(' '))
v = int.from_bytes(by[:2], 'little')
print('  delimiter: EOF %d  reserved %d  length %d  crc 0x%02x  sig 0x%02x' % (v & 1, (v >> 1) & 1, v >> 2, by[2], by[3]))
rest = by[4 + len(mpdu):]
print('after MPDU (%d bytes):' % len(rest), rest.hex(' '))
# leftover bits (pre-FEC PHY pad) after last full octet
nb = (len(raw) - 16) % 8
print('trailing PHY pad bits raw', raw[len(raw) - nb:], 'scrambled', scr[len(scr) - nb:])
