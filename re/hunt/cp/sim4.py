# two transmitters: A, then B = delayed (D samples) and offset (q tones) sends what is missing. Bit-exact encoder for both.
from cplib import *; from sim3 import enc
rng = np.random.default_rng(3); ns = 28; n = ns*S; t = np.arange(n); a, z = 3*S, (ns-3)*S; x = bl(rng, n, 300e6)
def shift(y, D, q): return np.concatenate([np.zeros(D, complex), y])[:n]*np.exp(2j*np.pi*q*t/N)
def unshift(y, D, q): y = y*np.exp(-2j*np.pi*q*t/N); return np.concatenate([y[D:], np.zeros(D, complex)])
def fd(y, tau): return np.fft.ifft(np.fft.fft(y)*np.exp(-2j*np.pi*np.fft.fftfreq(n, 1/FS)*tau))
def lsB(r, g0=None): return ls(r)
res = {}
for nameA, fA in (('A body-copy', body), ('A least squares', ls)):
    YA, eA, _ = enc(fA(x)); sA = syn(YA); cA = np.vdot(sA[a:z], x[a:z])/np.vdot(sA[a:z], sA[a:z]); sA = cA*sA; r = x-sA; print(f'{nameA}: encoder {eA:.1f} dB, alone {nm(sA, x, a, z):.1f} dB, residual power {db((abs(r[a:z])**2).mean()):.1f}', flush=True)
    for D, q, nt in ((2176, 0, 'half symbol'), (2176, 5, 'half symbol, LO +5 tones'), (256, 0, '0.8 us'), (512, 5, '1.6 us, LO +5'), (1088, 0, '3.4 us'), (0, 0, 'no delay (2 streams, one PPDU)'), (0, 5, 'no delay, LO +5')):
        rr = unshift(r, D, q); I = ls(rr); si = shift(syn(I), D, q); YB, eB, _ = enc(I); sB = shift(syn(YB), D, q); c = np.vdot(sB[a:z], r[a:z])/np.vdot(sB[a:z], sB[a:z]); sB = c*sB
        print(f'   B {nt:32s}: ideal points {nm(sA+si, x, a, z):6.1f} | encoded {nm(sA+sB, x, a, z):6.1f} dB (encoder {eB:.1f}); B power {db((abs(sB[a:z])**2).mean()):.1f} dB rel. A', flush=True); res[nameA, D, q] = (sA, sB)
    # B only fills the CP slots of A (no correction of the encoding error)
sA, sB = res['A least squares', 2176, 5]
print('tolerance (A least squares, half symbol, LO +5):'); base = nm(sA+sB, x, a, z)
print(' phase deg :', [(d, round(nm(sA+sB*np.exp(1j*np.pi*d/180), x, a, z), 1)) for d in (0, 1, 2, 5, 10, 15, 20, 30, 45, 60, 90)])
print(' gain dB   :', [(d, round(nm(sA+sB*10**(d/20), x, a, z), 1)) for d in (-6, -3, -2, -1, 0, 1, 2, 3)])
print(' timing ns :', [(d, round(nm(sA+fd(sB, d*1e-9), x, a, z), 1)) for d in (0, .05, .1, .2, .3, .5, .8, 1, 1.5, 3.125)])
print(' freq Hz   :', [(d, round(nm(sA+sB*np.exp(2j*np.pi*d*(t-n/2)/FS), x, a, z), 1)) for d in (0, 100, 500, 1000, 2000, 5000)], f'(over {(z-a)/FS*1e6:.0f} us)')
# filler of 16 MHz (fc08) or a code-table path instead of B
f = np.fft.fftfreq(n, 1/FS); r = x-sA
for B in (8e6, 16e6, 200e6): F = np.fft.fft(r)*(abs(f) > B/2); print(f' filler of {B/1e6:.0f} MHz, perfect: {nm(x-np.fft.ifft(F), x, a, z):.1f} dB')
# with a -12 dB / -20 dB random transmit error on both, independent and unknown
for e in (-12, -15, -20, -25):
    w = lambda s: s+bl(rng, n, 306e6)*np.sqrt((abs(s)**2).mean()*10**(e/10)); print(f' unknown hardware error {e} dB on each: A alone {nm(w(sA), x, a, z):.1f}, A+B {nm(w(sA)+w(sB), x, a, z):.1f}')
