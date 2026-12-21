"""gen.py OUT.bin NSYM PATTERN [k=v ...]: body bytes (after the 26-byte header, before the FCS) that paint
PATTERN into an EHT-320 MCS13 PPDU of NSYM symbols.  PATTERN: alt (symbols dark/bright alternating),
bars (256-tone bars), notch.  k=v set EHTParams fields (ints/bools/strings parsed)."""
import sys, struct, json, numpy as np
import eht_tx as E, eht_paint as Pn
out, nsym, pat = sys.argv[1], int(sys.argv[2]), sys.argv[3]
kw = {}
ampdu = False
for a in sys.argv[4:]:
    if a == 'ampdu=1':
        ampdu = True; continue
    k, v = a.split('=', 1)
    kw[k] = {'True': True, 'False': False, 'None': None}.get(v, int(v, 0) if v.lstrip('-').replace('x', '').isalnum() and v[0].isdigit() else v)
p = E.EHTParams(**kw)
PEER = bytes([0x00, 0x11, 0x22, 0x01, 0x02, 0xf3])
hdr = struct.pack('<HH6s6s6sHH', 0x0088, 0, PEER, b'\x02SQ6EM', b'\x02SQ6EM', 0, 0)
b = E.band(p)
if ampdu:
    # A-MPDU delimiter in front (EOF=1, 14-bit length, CRC-8 x^8+x^2+x+1 preset 1s, complemented, 'N')
    L = Pn.psdu_len_for(nsym, p); mlen = L - 4
    v = 1 | (mlen & 0x3fff) << 2
    c = 0xff
    for i in range(16):
        fb = ((c >> 7) & 1) ^ ((v >> i) & 1)
        c = ((c << 1) & 0xff) ^ (0x07 if fb else 0)
    c ^= 0xff
    c = int('{:08b}'.format(c)[::-1], 2)          # transmitted c7 first -> LSB-first octet
    hdr = struct.pack('<HBB', v, c, 0x4e) + hdr
if pat == 'alt':
    amp = np.array([np.full(b.nsd, float(s % 2)) for s in range(nsym)])
elif pat == 'bars':
    amp = Pn.mask_bars(p, nsym)
else:
    amp = Pn.mask_notch(p, nsym)
r = Pn.paint(amp, p, header=hdr)
open(out, 'wb').write(bytes(r['body']))
print(json.dumps({'ampdu': ampdu, 'psdu_len': len(r['psdu']), 'body_len': len(r['body']), 'nsym': r['plan']['nsym'], 'params': kw}))
