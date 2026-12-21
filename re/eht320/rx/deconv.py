import numpy as np, sys, zlib
sys.path.insert(0, '/work/ehtmodel')
import eht_sel as E
a = np.load('out/eq_mcs0gi08_996_scr.npy'); b = np.load('out/eq_mcs0_996_scr.npy')
x = (a ^ b).astype(np.uint8)
ca = np.load('vec/vec_mcs0gi08_996_s5d.npz')['psdu_wo_fcs']; cb = np.load('vec/vec_mcs0_996_s5d.npz')['psdu_wo_fcs']
ma = bytearray(ca); ma[1] |= 0x08; mb = bytearray(cb)
pa = bytes(ma) + zlib.crc32(bytes(ma)).to_bytes(4, 'little'); pb = bytes(mb) + zlib.crc32(bytes(mb)).to_bytes(4, 'little')
dp = np.zeros_like(x)
dp[16:48] = x[16:48]          # delimiter difference as decoded
dp[48:48 + 8 * len(pa)] = E.bytes_to_bits(pa) ^ E.bytes_to_bits(pb)
print('Delta p weight', dp.sum(), 'first at', np.flatnonzero(dp)[:5])
# g = x / dp as power series: shift so both start at the first nonzero of dp
s = np.flatnonzero(dp)[0]
X = x[s:].copy(); P = dp[s:]
n = 3000
g = np.zeros(n, np.uint8); R = X[:n + len(P)].copy()
for i in range(n):
    if R[i]:
        g[i] = 1
        L = min(len(P), len(R) - i)
        R[i:i + L] ^= P[:L]
print('quotient g weight in first 3000:', g.sum(), ' first taps', np.flatnonzero(g)[:30])
