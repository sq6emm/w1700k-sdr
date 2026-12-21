"""ehtsig.py CAPTURE: decode EHT-SIG (2 symbols, MCS0, non-OFDMA SU: common 20 bits + user 22 + CRC4 + tail6)."""
import numpy as np, sys
from ppdu import *
from bcc import *
from sigdec import mrc20, USIG_T, crc4_usig, bits2int

def decode(x, t0):
    H, m, nv = lchan(x, t0)
    for i in range(16):
        c = -480 + 64 * i + 512
        H[c - 28:c - 26] = H[c - 26]; H[c + 27:c + 29] = H[c + 26]
    perm52 = interleave_perm(52, 1, 13)
    out = []
    # content channel: try combining all 16 x20 (if both CCs identical) and also per-CC (odd/even 20 MHz)
    for sel in ('all', 'cc1', 'cc2'):
        ll = []
        for s in (4, 5):
            Y = pre_sym(x, t0, s)
            num = np.zeros(len(USIG_T), complex); den = np.zeros(len(USIG_T))
            for i in range(16):
                if sel == 'cc1' and i % 2: continue
                if sel == 'cc2' and not i % 2: continue
                g = -480 + 64 * i + USIG_T + 512
                num += np.conj(H[g]) * Y[g] * GAMMA320[i]; den += np.abs(H[g]) ** 2
            d = num / den
            th = np.angle(np.sum(d ** 2 * den)) / 2
            ll.append(d * np.exp(-1j * th))
        best = None
        for sg in [(1, 1), (1, -1), (-1, 1), (-1, -1)]:
            llr = np.concatenate([-(sg[j] * ll[j]).real[perm52] for j in range(2)])
            for nb in (52, 30):
                b = viterbi(llr[:2 * nb] if nb == 52 else llr[:60], nb)
                re = conv_encode(b)
                nerr = int(np.sum((llr[:len(re)] < 0) != re))
                crc = list(crc4_usig(b[:nb - 10])) == list(b[nb - 10:nb - 6])
                print('   ', sel, sg, 'nbits', nb, 'crc', crc, 'coded errors', nerr, '/', len(re), ''.join(map(str, b)))
                if crc and nb == 52 and best is None and nerr < 5: best = (sg, b)
        out.append((sel, best))
    return out

if __name__ == '__main__':
    d, snaps = load(sys.argv[1])
    for si, t0, L, sc in find_ppdus(snaps)[:3]:
        x = snaps[si]
        H, m, nv = lchan(x, t0)
        if 10 * np.log10(np.mean(np.abs(H[m]) ** 2) / nv) < 20: continue
        for sel, best in decode(x, t0):
            if best is None:
                print(si, t0, sel, 'CRC fail'); continue
            b = best[1]
            f = dict(spatial_reuse=bits2int(b[0:4]), gi_ltf=bits2int(b[4:6]), n_ltf=bits2int(b[6:9]), ldpc_extra=int(b[9]),
                     pre_fec_pad=bits2int(b[10:12]), pe_disamb=int(b[12]), disregard=bits2int(b[13:17]), n_users=bits2int(b[17:20]),
                     sta_id=bits2int(b[20:31]), mcs=bits2int(b[31:35]), rsvd=int(b[35]), nss=bits2int(b[36:40]), beamformed=int(b[40]), coding=int(b[41]))
            print(si, t0, sel, best[0], ''.join(map(str, b[:46])), f)
