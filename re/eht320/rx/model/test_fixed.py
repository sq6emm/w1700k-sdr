"""test_fixed.py: checks of the corrections (run from this directory)."""
import subprocess, sys, zlib, numpy as np
import eht_tx_fixed as E, eht_paint as Pn
ok = True
def check(n, c, i=''):
    global ok; ok &= bool(c); print(('PASS ' if c else 'FAIL ') + n, i)
p = E.EHTParams()
b = E.band(p)
check('pilots per 80 MHz subblock at +-18,86,152,220,266,334,400,468', sorted(set(np.abs(b.pilot_tones[:16] + 1536))) == [18, 86, 152, 220, 266, 334, 400, 468])
check('N_SD 3920, N_SP 64', b.nsd == 3920 and b.nsp == 64)
check('seed7_to_state(0x5d) == 0x5df', E.seed7_to_state(0x5d) == 0x5df)
check('SERVICE keystream for SCSEED 0x5d = 0101010001000000 (captured)', ''.join(map(str, E.lfsr(0x5df, 'eht11', 16))) == '0101010001000000')
# null post-FEC padding: MCS0, 1039-byte PSDU (a=1): last symbol has 984 live tones' worth of bits
out = E.encode(bytes(1039), E.EHTParams(mcs=0))
live = np.count_nonzero(out['X'][-1, b.data_tones + 2048])
check('post-FEC pad tones are empty (MCS0 a=1: 984 live of 3920)', live == 984, live)
# painted PSDU with delimiter prefix: FCS covers the MPDU only
r = subprocess.run([sys.executable, 'gen.py', '/tmp/t.bin', '1', 'bars', 'ampdu=1'], capture_output=True, text=True)
print(r.stdout.strip(), r.stderr[-300:])
body = open('/tmp/t.bin', 'rb').read()
import struct
PEER = bytes([0x00, 0x11, 0x22, 0x01, 0x02, 0xf3])
hdr = struct.pack('<HH6s6s6sHH', 0x0088, 0, PEER, b'\x02SQ6EM', b'\x02SQ6EM', 0, 0)
L = Pn.psdu_len_for(1, p)
amp = Pn.mask_bars(p, 1)
rr = Pn.paint(amp, p, header=hdr, prefix=bytes(4))
m = rr['psdu'][4:]
check('paint with prefix: FCS over MPDU only', zlib.crc32(m[:-4]).to_bytes(4, 'little') == m[-4:])
d = E.decode(rr['enc']['X'], len(rr['psdu']), p)
check('paint with prefix: decodes, H c = 0', d['psdu'] == rr['psdu'] and d['syndrome_zero'], rr['stats']['contrast_db'])
print('ALL PASS' if ok else 'SOME FAILED')
