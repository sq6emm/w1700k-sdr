"""eq2.py CAPTURE OUT.npz [qmin_ltf]: like eq.py, but every PPDU is equalised with the channel of the
PPDUs whose EHT-LTF is clean, after fitting its own common phase and timing slope per symbol against
a reference PPDU (all PPDUs carry identical data)."""
import numpy as np, sys
from eq import *

fn, out = sys.argv[1], sys.argv[2]
qmin = float(sys.argv[3]) if len(sys.argv) > 3 else 0.95
R = extract(fn); c = R['cfg']; d, snaps = load(fn)
P = len(R['pp'])
Q = np.zeros((P, c['nsym'] + 1))
for i, (si, t0, snr) in enumerate(R['pp']):
    x = snaps[si]; tl = t0 + 44 * US
    if c['ltf'] == '4x':
        Q[i, 0] = cp_quality(x, tl, 4096, 1024); td = tl + 5120
    else:
        Q[i, 0] = cp_quality(x, tl, 2048, 256); td = tl + 2304
    for n in range(c['nsym']):
        Q[i, n + 1] = cp_quality(x, td + n * (c['gi'] + 4096), 4096, c['gi'])
print(np.round(Q, 3))
good = np.flatnonzero(Q[:, 0] >= qmin)
ref = good[0]
He, _ = heff(R['Y_ltf'][ref], R['H_L'][ref], R['mask'], c['ltf'])
nz = He != 0
k = np.arange(-2048, 2048)
W = Q[:, 1:] >= qmin
if len(sys.argv) > 4 and sys.argv[4] == 'refonly':
    W[:] = False; W[ref] = True
Ds = np.zeros((P, c['nsym'], 4096), complex)
for i in range(P):
    for n in range(c['nsym']):
        Y = R['Y_data'][i, n]
        if i == ref:
            Ds[i, n, nz] = Y[nz] / He[nz]; continue
        q = np.zeros(4096, complex); q[nz] = Y[nz] / R['Y_data'][ref, n][nz]
        # timing slope then phase
        a = np.angle(np.sum(q[1:] * np.conj(q[:-1]) * (np.abs(q[1:]) > 0)))
        q2 = q * np.exp(-1j * a * k)
        ph = np.angle(np.sum(q2))
        corr = np.exp(-1j * (a * k + ph))
        Ds[i, n, nz] = Y[nz] * corr[nz] / He[nz]
        if n == 0: print(' ppdu', i, 'slope %.4f rad/tone, phase %.2f' % (a, ph))
# reference symbols that are bad: still use (they carry the data); weight by W
Wf = W[:, :, None].astype(float)
Dm = (Ds * Wf).sum(0) / np.maximum(Wf.sum(0), 1)
np.savez(out, Dm=Dm, D=Ds, W=W, H=He[None], Q=Q, pp=np.array([p[:2] for p in R['pp']]), pre=R['pre'], H_L=R['H_L'], Y_ltf=R['Y_ltf'])
print('saved', out, 'weights per symbol', W.sum(0))
