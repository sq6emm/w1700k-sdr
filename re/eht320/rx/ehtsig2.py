import numpy as np, sys
from ppdu import *
from bcc import *
from sigdec import USIG_T, crc4_usig
d, snaps = load(sys.argv[1])
si, t0, L, sc = [p for p in find_ppdus(snaps) if p[3] > 0.4][0]
x = snaps[si]
H, m, nv = lchan(x, t0)
for i in range(16):
    c = -480 + 64 * i + 512
    H[c - 28:c - 26] = H[c - 26]; H[c + 27:c + 29] = H[c + 26]
def sym(s):
    num = np.zeros(len(USIG_T), complex); den = np.zeros(len(USIG_T))
    for i in range(16):
        g = -480 + 64 * i + USIG_T + 512
        num += np.conj(H[g]) * pre_sym(x, t0, s)[g] * GAMMA320[i]; den += np.abs(H[g]) ** 2
    dd = num / den
    return dd * np.exp(-1j * np.angle(np.sum(dd ** 2 * den)) / 2)
S = [sym(s) for s in (2, 3, 4, 5)]
P13 = interleave_perm(52, 1, 13)
variants = {
  'per-sym ncol13': lambda a, b: np.concatenate([a[P13], b[P13]]),
  'no interleave': lambda a, b: np.concatenate([a, b]),
  'joint104 ncol26': lambda a, b: np.concatenate([a, b])[interleave_perm(104, 1, 26)],
  'joint104 ncol13': lambda a, b: np.concatenate([a, b])[interleave_perm(104, 1, 13)],
  'per-sym ncol4': lambda a, b: np.concatenate([a[interleave_perm(52, 1, 4)], b[interleave_perm(52, 1, 4)]]),
}
for pair, nm in (((0, 1), 'U-SIG'), ((2, 3), 'EHT-SIG')):
    for vn, f in variants.items():
        for sg in [(1, 1), (1, -1), (-1, 1), (-1, -1)]:
            a, b = sg[0] * S[pair[0]].real, sg[1] * S[pair[1]].real
            llr = -f(a, b)
            bits = viterbi(llr, 52)
            nerr = int(np.sum((llr < 0) != conv_encode(bits)))
            if nerr < 10:
                print(nm, vn, sg, 'errors', nerr, 'crc', list(crc4_usig(bits[:42])) == list(bits[42:46]), ''.join(map(str, bits)))
print('--- variable info length on EHT-SIG (per-sym ncol13)')
for sg in [(1, 1), (1, -1), (-1, 1), (-1, -1)]:
    llr = -np.concatenate([(sg[0] * S[2].real)[P13], (sg[1] * S[3].real)[P13]])
    for n in range(20, 53):
        bits = viterbi(llr[:2 * n], n)
        nerr = int(np.sum((llr[:2 * n] < 0) != conv_encode(bits)))
        if nerr <= max(2, n // 25):
            print(sg, 'n_info', n, 'errors', nerr, ''.join(map(str, bits)), 'crc(n-10)', list(crc4_usig(bits[:n-10])) == list(bits[n-10:n-6]))
    # also starting at symbol 2 only
    llr2 = -(sg[1] * S[3].real)[P13]
    for n in range(10, 27):
        bits = viterbi(llr2[:2 * n], n)
        nerr = int(np.sum((llr2[:2 * n] < 0) != conv_encode(bits)))
        if nerr <= 1: print(sg, 'sym2 alone n_info', n, 'errors', nerr, ''.join(map(str, bits)))
