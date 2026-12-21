import numpy as np, sys
sys.path.insert(0, '/work/ehtmodel')
import eht_sel as E
a = np.load('out/eq_mcs0gi08_996.npz'); b = np.load('out/avg_mcs0gi08_996.npz')
dt = E.band(E.EHTParams()).data_tones + 2048
coded = np.load('out/eq_mcs0gi08_996_coded.npy')
p = E.EHTParams(mcs=0, gi_us=0.8, gamma_on_data=False)
slot, _ = E.symbol_layout(p)
lab = np.zeros((5, len(dt)), np.uint8); lab[:, slot] = coded.reshape(5, -1)
for n in range(5):
    da, db = a['Dm'][n, dt], b['Dm'][n, dt]
    print(n, 'corr phase a vs b %.1f deg' % np.degrees(np.angle(np.vdot(da, db))), ' sign agreement', np.mean(np.sign(da.real) == np.sign(db.real)).round(3),
          ' a vs decoded', np.mean((da.real > 0) == lab[n]).round(3), ' b vs decoded', np.mean((db.real > 0) == lab[n]).round(3))
