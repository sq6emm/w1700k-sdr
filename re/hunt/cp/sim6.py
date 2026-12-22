# sim4 with better settings: clip level of A and B chosen, LO offset wide enough for the null gaps, B solved with its own pilots known
from cplib import *; from sim3 import enc
rng = np.random.default_rng(3); ns = 28; n = ns*S; t = np.arange(n); a, z = 3*S, (ns-3)*S; x = bl(rng, n, 300e6)
def shift(y, D, q): return np.concatenate([np.zeros(D, complex), y])[:n]*np.exp(2j*np.pi*q*t/N)
def unshift(y, D, q): y = y*np.exp(-2j*np.pi*q*t/N); return np.concatenate([y[D:], np.zeros(D, complex)])
def fd(y, tau): return np.fft.ifft(np.fft.fft(y)*np.exp(-2j*np.pi*np.fft.fftfreq(n, 1/FS)*tau))
def quiet(X, q): return enc(X, q)
best = None
for qa in (.95, .9, .8):
    YA, eA, _ = quiet(ls(x), qa); sA = syn(YA); sA = sA*np.vdot(sA[a:z], x[a:z])/np.vdot(sA[a:z], sA[a:z]); r = x-sA; print(f'A clip {qa}: encoder {eA:.1f}, alone {nm(sA, x, a, z):.1f}', flush=True)
    for D, q in ((2176, 0), (2176, 30), (256, 30), (512, 30), (0, 30)):
        rr = unshift(r, D, q);
        for qb in (.995, .97, .9):
            I = ls(rr); YB, eB, g = quiet(I, qb); I = ls(rr, DT, pilots(ns)/KM/g); YB, eB, g = quiet(I, qb); s0 = shift(syn(I), D, q); sB = shift(syn(YB), D, q); sB = sB*np.vdot(sB[a:z], r[a:z])/np.vdot(sB[a:z], sB[a:z]); e = nm(sA+sB, x, a, z)
            print(f'   D {D/320:.1f} us, LO +{q} tones, B clip {qb}: ideal B {nm(sA+s0, x, a, z):6.1f} encoded {e:6.1f} dB (encoder {eB:.1f}, B power {db((abs(sB[a:z])**2).mean()):.1f})', flush=True)
            if best is None or e < best[0]: best = (e, sA, sB, (qa, D, q, qb))
e, sA, sB, w = best; print('best', w, round(e, 1))
print(' phase deg :', [(d, round(nm(sA+sB*np.exp(1j*np.pi*d/180), x, a, z), 1)) for d in (0, 5, 10, 15, 20, 30, 45, 90)])
print(' gain dB   :', [(d, round(nm(sA+sB*10**(d/20), x, a, z), 1)) for d in (-6, -3, -2, -1, 0, 1, 2, 3)])
print(' timing ns :', [(d, round(nm(sA+fd(sB, d*1e-9), x, a, z), 1)) for d in (0, .1, .2, .3, .5, .8, 1, 1.5, 3.125)])
for e in (-12, -15, -20, -25):
    q = lambda s: s+bl(rng, n, 306e6)*np.sqrt((abs(s)**2).mean()*10**(e/10)); print(f' unknown hardware error {e} dB on each: A alone {nm(q(sA), x, a, z):.1f}, A+B {nm(q(sA)+q(sB), x, a, z):.1f}')
