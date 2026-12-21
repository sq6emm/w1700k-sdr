"""gf2.py: small GF(2) helpers."""
import numpy as np


def bm(s):
    """Berlekamp-Massey: (linear complexity L, taps j with s[n] = XOR_j s[n-j])."""
    s = [int(x) for x in s]; n = len(s)
    C = [1] + [0] * n; B = [1] + [0] * n; L = 0; m = 1
    for i in range(n):
        d = s[i]
        for j in range(1, L + 1):
            d ^= C[j] & s[i - j]
        if d:
            T = C[:]
            for j in range(m, n + 1):
                C[j] ^= B[j - m]
            if 2 * L <= i:
                L = i + 1 - L; B = T; m = 1
            else:
                m += 1
        else:
            m += 1
    return L, [j for j in range(1, L + 1) if C[j]]
