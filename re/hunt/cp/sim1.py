from cplib import *
import json; rng = np.random.default_rng(1); ALL = np.arange(N); R = {}
ns = 48; n = ns*S; t = np.arange(n)
def show(name, x, dense=True):
    x = x/np.sqrt((abs(x)**2).mean()); a = nm(syn(body(x)), x); l = nm(syn(ls(x, ALL)), x); o = [round(a, 1), round(l, 1)]
    if dense: u = x*np.sqrt((3920+64)/N); o += [round(nm(syn(ls(u, DT, pilots(ns))), u), 1)]
    R[name] = o; print(f'{name:52s} body-copy {a:7.1f}  LS {l:7.1f}' + (f'  LS+pilots/nulls {o[2]:6.1f}' if dense else ''), flush=True)
print('CP ONLY (ideal tones); third number: hardware tone plan, pilots and nulls included')
show('noise 306 MHz', bl(rng, n, 306e6)); show('noise 100 MHz', bl(rng, n, 100e6), 0); show('noise 10 MHz', bl(rng, n, 10e6), 0); show('noise 1 MHz', bl(rng, n, 1e6), 0); show('noise 0.2 MHz', bl(rng, n, .2e6), 0)
q = bl(rng, N, 306e6); show('any waveform of period 12.8 us', np.tile(q, n//N+1)[:n]); q3 = bl(rng, N//4, 306e6); show('period 3.2 us', np.tile(q3, n//1024+1)[:n]); q2 = bl(rng, S, 306e6); show('any waveform of period 13.6 us', np.tile(q2, ns)); q4 = bl(rng, 5000, 306e6); show('period 15.6 us (off)', np.tile(q4, n//5000+1)[:n])
c = 2*rng.integers(0, 2, 2047)-1.;
def code(per): i = np.floor((t % per)/per*2047).astype(int); return c[i].astype(complex)
show('2047-chip code, period 12.8 us (159.9 Mchip/s)', code(4096)); show('2047-chip code at 160 Mchip/s', code(2047*2))
print('CW: offset from the 78.125 kHz grid (tones)')
for d in (0, .02, .05, .1, .2, .3, .5): show(f'CW offset {d}', np.exp(2j*np.pi*(100+d)*t/N), 0)
print('grid 1/13.6 us: tones k*73.53 kHz, k = 16 x 100, 100 consecutive k'); show('CW on 1/13.6 us, k=1601', np.exp(2j*np.pi*1601*t/S), 0); ks = np.arange(-1500, 1500); X = np.zeros(S, complex); X[ks] = np.exp(2j*np.pi*rng.random(3000)); show('3000 tones on 1/13.6 us', np.tile(np.fft.ifft(X), ns)); X = np.zeros(256, complex); X[np.arange(-120, 121)] = np.exp(2j*np.pi*rng.random(241)); show('241 tones on 1.25 MHz', np.tile(np.fft.ifft(X), n//256))
print('linear chirps: slope in tones per symbol (78.125 kHz / 13.6 us = 5.745 GHz/s); best and worst start frequency, LS over 48 symbols, theory')
for m in (.25, .5, 1, 2, 3, 5, 8, 10, 15, 17, 20, 34, 100, 1000, 3000, 4352, 4352/2, 4352*3):
    k = m/(N*S); v = []
    ph = np.pi*k*((t % 1e9)**2)
    for f0 in np.arange(16)/16: x = np.exp(1j*(np.pi*k*t*(t-S)+2*np.pi*f0*t/N)); v.append(nm(syn(ls(x, ALL)), x))
    u = m/17; th = db(max((1-abs(np.sinc(u)))/17, 1e-12)); R[f'chirp {m}'] = [round(min(v), 1), round(max(v), 1), round(th, 1)]; print(f'm={m:8.2f} slope {m*5.7445:9.1f} MHz/ms  best {min(v):6.1f} worst {max(v):6.1f}  theory best {th:6.1f}', flush=True)
# general statement: error = (1-Re rho)/17
x = bl(rng, n, 306e6)*np.exp(0j);
print('own OFDM');
def ofdm(nf, cp, used): M = n//(nf+cp)+1; X = np.zeros((M, nf), complex); k = np.arange(-used//2, used//2); X[:, k] = np.exp(1j*np.pi/2*rng.integers(0, 4, (M, used))); y = np.fft.ifft(X, axis=1); return np.concatenate([y[:, -cp:], y], 1).ravel()[:n]
show('OFDM 4096+256 aligned (own data)', ofdm(4096, 256, 3900)); show('OFDM 2048+144', ofdm(2048, 144, 1900)); show('OFDM 4096+288 (LTE-like CP)', ofdm(4096, 288, 3900))
blk = np.concatenate([(lambda q: np.concatenate([q[-G:], q]))(np.exp(1j*np.pi/2*rng.integers(0, 4, N))) for _ in range(ns)]); show('single carrier 320 MBd, 0.8 us CP per 4096 (SC-FDE)', blk);
json.dump(R, open('sim1.json', 'w'))
