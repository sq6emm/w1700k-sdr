"""evmdiag.py: where does the -4 dB EVM come from? (fbufev_uc996, MCS0, known X)"""
import numpy as np
import iqtest as T
import eht_sel as E
p = E.EHTParams(mcs=0, gi_us=0.8); b = E.band(p)
X = E.encode(T.air_psdu(T.hdr0, 1039), p)['X']
Y = T.raw_syms('vec/vec_fbufev_uc996.npz', 5)
tones = np.sort(np.concatenate([b.data_tones, b.pilot_tones]) + 2048)
def evm(blk, per_sym):
    res = sig = 0
    for q in range(Y.shape[0]):
        for s in range(0, len(tones), blk):
            k = tones[s:s + blk]
            for n in (range(5) if per_sym else [None]):
                y = (Y[q][n, k] if per_sym else Y[q][:, k]).ravel(); x = (X[n, k] if per_sym else X[:, k]).ravel()
                a = np.vdot(x, y) / np.vdot(x, x); res += np.sum(np.abs(y - a * x) ** 2); sig += np.sum(np.abs(a * x) ** 2)
    return 10 * np.log10(res / sig)
for blk in (1, 4, 16, 64):
    print(f'block {blk:3d} tones: one gain over all 5 symbols {evm(blk, False) if blk > 1 else evm(blk, False):6.1f} dB   gain per symbol {evm(blk, True) if blk > 1 else float("nan"):6.1f} dB')
# PPDU average first (coherent, per-PPDU phase aligned), then fit: separates noise from deterministic error
ref = Y[0]
Ya = np.mean([y * np.exp(-1j * np.angle(np.vdot(ref[:, tones], y[:, tones]))) for y in Y], 0)
for blk in (4, 16):
    res = sig = 0
    for s in range(0, len(tones), blk):
        k = tones[s:s + blk]; y = Ya[:, k].ravel(); x = X[:, k].ravel(); a = np.vdot(x, y) / np.vdot(x, x)
        res += np.sum(np.abs(y - a * x) ** 2); sig += np.sum(np.abs(a * x) ** 2)
    print(f'PPDU-averaged ({len(Y)}), block {blk}: EVM {10*np.log10(res/sig):.1f} dB')
# per tone residual structure: is the error correlated with neighbour symbols (ISI) or data on adjacent tones (ICI)?
k = tones; r = Ya[:, k] - (Ya[:, k] * np.conj(X[:, k])).mean(0) * X[:, k]
for name, z in [('X same tone', X[:, k]), ('X tone+1', X[:, np.minimum(k + 1, 4095)]), ('X tone-1', X[:, k - 1]), ('X prev symbol', np.roll(X[:, k], 1, 0))]:
    c = np.abs(np.vdot(z.ravel(), r.ravel())) / np.linalg.norm(z) / np.linalg.norm(r)
    print(f'  residual correlation with {name}: {c:.3f}')
# memoryless nonlinearity test: regress on FFT(x|x|^2) and FFT(x|x|^4) of the model time-domain symbol
e = E.encode(T.air_psdu(T.hdr0, 1039), p); x = e['x']
ns = 5; L = 256 + 4096
xs = np.array([x[n * L + 256:(n + 1) * L] for n in range(ns)])
F = lambda v: np.fft.fftshift(np.fft.fft(v, axis=-1), axes=-1)
X1 = F(xs); X1 *= np.vdot(X[:, tones].ravel(), X[:, tones].ravel()) / np.vdot(X1[:, tones].ravel(), X[:, tones].ravel())
print('check model x -> X consistency: corr %.4f' % (abs(np.vdot(X1[:, tones].ravel(), X[:, tones].ravel())) / np.linalg.norm(X1[:, tones]) / np.linalg.norm(X[:, tones])))
D3 = F(xs * np.abs(xs) ** 2); D5 = F(xs * np.abs(xs) ** 4)
xn = xs / np.sqrt(np.mean(np.abs(xs) ** 2)); Cl = F(np.where(np.abs(xn) > 1.5, 1.5 * xn / np.abs(xn), xn))   # clipped at 1.5 rms
for name, regs in [('linear', [X]), ('+cubic', [X, D3]), ('+cubic+5th', [X, D3, D5]), ('clip@1.5rms only', [Cl])]:
    res = sig = 0
    for s in range(0, len(tones), 16):
        k = tones[s:s + 16]; y = Ya[:, k].ravel(); M = np.array([r[:, k].ravel() for r in regs]).T
        c, *_ = np.linalg.lstsq(M, y, rcond=None); res += np.sum(np.abs(y - M @ c) ** 2); sig += np.sum(np.abs(y) ** 2)
    print(f'PPDU-averaged, 16-tone blocks, model {name:16s}: residual/total {10*np.log10(res/sig):.1f} dB')
