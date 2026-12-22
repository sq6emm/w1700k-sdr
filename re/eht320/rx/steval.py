"""steval.py NAME...: the long arbitrary waveforms as received: channel from the PPDU's own EHT-LTF (never from the payload), phase and timing from the pilots."""
import sys, numpy as np
NAMES = sys.argv[1:]
sys.path.insert(0, 'model')
import eht_sel as E, ppdu as PP, rxlib as R
k = np.arange(4096)-2048; sg = np.load('out/ltf_sign.npy'); db = lambda v: round(float(10*np.log10(v)), 1)
def smooth(v, w, W): b = np.ones(W); return np.convolve(v*w, b, 'same')/(np.convolve(w, b, 'same')+1e-9)
def ref_channel():
    """channel and per-tone noise from amp_L13 (another transmission, its 84 symbols known)"""
    from ampdec2 import ppdus, sub
    from pbgen import delimiter
    fr, Y = ppdus('L13'); L = 410388; s = b''.join(sub(f, 1) for f in fr); s = (s+delimiter(0)*((L-len(s))//4+1))[:L]; p = E.EHTParams(mcs=13, gi_us=.8); X = E.encode(s, p)['X']; b = E.band(p); T = np.concatenate([b.data_tones, b.pilot_tones])+2048
    x, t0, snr = max(Y, key=lambda q: len(q[0])-q[1]); n = min(83, (len(x)-t0-44*320-2304-64)//4352); y = np.array([R.eht_sym(x, t0+44*320+2304+q*4352, 256, 4096) for q in range(n)]); H0 = (y*np.conj(X[:n])).sum(0)/((abs(X[:n])**2).sum(0)+1e-9); w = np.zeros(4096); w[T] = 1
    for q in range(n):
        c = (y[q]*np.conj(H0*X[q]))[T]; d_ = max(np.linspace(-.5, .5, 101), key=lambda d_: abs(np.sum(c*np.exp(2j*np.pi*k[T]*d_/4096)))); r = np.exp(2j*np.pi*k*d_/4096); y[q] *= r*np.exp(-1j*np.angle(np.sum(c*r[T])))
    H = (y*np.conj(X[:n])).sum(0)/((abs(X[:n])**2).sum(0)+1e-9); N = (abs(y-H*X[:n])**2).mean(0); return smooth(H, w, 3), smooth(N, w, 25)
HR, NR = ref_channel()
for name in NAMES:
    w = np.load(f'out/st_{name}.npz'); mcs, ns = int(w['mcs']), int(w['ns']); L = int(w['psdulen']); p = E.EHTParams(mcs=mcs, gi_us=.8); b = E.band(p); dt, pt = b.data_tones+2048, b.pilot_tones+2048; PV = E.pilot_values(p, ns); x0 = w['x']; W = x0.reshape(ns, 4352)[:, 256:]; TX = np.fft.fftshift(np.fft.fft(W, axis=1), axes=1)/64
    d = np.load(f'vec/amp_st_{name}.npz'); seen = set(); best = None
    for x in d['iq']:
        h = hash(x[:4096].tobytes())
        if h in seen: continue
        seen.add(h); x = x-x.mean(); pw = (abs(x[:len(x)//320*320])**2).reshape(-1, 320).mean(1); x = (x*.19/np.sqrt(np.median(pw[pw > pw.max()/5]))).astype(np.complex64)
        for si, t0, snr in PP.good_ppdus([x], 10):
            n = min(ns, (len(x)-t0-44*320-2304-64)//4352)
            if n < 4: continue
            z = R.eht_sym(x, t0+44*320, 256, 2048)*sg; H2 = smooth(z, abs(sg), 7); H = np.interp(k, k[::2], H2.real)+1j*np.interp(k, k[::2], H2.imag); T = np.concatenate([dt, pt]); c = (H*np.conj(HR))[T]; d_ = max(np.linspace(-6, 6, 481), key=lambda d_: abs(np.sum(c*np.exp(-2j*np.pi*k[T]*d_/4096)))); r = np.exp(2j*np.pi*k*d_/4096); H = HR*r*np.sum(c*np.conj(r[T]))/np.sum(abs(HR[T])**2); g2 = np.sum(abs(H[T])**2)/np.sum(abs(HR[T])**2); y = np.array([R.eht_sym(x, t0+44*320+2304+q*4352, 256, 4096) for q in range(n)]); eq = np.zeros((n, 4096), complex); T = np.concatenate([dt, pt]); reg = (.05*np.median(abs(H[T])))**2
            for q in range(n):
                c = y[q][pt]*np.conj(H[pt]*PV[q]); d_ = max(np.linspace(-1, 1, 101), key=lambda d_: abs(np.sum(c*np.exp(2j*np.pi*k[pt]*d_/4096)))); r = np.exp(2j*np.pi*k*d_/4096); eq[q, T] = ((y[q]*r)[T]*np.conj(H[T])/(abs(H[T])**2+g2*NR[T]))*np.exp(-1j*np.angle(np.sum(c*r[pt])))
            a = np.vdot(TX[:n, dt], eq[:, dt])/np.vdot(TX[:n, dt], TX[:n, dt]); e1 = (abs(eq[:, dt]-a*TX[:n, dt])**2).sum()/(abs(a*TX[:n, dt])**2).sum(); rt = np.fft.ifft(np.fft.ifftshift(eq, axes=1), axis=1)*64; a = np.vdot(W[:n], rt)/np.vdot(W[:n], W[:n]); e2 = (abs(rt-a*W[:n])**2).sum()/(abs(a*W[:n])**2).sum(); by = [db((abs(eq[:, dt[u]]-np.vdot(TX[:n, dt], eq[:, dt])/np.vdot(TX[:n, dt], TX[:n, dt])*TX[:n, dt[u]])**2).sum()/(abs(np.vdot(TX[:n, dt], eq[:, dt])/np.vdot(TX[:n, dt], TX[:n, dt])*TX[:n, dt[u]])**2).sum()) for u in np.array_split(np.arange(len(dt)), 8)]; s = f'  {name}: snr {snr:.0f}, {n} symbols: tones {db(e1)} dB, time {db(e2)} dB, tones by 40 MHz {by}'
            if name == 'qpsk':
                N = ns*4352; M = N*5//8; r5 = np.random.default_rng(5); sy = np.exp(1j*(np.pi/4+np.pi/2*r5.integers(0, 4, M))); f = np.fft.fftfreq(N, 1/320e6); u = abs(f)/100e6; g = np.where(u < .75, 1, np.where(u > 1.25, 0, np.cos(np.pi/4*(np.clip(u, .75, 1.25)-.75)/.25)))
                full = np.zeros(N, complex); v = full.reshape(ns, 4352); v[:n, 256:] = rt/a; F = np.fft.fft(full)*g; S = np.zeros(M, complex); np.add.at(S, np.round(f/320e6*N).astype(int) % M, F); S = np.fft.ifft(S); pos = np.arange(M)*1.6; inn = (pos % 4352 > 256+24) & (pos % 4352 < 4352-24) & (pos < n*4352); er = (np.sign(S.real) != np.sign(sy.real)) | (np.sign(S.imag) != np.sign(sy.imag)); s += f'; QPSK symbol errors {er[inn].mean():.4f} of {inn.sum()} (outside the prefixes)'; keep = S[inn][:6000]
            print(s, flush=True)
            if best is None or (n, -e2) > (best[0], -best[1]): best = (n, e2, rt/a, keep if name == 'qpsk' else 0, x[t0:t0+44*320+2304+n*4352])
    if best: np.savez(f'out/ev_{name}.npz', n=best[0], rt=best[2].astype(np.complex64), sym=best[3], raw=best[4])
