"""symp.py VEC.npz [GI_US]: per data-symbol power of the strongest PPDUs (CP-correlation symbol grid)."""
import sys, numpy as np
d = np.load(sys.argv[1]); X = d['iq'].astype(complex); N = 4096
gi = int(float(sys.argv[2] if len(sys.argv) > 2 else 0.8) * 320); T = N + gi
rows = []
for k in range(len(X) // 524288):
    x = X[k * 524288:(k + 1) * 524288]; x = x - x.mean()
    c = x[:-N] * np.conj(x[N:]); cs = np.convolve(c, np.ones(gi), 'valid')
    pw = np.convolve(np.abs(x[:-N]) ** 2 + np.abs(x[N:]) ** 2, np.ones(gi), 'valid') / 2
    m = np.abs(cs) / (pw + 1e-12)
    m[pw / gi < 0.25 * np.percentile(pw / gi, 99.5)] = 0
    pk = []
    for i in np.flatnonzero(m > 0.85):
        if pk and i - pk[-1] < T // 2:
            if m[i] > m[pk[-1]]: pk[-1] = i
        else: pk.append(i)
    grp, cur = [], pk[:1]
    for i in pk[1:]:
        if abs(i - cur[-1] - T) <= 6: cur.append(i)
        else: grp.append(cur); cur = [i]
    if cur: grp.append(cur)
    for g in grp:
        if len(g) < 2: continue
        Y = [np.fft.fftshift(np.fft.fft(x[p + gi:p + gi + N])) for p in g]
        P = [10 * np.log10(np.mean(np.abs(y) ** 2)) for y in Y]
        rows.append(P)
        print(f'snap {k} @{g[0] / 320:7.1f}us {len(g)} sym: ' + ' '.join(f'{v - max(P):+5.1f}' for v in P))
