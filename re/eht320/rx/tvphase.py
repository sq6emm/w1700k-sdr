"""tvphase.py: is the -4 dB EVM a gain/phase that moves DURING the PPDU (LO pulling, settling)?  Known data (MCS0).
Tracks g(t) = LP(y conj yhat)/LP(|yhat|^2) and removes it; control = same tracking against a wrong reference symbol order."""
import sys, numpy as np
sys.path.insert(0, 'model')
import iqtest as T, eht_sel as E
def uf(z, W, axis=-1, mode='nearest'):
    q = np.concatenate([np.repeat(z[..., :1], W//2, -1), z, np.repeat(z[..., -1:], W - W//2, -1)], -1)
    c = np.cumsum(np.concatenate([np.zeros(z.shape[:-1] + (1,)), q], -1), -1)
    return (c[..., W:] - c[..., :-W])[..., :z.shape[-1]] / W
p = E.EHTParams(mcs=0, gi_us=0.8); b = E.band(p)
X = E.encode(T.air_psdu(T.hdr0, 1039), p)['X']
tones = np.sort(np.concatenate([b.data_tones, b.pilot_tones]) + 2048)
def fit(Y, X, blk):
    A = np.zeros(4096, complex)
    for s in range(0, len(tones), blk):
        k = tones[s:s+blk]; A[k] = np.vdot(X[:, k].ravel(), Y[:, k].ravel()) / np.vdot(X[:, k].ravel(), X[:, k].ravel())
    H = A[tones]; H = np.convolve(H, np.ones(1), 'same'); A[tones] = H
    e = np.sum(abs(Y[:, tones] - A[tones]*X[:, tones])**2) / np.sum(abs(A[tones]*X[:, tones])**2)
    return A, 10*np.log10(e)
it = lambda F: np.fft.ifft(np.fft.ifftshift(F, axes=-1), axis=-1); ft = lambda t: np.fft.fftshift(np.fft.fft(t, axis=-1), axes=-1)
def track(Y, X, W, blk, mode, n=8):
    M = np.zeros(4096); M[tones] = 1; y0 = it(Y*M); Yc = Y.copy(); G = np.ones_like(y0)
    for _ in range(n):
        A, e = fit(Yc, X, blk); h = it(A*X)
        c = lambda z: uf(z.real, W, axis=-1, mode='nearest') + 1j*uf(z.imag, W, axis=-1, mode='nearest')
        g = c(y0*np.conj(h)) / (uf(abs(h)**2, W, axis=-1, mode='nearest') + 1e-20)
        G = np.exp(1j*np.angle(g)) if mode == 'phase' else g
        Yc = ft(y0/np.where(abs(G) < .05, .05, G))
    A, e = fit(Yc, X, blk); return e, G
for fn in sys.argv[1:]:
    Y = T.raw_syms(fn, 5); print(fn, Y.shape)
    print('  static fit      ', {bl: round(float(np.mean([fit(y, X, bl)[1] for y in Y])), 1) for bl in (4, 16, 64)})
    for mode in ('phase', 'gain'):
        for W in (4096, 1024, 512, 256, 128, 64, 32):
            r = [track(y, X, W, 16, mode) for y in Y]; e = np.mean([q[0] for q in r])
            ctl = np.mean([track(y, X[[1, 2, 3, 4, 0]], W, 16, mode)[0] for y in Y[:4]])
            G = np.array([q[1] for q in r])
            print(f'  {mode:5s} W {W/320:6.2f} us: EVM {e:6.1f} dB  (wrong data {ctl:5.1f})  rms phase {np.degrees(np.sqrt(np.mean(np.angle(G)**2))):5.1f} deg  |g| std {np.std(abs(G)):.2f}', flush=True)
    np.save('out/tvphase_g.npy', G)
