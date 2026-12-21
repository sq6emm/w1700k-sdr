import numpy as np, sys
sys.path.insert(0, '/work/ehtmodel')
import eht_sel as E
z = np.load(sys.argv[1]); coded = np.load(sys.argv[2])
p = E.EHTParams(mcs=0, gi_us=0.8, gamma_on_data=False)
b = E.band(p); dt = b.data_tones
slot, _ = E.symbol_layout(p)
lab = np.zeros((5, len(dt)), np.uint8); lab[:, slot] = coded.reshape(5, -1)
D = z['Dm'][:4, dt + 2048]; r = D * (2.0 * lab[:4] - 1)
HH = z['H'] if z['H'].ndim == 1 else z['H'].mean(0)
H = np.abs(HH[dt + 2048])
for q in (50, 90):
    s = H > np.percentile(H, q)
    x = r[:, s]
    print(f'|H|>p{q}: Re(r) pct 1/5/25/50/75/95/99:', np.round(np.percentile(x.real, [1, 5, 25, 50, 75, 95, 99]), 2), ' |Im| p50/p95', np.round(np.percentile(np.abs(x.imag), [50, 95]), 2))
# per-tone consistency: std over symbols of Re r, vs mean
m = r.real.mean(0); sd = r.real.std(0)
s = H > np.percentile(H, 50)
print('per-tone mean Re r pct 5/50/95', np.round(np.percentile(m[s], [5, 50, 95]), 2), '  per-tone std over 4 symbols p50', np.round(np.median(sd[s]), 3))
# neighbouring tones: is the per-tone gain smooth? ratio m(k+1)/m(k)
