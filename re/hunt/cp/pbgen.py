"""pbgen.py: paint bodies for the MT7996 MAC as measured (findings.md).
On air: delimiter(EOF 0, split length) | header with Retry set | body | FCS (MAC, over Retry-set MPDU) | 00 00 14 4e pad.
Host writes header[:26] (Retry clear) + body; the MAC appends the FCS.
Frame lengths are chosen so the PSDU is exactly psdu_len_for(nsym) -> zero MAC padding under any PSDU-length rule."""
import sys, json, zlib, numpy as np
sys.path.insert(0, '/work/ehtrx')
import eht_tx_fixed as E, eht_paint as Pn
from delim import crc8, bits_lsb

def delimiter(mlen, eof=0):
    v = eof | ((mlen >> 12) & 3) << 2 | (mlen & 0xfff) << 4
    b = v.to_bytes(2, 'little')
    return b + bytes([crc8(bits_lsb(b), 0xff, 0xff, True), 0x4e])

def build(mcs, nsym, out, period=512, amp=None, desc=None, hdr_src='/work/ehtrx/vec/vec_fbufev_uc996.npz'):
    p = E.EHTParams(mcs=mcs, gi_us=0.8)
    host_hdr = bytes(np.load(hdr_src)['psdu_wo_fcs'][:26])
    air_hdr = bytearray(host_hdr); air_hdr[1] |= 0x08            # MAC sets Retry
    L = Pn.psdu_len_for(nsym, p)
    mlen = L - 4                                                  # MPDU incl. FCS
    pre = delimiter(mlen)
    if amp is None:
        amp = Pn.mask_bars(p, nsym, period_tones=period)
    r = Pn.paint(amp, p, header=bytes(air_hdr), prefix=pre)
    body = bytes(r['body'])
    assert len(r['psdu']) == L and r['psdu'][:4] == pre and len(body) == mlen - 4 - 26
    # independent check of what the MAC will put on air
    mpdu = bytes(air_hdr) + body
    psdu = pre + mpdu + zlib.crc32(mpdu).to_bytes(4, 'little')
    assert psdu == bytes(r['psdu']), 'paint PSDU != MAC-built PSDU'
    enc = E.encode(psdu, p)
    d = E.decode(enc['X'], len(psdu), p)
    assert d['psdu'] == psdu and d['syndrome_zero']
    b = E.band(p)
    P = np.abs(enc['X'][:, b.data_tones + b.nfft // 2]) ** 2
    on = amp[0] > 0.5
    per_sym = [float(10 * np.log10(P[n, on].mean() / P[n, ~on].mean())) for n in range(nsym)]
    pl = E.plan(L, p)
    open(out, 'wb').write(body)
    np.save(out.replace('.bin', '_mask.npy'), on)
    note = dict(file=out.split('/')[-1], mcs=mcs, gi_us=0.8, nsym=nsym, a=pl['a'], frame_len_wo_fcs=26 + len(body),
                body_len=len(body), expected_psdu=L, expected_delim=pre.hex(), bars=desc or '%d-tone (%.0f MHz) on/off' % (period // 2, period / 2 * 0.078125),
                model_contrast_db_per_sym=[round(c, 1) for c in per_sym])
    return note

def barcode(p, nsym, text='SQ6EMM'):
    """1-D bar code over the data tones, low to high frequency: start 101, ASCII MSB first, stop 101."""
    bits = [1, 0, 1] + [int(c) for ch in text.encode() for c in '{:08b}'.format(ch)] + [1, 0, 1]
    b = E.band(p)
    seg = np.minimum((np.arange(b.nsd) * len(bits)) // b.nsd, len(bits) - 1)
    return np.tile(np.array(bits, float)[seg], (nsym, 1)), len(bits)


if __name__ == '__main__' and len(sys.argv) > 1 and sys.argv[1] == 'short':
    notes = []
    for mcs, out in [(9, 'pb_mcs9_1.bin'), (10, 'pb_mcs10_1.bin'), (11, 'pb_mcs11_1.bin')]:
        p = E.EHTParams(mcs=mcs, gi_us=0.8)
        if Pn.psdu_len_for(1, p) - 8 > 4000:
            print('skip', out, 'frame', Pn.psdu_len_for(1, p) - 8); continue
        notes.append(build(mcs, 1, '/work/ehtrx/out/' + out))
    p = E.EHTParams(mcs=9, gi_us=0.8)
    amp, nb = barcode(p, 1)
    notes.append(build(9, 1, '/work/ehtrx/out/pb_mcs9_1_sq.bin', amp=amp,
                       desc='bar code SQ6EMM: start 101 + ASCII MSB-first + stop 101, %d segments of ~%d tones, low->high freq' % (nb, 3920 // nb)))
    with open('/work/ehtrx/out/pb_notes_short.txt', 'w') as f:
        for n in notes:
            f.write(json.dumps(n) + '\n'); print(json.dumps(n))
elif __name__ == '__main__':
    notes = [build(13, 1, '/work/ehtrx/out/pb_mcs13_1.bin'), build(13, 2, '/work/ehtrx/out/pb_mcs13_2.bin'),
             build(9, 2, '/work/ehtrx/out/pb_mcs9_2.bin')]
    with open('/work/ehtrx/out/pb_notes.txt', 'w') as f:
        for n in notes:
            f.write(json.dumps(n) + '\n'); print(json.dumps(n))
