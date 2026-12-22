"""anl.py: 200-symbol transmission, seen in pieces (a capture is shorter than it): 40-symbol windows"""
from an import *
w = np.load('w_two8h_noise300L.npz'); iq = np.load('cap2/c_w_two8h_noise300L.npz')['iq']; S = 4224; s, x = w['s'].astype(complex), w['x'].astype(complex); R = {}
for a in iq:
    f = (a[:, 0]+1j*a[:, 1]).astype(complex); f -= f.mean(); M = next_fast_len(len(f)+40*S)
    for i in range(0, 200, 40):
        z, t = s[i*S:(i+40)*S], x[i*S:(i+40)*S]; c = abs(xc(f, z, M))[:len(f)-len(z)]; k = c.argmax()
        if c[k] < 12*np.median(c): continue
        y = f[k:k+len(z)]; h = firfit(z, y); u = conv(h, z); v = conv(h, t); v *= np.vdot(v, y)/np.vdot(v, v); R.setdefault(i, []).append((db((abs(y-v)**2).sum()/(abs(v)**2).sum()), db((abs(y-u)**2).sum()/(abs(u)**2).sum())))
for i in sorted(R): print(f'symbols {i}..{i+39}: {len(R[i])} looks, against target {np.median([r[0] for r in R[i]]):.1f}, against expected {np.median([r[1] for r in R[i]]):.1f}')
