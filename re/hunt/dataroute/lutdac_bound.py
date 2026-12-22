"""Offline bound (no hardware): how well can "tone pair -> DPD table, 16 fresh entries per quarter envelope" approximate a random
complex waveform of bandwidth B? Table = linear interpolation in |x|, one table per monotone envelope segment.
free = any complex entry; real = the measured format, gain 1+v/512 (0.5..1.5), any phase."""
import numpy as np
rng = np.random.default_rng(1); fs = 320.0
def run(f0, ent, B, limited, nseg=48, it=300):
    q = int(round(fs/(4*f0))); N = nseg*q; n = np.arange(N)+0.5
    x = np.cos(2*np.pi*f0*n/fs); u = abs(x)*(ent-1); i = np.minimum(u.astype(int), ent-2); w = u-i; s = (n//q).astype(int)
    A = np.zeros((nseg, q, ent))
    for k in range(N): A[s[k], k % q, i[k]] += (1-w[k])*x[k]; A[s[k], k % q, i[k]+1] += w[k]*x[k]
    F = np.fft.fftfreq(N, 1/fs); m = abs(F) <= B/2
    t = np.fft.ifft(np.where(m, rng.normal(size=N)+1j*rng.normal(size=N), 0)).reshape(nseg, q); e = d = 0
    for k in range(nseg):
        a, y = A[k], t[k]*np.sqrt(0.5)/np.sqrt((abs(t)**2).mean())
        g = np.linalg.lstsq(a, y, rcond=1e-6)[0]
        if limited:
            L = np.linalg.norm(a, 2)**2
            best = None
            for r in range(4):
                h = g if r == 0 else np.exp(2j*np.pi*rng.random(ent));
                for _ in range(it):
                    h = h-a.T@(a@h-y)/L; p = np.maximum(abs(h), 1e-9); h = h/p*np.clip(p, .5, 1.5)
                c = np.linalg.norm(a@h-y)**2
                if best is None or c < best: best = c
            e += best
        else: e += np.linalg.norm(a@g-y)**2
        d += np.linalg.norm(y)**2
    return 10*np.log10(e/d)
print('f0 MHz, segment ns, entries -> M words/s needed; NMSE dB for target bandwidth 20/50/100/160/320 MHz')
for f0, ent in ((2.5, 16), (5.0, 16), (1.25, 16), (0.625, 16)):
    seg = 250/f0
    for lim in (0, 1): print(f'{f0:6} {seg:6.0f} {ent:3} {ent*1000/seg+1000/seg:7.0f}', 'real' if lim else 'free', ' '.join(f'{run(f0, ent, B, lim):6.1f}' for B in (20, 50, 100, 160, 320)))
