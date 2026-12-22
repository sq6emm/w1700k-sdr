"""evmpow.py FILES: per capture of the known 996 B MCS0 frame: EVM of data symbols 0-3 (the last holds random post-FEC pad),
its random and repeatable parts, and AM-AM/AM-PM."""
import sys, numpy as np
sys.path.insert(0, 'model')
import iqtest as T, eht_sel as E
p = E.EHTParams(mcs=0, gi_us=0.8); b = E.band(p); X = E.encode(T.air_psdu(T.hdr0, 1039), p)['X'][:4]
tones = np.sort(np.concatenate([b.data_tones, b.pilot_tones]) + 2048); k = tones-2048; db = lambda v: round(float(10*np.log10(v+1e-15)), 1)
def fit(Y, bl=16):
    A = np.zeros(4096, complex)
    for s in range(0, len(tones), bl):
        kk = tones[s:s+bl]; u = np.linspace(-1, 1, len(kk)); M = np.stack([X[:, kk], X[:, kk]*u], -1).reshape(-1, 2); c = np.linalg.lstsq(M, Y[:, kk].ravel(), rcond=None)[0]; A[kk] = c[0]+c[1]*u
    return A, abs(Y[:, tones]-A[tones]*X[:, tones])**2, abs(A[tones]*X[:, tones])**2
_load = T.R.load
def load(fn):                                       # burst finder has a fixed threshold: bring the bursts to rms 0.19
    d, sn = _load(fn); x = np.concatenate([v-v.mean() for v in sn]); pw = (abs(x[:len(x)//320*320])**2).reshape(-1, 320).mean(1); g = 0.19/np.sqrt(np.median(pw[pw > np.quantile(pw, .9)/8]))
    return d, [(v-v.mean())*g for v in sn]
T.R.load = load
for fn in sys.argv[1:]:
    Y = T.raw_syms(fn, 5, min_snr=15)
    if len(Y) < 3: print(fn, 'PPDUs', len(Y)); continue
    Y = Y[:, :4]; P = len(Y)
    for q in range(1, P):
        c = Y[q][:, tones]*np.conj(Y[0][:, tones]); d = max(np.linspace(-3, 3, 241), key=lambda d: abs(np.sum(c*np.exp(2j*np.pi*k*d/4096))))
        Y[q] = Y[q]*np.exp(2j*np.pi*(np.arange(4096)-2048)*d/4096); Y[q] *= np.exp(-1j*np.angle(np.vdot(Y[0][:, tones], Y[q][:, tones])))
    Ya = Y.mean(0); A, e, s = fit(Ya); single = [(lambda r: r[1].sum()/r[2].sum())(fit(y)) for y in Y]
    m = np.concatenate([np.full(1, 0), np.arange(0)]); by = [db(e[:, (tones >= i) & (tones < i+512)].sum()/s[:, (tones >= i) & (tones < i+512)].sum()) for i in range(0, 4096, 512)]
    strong = abs(A[tones]) > np.quantile(abs(A[tones]), .5)
    print(f'{fn}: {P} PPDUs, level {db((abs(Ya[:, tones])**2).mean())} dB; EVM single {db(np.median(single))} (best {db(min(single))}), averaged {db(e.sum()/s.sum())}, tones equal weight, stronger half {db(np.median(e.sum(0)[strong]/s.sum(0)[strong])/0.69)}, random part {db((Y.var(0)*P/(P-1))[:, tones].sum()/(abs(Ya[:, tones])**2).sum())}')
    print('    by 40 MHz', by)
    Eq = np.zeros((4, 4096), complex); Eq[:, tones] = Ya[:, tones]/A[tones]; it = lambda V: np.fft.ifft(np.fft.ifftshift(V, axes=1), axis=1); x = it(X); y = it(Eq); n = np.sqrt((abs(x)**2).mean()); x /= n; y /= n
    q = np.quantile(abs(x), [0, .2, .4, .6, .8, .95, 1]); g = [np.vdot(x[t], y[t])/np.vdot(x[t], x[t]) for t in [(abs(x) >= a) & (abs(x) <= c) for a, c in zip(q, q[1:])]]
    print('    gain dB / phase deg against |x|', [f'{20*np.log10(abs(v)):.1f}/{np.degrees(np.angle(v)):.0f}' for v in g], flush=True)
