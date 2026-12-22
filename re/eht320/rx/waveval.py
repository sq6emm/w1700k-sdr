"""waveval.py: the arbitrary-waveform symbols as received. The channel comes from the OTHER captures (never from the one judged),
then only a gain, phase and delay are fitted per PPDU."""
import numpy as np, sys
sys.path.insert(0, 'model')
import eht_sel as E, ppdu as PP, rxlib as R
p = E.EHTParams(mcs=10, gi_us=.8); b = E.band(p); tones = np.sort(np.concatenate([b.data_tones, b.pilot_tones]))+2048; dt = b.data_tones+2048; k = np.arange(4096)-2048
I = lambda X: np.fft.ifft(np.fft.ifftshift(X, axes=-1), axis=-1)*64; db = lambda v: float(10*np.log10(v)); names = ['chirp', 'qpsk200', 'noise']; Y = {}; Z = {n: np.load(f'out/wv10_{n}.npz') for n in names}
for n in names:
    d, sn = R.load(f'vec/vec_wv10_{n}.npz'); xx = np.concatenate([v-v.mean() for v in sn]); pw = (abs(xx[:len(xx)//320*320])**2).reshape(-1, 320).mean(1); g = .19/np.sqrt(np.median(pw[pw > np.quantile(pw, .98)/8])); sn = [(v-v.mean())*g for v in sn]
    out = []
    for si, t0, snr in PP.good_ppdus(sn, 15):
        t = t0+44*320+2304
        if t+4352+64 < len(sn[si]): out.append(R.eht_sym(sn[si], t, 256, 4096))
    Y[n] = np.array(out); print(n, 'PPDUs', len(out))
def align(Y, ref, w):                                # delay + phase of each row to ref
    o = []
    for y in Y:
        c = y*np.conj(ref)*w; d = max(np.linspace(-4, 4, 321), key=lambda d: abs(np.sum(c*np.exp(2j*np.pi*k*d/4096)))); r = np.exp(2j*np.pi*k*d/4096); o.append(y*r*np.exp(-1j*np.angle(np.sum(c*r))))
    return np.array(o)
def chan(n):
    X = Z[n]['X']; m = np.zeros(4096); m[tones] = 1; Ya = Y[n]; Ya = align(Ya, Ya[0], m); y = np.median(Ya.real, 0)+1j*np.median(Ya.imag, 0); W = 25; c = lambda v: np.convolve(v, np.ones(W), 'same'); return c(y*np.conj(X)*m)/(c(abs(X)**2*m)+1e-9)
H = {n: chan(n) for n in names}; res = {}
for n in names:
    oth = [H[o] for o in names if o != n]; m = np.zeros(4096); m[tones] = 1
    h0 = align(np.array(oth), oth[0], m*abs(oth[0])); h = h0.mean(0); X, x, xa = Z[n]['X'], Z[n]['x'], Z[n]['xa']; e1 = []; e2 = []; e3 = []; keep = []
    wien = np.conj(h)/(abs(h)**2+(.03*np.median(abs(h[tones])))**2)*m
    for y in align(Y[n], h*X, m):
        eq = y*wien; c = np.vdot(X[dt], eq[dt])/np.vdot(X[dt], X[dt]); eq /= c; e1.append((abs(eq[dt]-X[dt])**2).sum()/(abs(X[dt])**2).sum())
        r = I(eq); a = np.vdot(x, r)/np.vdot(x, x); e2.append((abs(r-a*x)**2).sum()/(abs(a*x)**2).sum()); a = np.vdot(xa, r)/np.vdot(xa, xa); e3.append((abs(r-a*xa)**2).sum()/(abs(a*xa)**2).sum()); keep.append(r)
    i = int(np.argsort(e2)[len(e2)//2]); res[n] = keep[i]; line = f'{n:8s}: received against what the frame encodes: tones {db(np.median(e1)):.1f} dB, time {db(np.median(e3)):.1f} dB; against the wanted waveform, time: median {db(np.median(e2)):.1f}, best {db(min(e2)):.1f} dB (model {db((lambda a: (abs(xa-a*x)**2).sum()/(abs(a*x)**2).sum())(np.vdot(x, xa)/np.vdot(x, x))):.1f})'
    if n == 'qpsk200':
        ns = int(Z[n]['ns']); f = np.abs(k)/(ns/2); al = .25; g = np.where(f < 1-al, 1, np.where(f > 1+al, 0, np.cos(np.pi/4*(np.clip(f, 1-al, 1+al)-1+al)/al)))
        def sym(v): S = np.fft.fftshift(np.fft.fft(v))*g; F = np.zeros(ns, complex); np.add.at(F, k % ns, S); return np.fft.ifft(F)
        a = sym(x); q = [sym(v) for v in keep]; ber = [np.mean((np.sign((v*np.exp(-1j*np.angle(np.vdot(a, v)))).real) != np.sign(a.real)) | (np.sign((v*np.exp(-1j*np.angle(np.vdot(a, v)))).imag) != np.sign(a.imag))) for v in q]
        line += f'; QPSK symbol errors {np.mean(ber):.4f} over {len(ber)} x {ns} symbols'; v = q[i]; res['qsym'] = v/(np.vdot(a, v)/np.vdot(a, a)); res['qref'] = a
    print(line, flush=True); res[n+'_x'] = x
np.savez('out/waveval.npz', **res)
