import numpy as np, sys
sys.path.insert(0, '/work/ehtmodel')
import eht_sel as E
z = np.load(sys.argv[1]); coded = np.load(sys.argv[2])
p = E.EHTParams(mcs=0, gi_us=0.8, gamma_on_data=False)
b = E.band(p); dt = b.data_tones + 2048
slot, _ = E.symbol_layout(p)
pl = E.plan(1039, p)
nsym = 5
lab = np.zeros((nsym, len(dt)), np.uint8); lab[:, slot] = coded.reshape(nsym, -1)
D = z['Dm'][:, dt]
hard = (D.real > 0).astype(np.uint8)
# only real coded bits (exclude post-FEC pad)
isreal = np.zeros((nsym, len(dt)), bool)
flat = np.zeros(nsym * len(slot), bool); flat[:pl['navbits']] = True
isreal[:, slot] = flat.reshape(nsym, -1)
mis = (hard != lab) & isreal
a = np.abs(D.real)
print('mismatches', mis.sum(), 'of', isreal.sum())
print('|Re D| at mismatches pct 50/90/99:', np.round(np.percentile(a[mis], [50, 90, 99]), 3), ' overall median', np.round(np.median(a[isreal]), 3))
print('fraction of mismatches with |Re D| > 0.5:', np.mean(a[mis] > 0.5))
pt = mis[:4].sum(0)
print('per-tone mismatch count over 4 symbols: hist', np.bincount(pt, minlength=5))
bad = np.flatnonzero(pt >= 3)
tn = b.data_tones[bad]
print('tones with >=3/4 mismatches:', len(bad))
print(tn[:200])
rel = ((tn + 2048) % 1024) - 512
print('positions rel. to 80 MHz subblock centre:', np.sort(rel)[:200])
# which coded-bit index j within symbol maps to these tones
inv = np.empty(len(slot), int); inv[slot] = np.arange(len(slot))
print('coded bit index j (mod 4 / mod 20 etc):', np.sort(inv[bad])[:100])
