"""ldpcdec.py: normalised min-sum LDPC decoder (flooding), LLR > 0 means bit 0."""
import numpy as np


class Dec:
    def __init__(self, H):
        self.m, self.n = H.shape
        r, c = np.nonzero(H)
        self.r, self.c = r, c
        self.deg = np.bincount(r, minlength=self.m)
        self.rptr = np.concatenate([[0], np.cumsum(self.deg)])

    def decode(self, llr, iters=60, alpha=0.75):
        r, c = self.r, self.c
        L = np.asarray(llr, float).copy()
        msg_cv = np.zeros(len(r))
        for it in range(iters):
            tot = L.copy()
            np.add.at(tot, c, msg_cv)
            hard = (tot < 0).astype(np.uint8)
            syn = np.bincount(r, weights=hard[c], minlength=self.m) % 2
            if it and not syn.any():
                return hard, True, it
            v2c = tot[c] - msg_cv
            sgn = np.where(v2c < 0, -1.0, 1.0)
            a = np.abs(v2c)
            # per-row product of signs, min and second min
            rs = np.multiply.reduceat(sgn, self.rptr[:-1])
            idx = np.argsort(r * 1e9 + a, kind='stable') if False else None
            # min1/min2 per row
            big = 1e30
            min1 = np.full(self.m, big); min2 = np.full(self.m, big); arg1 = np.full(self.m, -1)
            order = np.lexsort((a, r))
            ar = a[order]; rr = r[order]
            first = self.rptr[:-1]
            min1 = ar[first]; arg1 = order[first]
            min2 = np.where(self.deg > 1, ar[np.minimum(first + 1, len(ar) - 1)], big)
            mag = np.where(np.arange(len(r)) == arg1[r], min2[r], min1[r])
            msg_cv = alpha * rs[r] * sgn * mag
        tot = L.copy(); np.add.at(tot, c, msg_cv)
        hard = (tot < 0).astype(np.uint8)
        syn = np.bincount(r, weights=hard[c], minlength=self.m) % 2
        return hard, not syn.any(), iters
