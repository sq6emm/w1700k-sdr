"""anm.py: which of the transmissions of a longer file each capture holds, and the error of each against its own part of the wanted waveform"""
from an import *
w = np.load('w_multi.npz'); iq = np.load('cap2/c_w_multi.npz')['iq']; n = int(w['ns'])*4224; S_, X_ = w['s'].astype(complex).reshape(-1, n), w['x'].astype(complex).reshape(-1, n)
for a in iq:
    r = [(bursts(a[None], s, 4224)[0], i) for i, s in enumerate(S_)]; (q, k, y), i = max(r, key=lambda v: v[0][0])
    if not q: continue
    h = firfit(S_[i], y); u = conv(h, S_[i]); v = conv(h, X_[i]); v *= np.vdot(v, y)/np.vdot(v, v); print(f'transmission {i+1}: against target {db((abs(y-v)**2).sum()/(abs(v)**2).sum()):.1f} dB, against expected {db((abs(y-u)**2).sum()/(abs(u)**2).sum()):.1f} dB (model {err(S_[i], X_[i]):.1f})')
