# in-band error when the free tones outside the wanted band help
from cplib import *
rng = np.random.default_rng(2); ns = 24; n = ns*S; f = np.fft.fftfreq(n, 1/FS); ALL = np.arange(N)
for B in (.25e6, .5e6, 1e6, 2e6, 5e6, 10e6, 20e6, 50e6, 100e6, 200e6):
    x = bl(rng, n, B); M = abs(f) < B/2; o = []
    for lam in (1, .1, .01, 1e-3):
        W = lambda y: np.fft.ifft(np.fft.fft(y)*np.where(M, 1, lam)); op = lambda X: adj(W(syn(X))); X = cg(op, adj(W(x)), 400, 1e-10); s = syn(X); F = np.fft.fft(s-x); a = db((abs(F[M])**2).sum()/n/n); h = db((abs(F[~M])**2).sum()/n/n); o.append(f'{a:6.1f}/{h:6.1f}')
    print(f'B {B/1e6:6.2f} MHz  in-band error / out-of-band power (dB rel. signal), weight 1, .1, .01, .001: ', '  '.join(o), flush=True)
