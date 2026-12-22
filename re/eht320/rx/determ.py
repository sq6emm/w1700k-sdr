"""determ.py: the deterministic error of data symbols 0-3 (PPDU average, last symbol left out): echo, tone shifts, images, nonlinearity."""
import sys, numpy as np
sys.path.insert(0, 'model')
import iqtest as T, eht_sel as E
p = E.EHTParams(mcs=0, gi_us=0.8); b = E.band(p); enc = E.encode(T.air_psdu(T.hdr0, 1039), p); XF = enc['X']; X = XF[:4]
tones = np.sort(np.concatenate([b.data_tones, b.pilot_tones]) + 2048); db = lambda v: round(float(10*np.log10(v+1e-12)), 1)
print('last-symbol model tones that are zero:', round(float(np.mean(abs(XF[4, tones]) < 1e-9)), 3), ' sym0-3:', float(np.mean(abs(X[:, tones]) < 1e-9)))
fn = sys.argv[1]; Y = T.raw_syms(fn, 5)[:, :4]; P = len(Y); k = tones-2048; print(fn, Y.shape)
for q in range(1, P):
    c = Y[q][:, tones]*np.conj(Y[0][:, tones]); d = max(np.linspace(-3, 3, 241), key=lambda d: abs(np.sum(c*np.exp(2j*np.pi*k*d/4096))))
    Y[q] = Y[q]*np.exp(2j*np.pi*(np.arange(4096)-2048)*d/4096); Y[q] *= np.exp(-1j*np.angle(np.vdot(Y[0][:, tones], Y[q][:, tones])))
Ya = Y.mean(0)
# residual spread: per tone the 4 equalised points
for bl in (1, 2, 4, 8, 16, 32):
    A = np.zeros(4096, complex)
    for s in range(0, len(tones), bl):
        kk = tones[s:s+bl]; A[kk] = np.vdot(X[:, kk].ravel(), Ya[:, kk].ravel())/np.vdot(X[:, kk].ravel(), X[:, kk].ravel())
    n = 4*len(tones); print(f'  blk {bl}: {db(np.sum(abs(Ya[:, tones]-A[tones]*X[:, tones])**2)/np.sum(abs(A[tones]*X[:, tones])**2)*n/(n-len(tones)/bl))} dB')
    if bl == 8: A8 = A
A = A8; w = abs(A); Rr = np.zeros((4, 4096), complex); Rr[:, tones] = Ya[:, tones]-A[tones]*X[:, tones]; Rr *= np.exp(-1j*np.angle(np.where(A == 0, 1, A))); sigw = w*1.0
print('  EVM by 20 MHz', [db((abs(Rr[:, i:i+256])**2).sum()/(abs(A*X)[:, i:i+256]**2).sum()) for i in range(0, 4096, 256)])
print('  Re/Im residual (BPSK axis)', db((Rr.real**2).sum()/(Rr.imag**2).sum()), ' by symbol', [db((abs(Rr[n])**2).sum()/(abs(A*X[n])**2).sum()) for n in range(4)])
null = np.setdiff1d(np.arange(60, 4036), tones); near = null
print('  null tones inside the band: power / data', db((abs(Ya[:, near])**2).mean()/(abs(Ya[:, tones])**2).mean()), 'random part', db((Y[:, :, near].var(0)).mean()/(abs(Ya[:, tones])**2).mean()))
rn = (abs(Rr)**2).sum()
for name, Z in (('X', X), ('conj mirror', np.conj(X[:, (4096-np.arange(4096)) % 4096])), ('prev', np.concatenate([np.zeros((1, 4096)), X[:-1]])), ('next', XF[1:5])):
    v = []
    for s in range(-2048, 2048):
        z = np.roll(Z, s, 1)*w; t = (Rr*np.conj(z)).reshape(4, -1, 64).sum((0, 2)); n2 = (abs(z)**2).reshape(4, -1, 64).sum((0, 2))+1e-12; v.append((abs(t)**2/n2).sum()/rn)
    v = np.array(v); o = np.argsort(-v)[:4]; print(f'  shifted {name}: median {np.median(v):.4f} top', [(int(i-2048), round(float(v[i]), 3)) for i in o])
# time domain: regress full received symbol on model waveform and nonlinear terms, FIR per term
F = lambda v: np.fft.fftshift(np.fft.fft(v, axis=-1), axes=-1); it = lambda V: np.fft.ifft(np.fft.ifftshift(V, axes=-1), axis=-1)
x = it(X); x /= np.sqrt((abs(x)**2).mean()); xe = np.zeros_like(X); xe[:, tones] = X[:, tones]; y = it(A*X); y /= np.sqrt((abs(y)**2).mean())
def lsq(regs, bl=32):
    res = sig = 0
    for s in range(0, len(tones), bl):
        kk = tones[s:s+bl]; M = np.array([r[:, kk].ravel() for r in regs]).T; yy = Ya[:, kk].ravel(); c, *_ = np.linalg.lstsq(M, yy, rcond=None); res += (abs(yy-M@c)**2).sum()*len(yy)/(len(yy)-len(regs)); sig += (abs(yy)**2).sum()
    return db(res/sig)
clip = lambda u, t: np.where(abs(u) > t, t*u/np.maximum(abs(u), 1e-9), u); cliq = lambda u, t: np.clip(u.real, -t, t)+1j*np.clip(u.imag, -t, t)
print('  linear', lsq([X]), ' TX cubic', lsq([X, F(x*abs(x)**2)]), ' TX 3+5', lsq([X, F(x*abs(x)**2), F(x*abs(x)**4)]), ' RX cubic', lsq([X, F(y*abs(y)**2)]), ' RX 3+5', lsq([X, F(y*abs(y)**2), F(y*abs(y)**4)]))
for t in (.5, .7, 1, 1.5, 2): print(f'   clip {t}: TX', lsq([X, F(clip(x, t))]), 'TX-iq', lsq([X, F(cliq(x, t))]), 'RX', lsq([X, F(clip(y, t))]), 'RX-iq', lsq([X, F(cliq(y, t))]))
np.savez('out/determ.npz', Ya=Ya, X=X, A=A, tones=tones)
