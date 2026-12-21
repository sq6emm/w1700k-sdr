"""signs.py: per-tone sign of an unknown BPSK training sequence, by Viterbi over a chain of tones.
Node evidence: Re(r)/|r| with r = Y / H_ref (reference channel from L-LTF, interpolated).
Edge evidence: Re(u2 conj u1)/(|u1||u2|) between consecutive populated tones (gap <= maxgap)."""
import numpy as np


def viterbi_signs(u, r, tones, w_node=0.6, w_edge=3.0, maxgap=6):
    """u: LTF FFT values at `tones` (ascending), r: ratio to reference channel at the same tones.
    Returns s (+-1) per tone."""
    n = len(tones)
    node = w_node * (r.real / (np.abs(r) + 1e-30))          # score for s = +1 ; -node for s = -1
    S = np.array([1, -1])
    score = np.stack([node[0] * S])[0].astype(float)
    back = np.zeros((n, 2), int)
    for i in range(1, n):
        if tones[i] - tones[i - 1] <= maxgap:
            c = np.real(u[i] * np.conj(u[i - 1])) / (abs(u[i]) * abs(u[i - 1]) + 1e-30)
            e = w_edge * c * np.outer(S, S)                    # e[prev, cur]
        else:
            e = np.zeros((2, 2))
        tot = score[:, None] + e                               # (prev, cur)
        back[i] = np.argmax(tot, 0)
        score = tot.max(0) + node[i] * S
    s = np.zeros(n, int)
    st = int(np.argmax(score))
    for i in range(n - 1, -1, -1):
        s[i] = S[st]
        st = back[i, st]
    return s
