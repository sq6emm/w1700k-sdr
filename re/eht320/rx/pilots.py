"""pilots.py AVG_OR_EQ.npz MCS: compare received pilot tones with the model's pilot_values for variants."""
import numpy as np, sys, itertools
sys.path.insert(0, '/work/ehtmodel')
import eht_sel as E
z = np.load(sys.argv[1]); mcs = int(sys.argv[2])
p = E.EHTParams(mcs=mcs, gamma_on_data=False)
b = E.band(p); pt = b.pilot_tones + 2048
D = z['Dm'][:, pt]
nsym = D.shape[0]
print('pilot |D| mean %.3f (data-tone |D| mean %.3f)' % (np.mean(np.abs(D)), np.mean(np.abs(z['Dm'][:, b.data_tones + 2048]))))
res = []
for mode, zz in itertools.product(['rotate8', 'fixed'], range(0, 20)):
    pv = E.pilot_values(E.EHTParams(mcs=mcs, pilot_mode=mode, pilot_z=zz), nsym)
    agree = np.mean(np.sign(D.real) == pv)
    res.append((agree, mode, zz))
res.sort(reverse=True)
print('best pilot hypotheses (agreement, mode, z):', res[:5])
# per-subblock / per-pilot pattern of the best
pv = E.pilot_values(E.EHTParams(mcs=mcs, pilot_mode=res[0][1], pilot_z=res[0][2]), nsym)
print('disagreement matrix (sym x pilot) for best:')
for n in range(nsym): print('  ', ''.join('.' if a else 'X' for a in (np.sign(D[n].real) == pv[n])))
print('received signs:')
for n in range(nsym): print('  ', ''.join('+' if v > 0 else '-' for v in D[n].real))
