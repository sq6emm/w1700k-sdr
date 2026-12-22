"""gmp.py: how much of the deterministic error an oversampled (generalised) memory polynomial of the TX waveform explains."""
import numpy as np
z = np.load('out/determ.npz'); Ya, X, tones = z['Ya'], z['X'], z['tones']; OS = 4; N = 4096*OS
db = lambda v: round(float(10*np.log10(v)), 1)
def up(V): W = np.zeros((4, N), complex); c = N//2; W[:, c-2048:c+2048] = V; return np.fft.ifft(np.fft.ifftshift(W, axes=1), axis=1)
def dn(t): W = np.fft.fftshift(np.fft.fft(t, axis=1), axes=1); c = N//2; return W[:, c-2048:c+2048]
def lsq(regs, bl=64, loo=True):
    """leave-one-symbol-out: fitted on 3 symbols, scored on the 4th (no credit for overfitting)"""
    res = sig = 0
    for s in range(0, len(tones), bl):
        kk = tones[s:s+bl]; M = np.array([r[:, kk] for r in regs]).transpose(1, 2, 0); u = np.exp(0)
        for n in range(4):
            tr = [i for i in range(4) if i != n]; c, *_ = np.linalg.lstsq(M[tr].reshape(-1, len(regs)), Ya[tr][:, kk].ravel(), rcond=1e-6)
            res += (abs(Ya[n, kk]-M[n]@c)**2).sum(); sig += (abs(Ya[n, kk])**2).sum()
    return db(res/sig)
x = up(X); x /= np.sqrt((abs(x)**2).mean()); ph = (tones-2048)
Xc = X; sl = lambda d: X*np.exp(-2j*np.pi*(np.arange(4096)-2048)*d/4096)
print('model PAPR dB', db((abs(x)**2).max()), ' linear', lsq([X]), ' linear+slope', lsq([X, X*((np.arange(4096)%64)-32)/32]))
L = [X, X*((np.arange(4096)%64)-32)/32]
nl = lambda f: dn(f)
print('OS poly 3', lsq(L+[nl(x*abs(x)**2)]), '3+5', lsq(L+[nl(x*abs(x)**2), nl(x*abs(x)**4)]), '3+5+7', lsq(L+[nl(x*abs(x)**2), nl(x*abs(x)**4), nl(x*abs(x)**6)]))
cl = lambda t: np.where(abs(x) > t, t*x/np.maximum(abs(x), 1e-9), x)
for t in (.1, .3, .5, .7, .9, 1.2): print('  hard limiter', t, lsq(L+[nl(cl(t))]), end='')
print()
for lags in (1, 2, 4, 8, 16):
    r = L+[nl(cl(.5))]
    for d in (-lags, lags): e = np.roll(x, d, 1); r += [nl(x*abs(e)**2), nl(e*abs(x)**2)]
    print('  GMP lag', lags, '/1280 MS/s', lsq(r))
# unknown linear filter in front of the nonlinearity: a tilt/delay split between chains (CSD): sum of limiters of x with different pre-gains
for tilt in (-6, -3, 3, 6):
    g = 10**(tilt/20*np.linspace(-1, 1, 4096)); xt = up(X*g); xt /= np.sqrt((abs(xt)**2).mean()); print('  pre-tilt', tilt, 'dB', lsq(L+[nl(np.where(abs(xt) > .5, .5*xt/np.maximum(abs(xt), 1e-9), xt))]))
# AM-AM / AM-PM seen directly: y equalised by the per-block linear gain, binned on |x|
A = z['A']; Eq = np.zeros((4, 4096), complex); m = abs(A) > np.quantile(abs(A[tones]), .2); Eq[:, tones] = Ya[:, tones]/A[tones]; y = up(Eq); y /= np.sqrt((abs(y)**2).mean())
q = np.quantile(abs(x), np.linspace(0, 1, 11)); q[-1] += 1e-9
for a, c in zip(q, q[1:]): s = (abs(x) >= a) & (abs(x) < c); g = np.vdot(x[s], y[s])/np.vdot(x[s], x[s]); print(f'   |x| {a:.2f}-{c:.2f}: gain {20*np.log10(abs(g)):5.1f} dB  phase {np.degrees(np.angle(g)):5.1f}')
