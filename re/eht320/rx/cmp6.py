import numpy as np, sys
sys.path.insert(0, '/work/ehtmodel')
import eht_sel as E
p = E.EHTParams(mcs=0, gamma_on_data=False); b = E.band(p); dt = b.data_tones + 2048
A = np.load(sys.argv[1])
D, Dm = A['D'][:, :, dt], A['Dm'][:, dt]
hm = Dm.real > 0
rel = np.abs(Dm.real) > np.percentile(np.abs(Dm.real), 30)
for i in range(len(D)):
    # per-PPDU: phase-align to mean per symbol
    out = []
    for n in range(D.shape[1]):
        d = D[i, n] * np.exp(-1j*np.angle(np.vdot(Dm[n], D[i, n])))
        out.append(round(((d.real > 0) != hm[n])[rel[n]].mean(), 3))
    print('ppdu', i, A['pp'][i], 'disagreement vs mean per symbol (reliable tones):', out)
