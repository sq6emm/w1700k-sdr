# bit-exact encoder (scrambler, LDPC 5/6, 4096-QAM, FCS, delimiters) for each class: total error over the whole time, CP and pilots included
from cplib import *; import eht_stream as ST, sys
HDR = bytes([0x88, 1, 0, 0])+bytes([0, 0x11, 0x22, 1, 2, 0xf3])*3+bytes(4)
def enc(X, q=.995, procs=30):
    z = X[:, DT]; m = np.quantile(np.maximum(abs(z.real), abs(z.imag)), q); g = 63/m; r = ST.shape(z*g, p, HDR, procs=procs, sn0=1); Y = np.zeros_like(X); Y[:, DT] = r['points']/g; Y[:, PT] = pilots(len(X))/KM/g; return Y, r['nmse_db'], g
if __name__ == '__main__':
    rng = np.random.default_rng(1); ns = 32; n = ns*S; t = np.arange(n); k = lambda m: m/(N*S); per = np.tile(bl(rng, N, 306e6), n//N+1)[:n]
    flat = np.zeros(N, complex); kk = np.arange(-1950, 1950); flat[kk] = np.exp(1j*np.pi*kk**2/3900); flat = np.tile(np.fft.ifft(flat), n//N+1)[:n]
    C = {'noise 306 MHz': bl(rng, n, 306e6), 'noise 100 MHz': bl(rng, n, 100e6), 'noise 20 MHz': bl(rng, n, 20e6), 'period 12.8 us, noise': per, 'period 12.8 us, flat chirp 305 MHz (FMCW)': flat, 'same x slow chirp m=1': flat*np.exp(1j*np.pi*k(1)*t*(t-S)), 'same x slow chirp m=5': flat*np.exp(1j*np.pi*k(5)*t*(t-S)), 'chirp m=1': np.exp(1j*np.pi*k(1)*t*(t-S)+2j*np.pi*500*t/N), 'chirp m=10': np.exp(1j*np.pi*k(10)*t*(t-S)+2j*np.pi*500*t/N), 'chirp m=100': np.exp(1j*np.pi*k(100)*t*(t-S)), 'CW on grid': np.exp(2j*np.pi*500*t/N), '100 tones on grid': sum(np.exp(2j*np.pi*(int(i)*t/N+rng.random())) for i in rng.choice(kk[abs(kk) > 5], 100, False))}
    for name, x in C.items():
        x = x/np.sqrt((abs(x)**2).mean()); sp = name.startswith(('chirp', 'CW', '100 t')); o = []
        for f in (body, lambda x: ls(x)):
            Y, e, g = enc(f(x), 1 if sp else .995); s = syn(Y); c = np.vdot(s, x)/np.vdot(s, s); o.append((e, nm(c*s, x)));
        F = np.fft.fft(c*s-x); P = db((abs(s*g*KM)**2).mean()*N/3984); H = np.fft.fft((c*s-x).reshape(-1, S), axis=1);
        # error seen in 1 MHz around the wanted instantaneous frequency: matched filter output per symbol
        m = (c*s*x.conj()).reshape(-1, S); lp = m.mean(1); w = np.fft.fft(m*np.hanning(S), axis=1)[:, :14]; print(f'{name:44s} body-copy: tones {o[0][0]:6.1f} total {o[0][1]:6.1f} | LS: tones {o[1][0]:6.1f} total {o[1][1]:6.1f} | mean level vs full {P:6.1f} dB | error density {db((abs(c*s-x)**2).mean()*78125/306e6):6.1f} dBc per 78 kHz | per-symbol matched-filter error {db((abs(lp-lp.mean())**2).mean()/abs(lp.mean())**2):6.1f}', flush=True)
