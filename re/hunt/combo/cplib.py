import numpy as np, eht_tx_fixed as E
N, G, S = 4096, 256, 4352; FS = 320e6
p = E.EHTParams(mcs=13, gi_us=.8); b = E.band(p); DT = (b.data_tones % N); PT = (b.pilot_tones % N); KM = E.kmod(12)
def syn(X):                       # (ns, N) tones in FFT order -> samples
    x = np.fft.ifft(X, axis=1, norm='ortho'); return np.concatenate([x[:, -G:], x], 1).ravel()
def adj(y):
    y = y.reshape(-1, S); z = y[:, G:].copy(); z[:, -G:] += y[:, :G]; return np.fft.fft(z, axis=1, norm='ortho')
def body(y): return np.fft.fft(y.reshape(-1, S)[:, G:], axis=1, norm='ortho')
def cg(op, rhs, it=25, tol=1e-9):
    x = np.zeros_like(rhs); r = rhs.copy(); q = r.copy(); rs = np.vdot(r, r).real; r0 = rs
    for _ in range(it):
        if rs <= tol*r0: break
        A = op(q); a = rs/np.vdot(q, A).real; x += a*q; r -= a*A; n = np.vdot(r, r).real; q = r+n/rs*q; rs = n
    return x
def ls(x, tones=DT, pil=None):    # best tones (least squares over the whole time, CP included)
    P = np.zeros((len(x)//S, N), complex)
    if pil is not None: P[:, PT] = pil
    def ext(d): X = np.zeros((len(d), N), complex); X[:, tones] = d; return X
    d = cg(lambda d: adj(syn(ext(d)))[:, tones], adj(x-syn(P))[:, tones]); X = ext(d)+P; return X
def db(v): return float(10*np.log10(max(v, 1e-30)))
def nm(s, x, a=0, z=None): s = s[a:z]; x = x[a:z]; return db((abs(s-x)**2).sum()/(abs(x)**2).sum())
def pilots(ns): return E.pilot_values(p, ns)
def nmg(s, x, a=0, z=None): s = s[a:z]; x = x[a:z]; c = np.vdot(s, x)/np.vdot(s, s); return nm(c*s, x)
def bl(rng, n, B): f = np.fft.fftfreq(n, 1/FS); x = np.fft.ifft(np.fft.fft(rng.normal(size=n)+1j*rng.normal(size=n))*(abs(f) < B/2)); return x/np.sqrt((abs(x)**2).mean())
