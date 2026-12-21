"""bcc.py: 802.11 K=7 (133,171) convolutional code, hard/soft Viterbi, legacy and HE-SIG interleavers."""
import numpy as np

G = (0o155, 0o117)   # 133,171 bit-reversed: register LSB = newest input bit


def conv_encode(bits):
    s = 0; out = []
    for b in bits:
        s = ((s << 1) | int(b)) & 0x7f
        for g in G:
            out.append(bin(s & g).count('1') & 1)
    return np.array(out, np.uint8)


def viterbi(llr, nbits):
    """llr: 2*nbits soft values, >0 means bit 0. Zero-tail terminated. Returns nbits."""
    ns = 64
    pm = np.full(ns, -1e18); pm[0] = 0
    prev = np.zeros((nbits, ns), np.int16); inb = np.zeros((nbits, ns), np.uint8)
    # precompute outputs for (state, input)
    outs = np.zeros((ns, 2, 2))
    for st in range(ns):
        for b in range(2):
            reg = ((st << 1) | b) & 0x7f
            for j, g in enumerate(G):
                outs[st, b, j] = 1 - 2 * (bin(reg & g).count('1') & 1)  # bit0 -> +1
    for t in range(nbits):
        l = llr[2 * t:2 * t + 2]
        new = np.full(ns, -1e18); bp = np.zeros(ns, np.int16); bb = np.zeros(ns, np.uint8)
        for st in range(ns):
            if pm[st] < -1e17: continue
            for b in range(2):
                nst = ((st << 1) | b) & 0x3f
                m = pm[st] + outs[st, b, 0] * l[0] + outs[st, b, 1] * l[1]
                if m > new[nst]:
                    new[nst] = m; bp[nst] = st; bb[nst] = b
        pm = new; prev[t] = bp; inb[t] = bb
    st = 0 if pm[0] > -1e17 else int(np.argmax(pm))
    out = np.zeros(nbits, np.uint8)
    for t in range(nbits - 1, -1, -1):
        out[t] = inb[t, st]; st = prev[t, st]
    return out


def interleave_perm(ncbps, nbpsc=1, ncol=16):
    """index k (input order) -> j (output position); legacy Ncol=16 (48 tones), HE-SIG Ncol=13 (52 tones)."""
    nrow = ncbps // ncol
    s = max(nbpsc // 2, 1)
    k = np.arange(ncbps)
    i = nrow * (k % ncol) + k // ncol
    j = s * (i // s) + (i + ncbps - (ncol * i) // ncbps) % s
    return j
