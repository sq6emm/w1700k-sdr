"""an.py CASE_WAVE...: received against the wanted waveform, over the whole time of the PPDU's data part (prefixes, pilot and null tones included).
Channel: one FIR (NT taps) fitted from the bit-exact expected signal s. 'floor' = received minus h*s: receiver noise, other traffic, transmitter distortion."""
import sys; from enc2 import *
from scipy.linalg import solve_toeplitz
from scipy.fft import fft, ifft, next_fast_len
NT, CUT = 192, 96
def xc(a, b, M): return ifft(fft(a, M, workers=8)*np.conj(fft(b, M, workers=8)), workers=8)
def firfit(s, y, ridge=1e-6):
    """h (NT taps, first at -CUT) minimising |y - h*s|^2"""
    M = next_fast_len(len(s)+2*NT); r = xc(s, s, M)[:NT].copy(); r[0] *= 1+ridge; p = xc(y, np.roll(np.r_[s, np.zeros(M-len(s))], -CUT), M)[:NT]; return solve_toeplitz((r, r.conj()), p)
def conv(h, s): M = next_fast_len(len(s)+2*NT); return np.roll(ifft(fft(h, M)*fft(s, M, workers=8), workers=8), -CUT)[:len(s)]
def shiftf(y, d): f = np.fft.fftfreq(len(y)); return ifft(fft(y, workers=8)*np.exp(2j*np.pi*f*d), workers=8)
def bursts(iq, s, S=None):
    """all captures of the whole data part. Placed by what differs from symbol to symbol, so that a periodic signal cannot slip by a symbol"""
    out = []; n = len(s); M = next_fast_len(iq.shape[1]+n); S = S or (4224 if n % 4224 == 0 else 4352); z = s.reshape(-1, S); z = (z-z.mean(0)).ravel()
    for a in iq:
        y = (a[:, 0]+1j*a[:, 1]).astype(np.complex64); y -= y.mean(); c = abs(xc(y, z, M))[:len(y)-n]; k = int(c.argmax()); pk = c[k]/np.median(c); v = y[k:k+n]
        t = y[k+n+800:k+n+3800]; end = len(t) > 1000 and (abs(t)**2).mean() < .12*(abs(v)**2).mean()       # the transmitter is off right after it
        out.append((float(pk) if pk > 12 and end else 0., k, v))
    return out
def align(Y):
    r = Y[0]; o = [r]; F = fft(r); f = np.fft.fftfreq(len(r))
    for y in Y[1:]:
        G = fft(y)*F.conj(); b = G.reshape(-1, len(G)//64*1)[:, :] if False else np.add.reduceat(G, np.arange(0, len(G), len(G)//512)); fb = np.add.reduceat(f, np.arange(0, len(G), len(G)//512))/np.add.reduceat(np.ones(len(G)), np.arange(0, len(G), len(G)//512)); D = np.linspace(-1.5, 1.5, 601); v = abs(np.exp(2j*np.pi*np.outer(D, fb))@b); d = D[v.argmax()]; y = shiftf(y, d); g = np.vdot(y, r)/np.vdot(y, y); o.append(y*g)
    return np.array(o)
def tonepow(e, gi, off=0): X = np.fft.fft(e.reshape(-1, N+gi)[:, gi-off:N+gi-off], axis=1, norm='ortho'); return (abs(X)**2).mean(0)
def go(nm, d='cap'):
    w = np.load(f'w_{nm}.npz'); iq = np.load(f'{d}/c_w_{nm}.npz')['iq']; s = w['s'].astype(complex); x = w['x'].astype(complex); gi = int(w['gi']); c0 = np.vdot(s, x)/np.vdot(s, s); s = s*c0
    b = bursts(iq, s, N+gi); mx = max(v[0] for v in b); b = [v for v in b if v[0] > .5*mx > 0]; q = [v[0] for v in b]; use = [v[2] for v in b]
    if not use: print(nm, 'no match'); return
    fl = [(lambda u: (abs(y-u)**2).sum()/(abs(u)**2).sum())(conv(firfit(s, y), s)) for y in use]; keep = [i for i, v in enumerate(fl) if v < 2*min(fl)]; use = [use[i] for i in keep]
    Y = align(use); m = Y.mean(0); K = len(Y); nv = ((abs(Y-m)**2).sum()/max(K-1, 1))/len(m) if K > 1 else np.nan
    h = firfit(s, m); hs = conv(h, s); hx = conv(h, x); hx = hx*np.vdot(hx, m)/np.vdot(hx, hx); P = (abs(hs)**2).mean(); Px = (abs(hx)**2).mean()
    one = []; onef = []
    for y in Y: hy = firfit(s, y); u = conv(hy, x); u *= np.vdot(u, y)/np.vdot(u, u); one.append((abs(y-u)**2).sum()/(abs(u)**2).sum()); onef.append((abs(y-conv(hy, s))**2).sum()/(abs(conv(hy, s))**2).sum())
    pred = conv(h, s-x); r = m-hx; T = tonepow(r, gi, 8)/tonepow(hx, gi, 8)[DT % N].mean(); pt, dt = PT % N, DT % N; nu = np.setdiff1d(np.arange(N), np.r_[pt, dt, 0]); em = tonepow(m, gi, 8); ref = np.interp(np.arange(N), np.sort(dt), em[np.sort(dt)])
    # equalised to the transmitter: weights every frequency alike (notches limited to -15 dB)
    n = len(m); H = fft(h, n)*np.exp(2j*np.pi*np.fft.fftfreq(n)*CUT); W = H.conj()/(abs(H)**2+np.median(abs(H)**2)*10**-2.7); z = ifft(fft(m)*W);
    print(f"{nm:16s} peak {np.median(q):4.0f}x n{K:2d} | TARGET: model {err(s, x):6.1f}  averaged {db((abs(r)**2).mean()/Px):6.1f}  single shot {db(np.median(one)):6.1f}  equalised {err(z, x):6.1f} | FLOOR (vs expected): averaged {db((abs(m-hs)**2).mean()/P):6.1f} single {db(np.median(onef)):6.1f} noise-only single {db(nv/P):6.1f} equalised {err(z, s):6.1f} | pilot tones / data beside {db(np.median(em[pt]/ref[pt])):5.1f}", flush=True)
    return dict(h=h, m=m, s=s, x=x)
if __name__ == '__main__':
    d = 'cap'
    for a in sys.argv[1:]:
        if a.startswith('dir='): d = a[4:]; continue
        try: go(a, d)
        except FileNotFoundError as e: print(a, 'missing')
