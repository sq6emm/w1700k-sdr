# best clipping level for a dense target; slow chirps away from null tones; amplitude-modulated periodic waveform
from cplib import *; from sim3 import enc
rng = np.random.default_rng(1); ns = 32; n = ns*S; t = np.arange(n); x = bl(rng, n, 306e6)
for f, nf in ((body, 'body-copy'), (ls, 'LS')):
    X = f(x)
    for q in (.9995, .995, .98, .95, .9, .85, .8, .7):
        Y, e, g = enc(X, q); s = syn(Y); print(f'noise 306 MHz {nf:10s} clip quantile {q}: tones {e:6.1f} total {nmg(s, x):6.1f} dB', flush=True)
xx = bl(rng, N, 306e6); xx = np.tile(xx, ns+3)[:n]
for q in (.995, .95, .9, .8): Y, e, g = enc(ls(xx), q); print(f'period 12.8 us noise, clip {q}: tones {e:.1f} total {nmg(syn(Y), xx):.1f}', flush=True)
k = lambda m: m/(N*S)
for m in (0, 1, 3, 5, 10):
    x = np.exp(1j*np.pi*k(m)*t*(t-S)+2j*np.pi*620*t/N); Y, e, g = enc(ls(x), 1); s = syn(Y); s *= np.vdot(s, x)/np.vdot(s, s); d = s*x.conj()
    F = np.fft.fft(d); f = np.fft.fftfreq(n, 1/FS); P = abs(F)**2; c = P[0] if m == 0 else P[abs(f) < 1].sum(); o = [round(db(P[(abs(f) < B/2)].sum()/c-1), 1) for B in (1e5, 1e6, 1e7)]
    lo = np.fft.fft(ls(x, np.arange(N))[:, 0]) if 0 else None; pk = np.sort(P.copy()); print(f'slow chirp m={m} from tone 620, dechirped: error inside 0.1 / 1 / 10 MHz {o} dBc, whole band {nm(s, x):.1f}', flush=True)
