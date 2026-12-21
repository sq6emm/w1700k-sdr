"""rx320.py VEC.npz: model-free look at the captured EHT-320 PPDUs (band-1 RX at 320 MS/s).
Finds each PPDU, the 12.8 us symbols by cyclic-prefix correlation, the GI, and per symbol the
4096-bin FFT; checks that the data subcarriers are BPSK (MCS0) by the per-tone phase of y^2."""
import sys, numpy as np
d = np.load(sys.argv[1]); x = d['iq'].astype(np.complex128); x -= x.mean()
N = 4096
gi = int(float(__import__('os').environ.get('GI_US', '3.2')) * 320); T = N + gi
c = x[:-N] * np.conj(x[N:])
cs = np.convolve(c, np.ones(gi), 'valid')
pw = np.convolve(np.abs(x[:-N]) ** 2 + np.abs(x[N:]) ** 2, np.ones(gi), 'valid') / 2
m = np.abs(cs) / (pw + 1e-12)
# local maxima above 0.7, at least T/2 apart
cand = np.flatnonzero(m > 0.9)
pk = []
for i in cand:
    if pk and i - pk[-1] < T // 2:
        if m[i] > m[pk[-1]]:
            pk[-1] = i
    else:
        pk.append(i)
# group into PPDUs: consecutive peaks spaced T +- 8 samples
groups, cur = [], [pk[0]] if pk else []
for i in pk[1:]:
    if abs(i - cur[-1] - T) <= 16:
        cur.append(i)
    else:
        groups.append(cur); cur = [i]
if cur: groups.append(cur)
print('peaks', len(pk), 'groups', [len(g) for g in groups])
groups = [g for g in groups if len(g) >= 3]
res = []
for g in groups:
    cfo = -np.angle(np.sum(cs[g])) / (2 * np.pi * N / 320e6)
    n = np.arange(len(x)); 
    Y = np.array([np.fft.fftshift(np.fft.fft(x[p + gi:p + gi + N] * np.exp(-2j * np.pi * cfo * np.arange(p + gi, p + gi + N) / 320e6))) for p in g])
    P = np.mean(np.abs(Y) ** 2, 0); thr = 0.1 * np.percentile(P, 90); occ = P > thr
    used = np.flatnonzero(occ) - N // 2
    Z = Y[:, occ] ** 2
    coh = np.abs(np.sum(Z / (np.abs(Z) + 1e-12), 0)) / len(Z)
    print(f'PPDU @{g[0] / 320:.1f}us: {len(g)} data-like symbols, spacing ok, CFO {cfo / 1e3:+.1f} kHz, occupied {occ.sum()} tones [{used.min()},{used.max()}], BPSK coherence median {np.median(coh):.2f}')
    res.append((g, Y))
np.savez(sys.argv[1].replace('.npz', '_rx.npz'), **{f'Y{k}': Y for k, (g, Y) in enumerate(res)}, **{f'pk{k}': np.array(g) for k, (g, Y) in enumerate(res)}, gi=gi)
