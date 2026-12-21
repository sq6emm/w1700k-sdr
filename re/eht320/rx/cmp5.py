import numpy as np, sys
sys.path.insert(0, '/work/ehtmodel')
import eht_sel as E
p = E.EHTParams(mcs=0, gamma_on_data=False); b = E.band(p); dt = b.data_tones + 2048
A = np.load('out/eq_mcs0gi08_996.npz'); B = np.load('out/eq_mcs0_996.npz')
da = A['Dm'][:, dt]; db = B['Dm'][:, dt]
ha = da.real > 0; hb = db.real > 0
w = np.minimum(np.abs(da.real), np.abs(db.real))
rel = w > np.percentile(w, 50)
print('coded-bit (tone) disagreement per symbol, all tones:', (ha != hb).mean(1).round(3), ' reliable half:', [round(((ha != hb) & rel)[n].sum() / rel[n].sum(), 3) for n in range(5)])
# per 20 MHz block disagreement in symbol 2 (reliable)
for n in range(5):
    print(' sym', n, [round(((ha[n] != hb[n]) & rel[n])[(b.data_tones >= -2048 + 256*j) & (b.data_tones < -2048 + 256*(j+1))].mean(), 2) for j in range(16)])
