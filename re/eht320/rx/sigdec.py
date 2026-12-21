"""sigdec.py CAPTURE: decode L-SIG, RL-SIG, U-SIG (and EHT-SIG common bits) of each good PPDU."""
import numpy as np, sys
from ppdu import *
from bcc import *

def mrc20(Y, H, tones):
    """combine the 16 20-MHz copies: returns per local tone equalised value and weight."""
    num = np.zeros(len(tones), complex); den = np.zeros(len(tones))
    for i in range(16):
        c = -480 + 64 * i
        g = c + tones + 512
        num += np.conj(H[g]) * Y[g] * GAMMA320[i]
        den += np.abs(H[g]) ** 2
    return num / den, den

def sig_bits(Ysym, H, dtones, ncol, phase_ref_tones):
    d, w = mrc20(Ysym, H, dtones)
    th = np.angle(np.sum(d ** 2 * w)) / 2
    d = d * np.exp(-1j * th)
    if np.mean(d.real) < 0 and False: d = -d
    return d

LSIG_T = np.array([k for k in range(-26, 27) if k not in (0, -21, -7, 7, 21)])
USIG_T = np.array([k for k in range(-28, 29) if k not in (0, -21, -7, 7, 21)])

def bits2int(b): return int(sum(int(v) << i for i, v in enumerate(b)))

def crc4_usig(bits):
    # HE-SIG-A style CRC: CRC-8 (x^8+x^2+x+1) init ones over bits, take complement, B7..B4 of it
    c = 0xff
    for b in bits:
        fb = ((c >> 7) & 1) ^ int(b)
        c = ((c << 1) & 0xff) ^ (0x07 if fb else 0)
    c ^= 0xff
    return [(c >> (7 - i)) & 1 for i in range(4)]

if __name__ == '__main__':
    fn = sys.argv[1]
    d, snaps = load(fn)
    from ppdu import good_ppdus
    pp = find_ppdus(snaps)
    for si, t0, L, sc in pp:
        x = snaps[si]
        H, m, nv = lchan(x, t0)
        for i in range(16):      # extend to +-27,28 (L-SIG/U-SIG extra tones) from +-26
            c = -480 + 64 * i + 512
            H[c - 28:c - 26] = H[c - 26]; H[c + 27:c + 29] = H[c + 26]
        snr = 10 * np.log10(np.mean(np.abs(H[m]) ** 2) / nv)
        if snr < 20: continue
        # L-SIG: pilots known: p0 * [1,1,1,-1]; use them for absolute phase
        Y = pre_sym(x, t0, 0)
        dl = sig_bits(Y, H, LSIG_T, 16, None)
        pil, _ = mrc20(Y, H, np.array([-21, -7, 7, 21]))
        if np.real(np.sum(pil * np.array([1, 1, 1, -1]))) < 0: dl = -dl
        perm = interleave_perm(48, 1, 16)
        llr = np.zeros(48); llr[np.arange(48)] = -dl.real[perm]   # coded bit k sits at tone position perm[k]
        b = viterbi(llr, 24)
        rate, length, par = bits2int(b[:4]), bits2int(b[5:17]), b[17]
        ok = (b[:18].sum() % 2 == 0)
        # RL-SIG
        Y2 = pre_sym(x, t0, 1)
        dr = sig_bits(Y2, H, LSIG_T, 16, None)
        rl = np.mean(np.sign(dr.real) == np.sign(dl.real))
        # U-SIG: 2 symbols x 52 coded bits, joint BCC over 52 bits
        perm52 = interleave_perm(52, 1, 13)
        ll = []
        for s in (2, 3):
            Yu = pre_sym(x, t0, s)
            du = sig_bits(Yu, H, USIG_T, 13, None)
            # pilot sign for U-SIG: polarity p_(n) ; resolve sign by L-SIG continuity: use pilots
            pu, _ = mrc20(Yu, H, np.array([-21, -7, 7, 21]))
            ll.append((du, pu))
        res = []
        for sg in [(1, 1), (1, -1), (-1, 1), (-1, -1)]:
            llr = np.concatenate([-(sg[j] * ll[j][0]).real[perm52] for j in range(2)])
            bu = viterbi(llr, 52)
            crc = crc4_usig(bu[:42])
            res.append((list(crc) == list(bu[42:46]), sg, bu))
        good = [r for r in res if r[0]]
        bu = good[0][2] if good else res[0][2]
        print(f'snap {si} t0 {t0} snr {snr:.0f}: L-SIG bits {"".join(map(str,b))} rate {rate:04b} len {length} parity_ok {ok} | RL-SIG match {rl:.2f} | U-SIG crc_ok {bool(good)} signs {good[0][1] if good else None} bits {"".join(map(str, bu[:26]))} {"".join(map(str, bu[26:52]))}')
