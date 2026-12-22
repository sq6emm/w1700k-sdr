"""residual.py: what does the EVM residual look like?  (known MCS0 data)"""
import sys, numpy as np
sys.path.insert(0, 'model')
import iqtest as T, eht_sel as E
p = E.EHTParams(mcs=0, gi_us=0.8); b = E.band(p); X = E.encode(T.air_psdu(T.hdr0, 1039), p)['X']
tones = np.sort(np.concatenate([b.data_tones, b.pilot_tones]) + 2048); db = lambda v: round(float(10*np.log10(v)), 1)
fn = sys.argv[1]; Y = T.raw_syms(fn, 5); P = len(Y); print(fn, Y.shape)
# align PPDUs: common phase and delay vs PPDU 0
k = tones - 2048
for q in range(1, P):
    c = Y[q][:, tones]*np.conj(Y[0][:, tones]); best = max(np.linspace(-3, 3, 241), key=lambda d: abs(np.sum(c*np.exp(2j*np.pi*k*d/4096))))
    r = np.exp(2j*np.pi*(np.arange(4096)-2048)*best/4096); Y[q] = Y[q]*r; Y[q] *= np.exp(-1j*np.angle(np.vdot(Y[0][:, tones], Y[q][:, tones])))
Ya = Y.mean(0); var = Y.var(0)*P/(P-1)
print('PPDU-to-PPDU random part / total:', db(var[:, tones].sum()/(abs(Y[:, :, tones])**2).mean(0).sum()), 'per symbol', [db(var[n, tones].sum()/(abs(Y[:, n, tones])**2).mean(0).sum()) for n in range(5)])
def fit(Y, blk):
    A = np.zeros(4096, complex); d = 0
    for s in range(0, len(tones), blk):
        kk = tones[s:s+blk]; A[kk] = np.vdot(X[:, kk].ravel(), Y[:, kk].ravel())/np.vdot(X[:, kk].ravel(), X[:, kk].ravel())
    N = 5*len(tones); dof = N/(N-len(range(0, len(tones), blk)))
    return A, np.sum(abs(Y[:, tones]-A[tones]*X[:, tones])**2)/np.sum(abs(A[tones]*X[:, tones])**2)*dof
for bl in (1, 2, 4, 8, 16, 32): print(f'  blk {bl:2d}: averaged {db(fit(Ya, bl)[1])} dB   single {db(np.mean([fit(y, bl)[1] for y in Y]))} dB')
A1 = fit(Ya, 1)[0][tones]; h = np.zeros(4096, complex); h[tones] = A1; ir = abs(np.fft.ifft(np.fft.ifftshift(h)))**2; ir /= ir.sum(); o = np.argsort(-ir)[:12]
print('impulse response, strongest taps (sample: share)', [(int(i if i < 2048 else i-4096), round(float(ir[i]), 3)) for i in o], 'energy within +-32:', round(float(ir[:33].sum()+ir[-32:].sum()), 3), 'within +-256', round(float(ir[:257].sum()+ir[-256:].sum()), 3))
A, _ = fit(Ya, 16); Eq = np.zeros((5, 4096), complex); Eq[:, tones] = Ya[:, tones]/A[tones]; R = np.zeros_like(Eq); R[:, tones] = Eq[:, tones]-X[:, tones]
w = np.zeros(4096); w[tones] = abs(A[tones])**2; w /= w.max(); w = np.sqrt(w)
R *= w; rn = np.linalg.norm(R)
for name, Z in (('X', X), ('conj X mirror', np.conj(X[:, (4096-np.arange(4096)) % 4096])), ('X prev sym', np.roll(X, 1, 0)), ('X next sym', np.roll(X, -1, 0))):
    v = []
    for s in range(-2048, 2048):
        z = np.roll(Z, s, 1)*w; t = (R*np.conj(z)).sum(0)[:4096].reshape(-1, 64).sum(1); n2 = (abs(z)**2).sum(0).reshape(-1, 64).sum(1)+1e-9
        v.append((abs(t)**2/n2).sum()/rn**2)
    v = np.array(v); o = np.argsort(-v)[:5]; print(f'  residual explained by shifted {name}: median {np.median(v):.4f}, top', [(int(i-2048), round(float(v[i]), 4)) for i in o])
rt = np.fft.ifft(np.fft.ifftshift(R, axes=1), axis=1); xt = np.fft.ifft(np.fft.ifftshift(X*w, axes=1), axis=1); pw = abs(rt)**2
print('residual in time: kurtosis', round(float((pw**2).mean()/pw.mean()**2), 2), 'by t mod 8', [round(float(pw[:, i::8].mean()/pw.mean()), 2) for i in range(8)], 'by 16ths of symbol', [round(float(v/pw.mean()), 2) for v in pw.reshape(5, 16, 256).mean((0, 2))])
q = np.quantile(abs(xt), [0, .25, .5, .75, .9, .97, 1]); print('residual power by |x| quantile', [round(float(pw[(abs(xt) >= a) & (abs(xt) <= c)].mean()/pw.mean()), 2) for a, c in zip(q, q[1:])])
print('EVM by 20 MHz (avg)', [db((abs(R[:, i:i+256])**2).sum()/((abs(X*w)**2)[:, i:i+256].sum()+1e-9)) for i in range(0, 4096, 256)]); print('gain by 20 MHz', [db((abs(A[i:i+256])**2).mean()+1e-12) for i in range(0, 4096, 256)])
