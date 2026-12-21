import numpy as np, sys
from ppdu import *
import eht_sel as E
fn = sys.argv[1]
r = extract(fn)
print('ppdus', len(r['pp']))
P = np.mean(np.abs(r['Y_data'])**2, axis=(0,1))
Hi = interp_h(r['H_L'][0], r['mask'])
rel = P/np.maximum(np.abs(Hi)**2,1e-12)
b = E.band(E.EHTParams())
occ = np.zeros(4096,bool); occ[b.data_tones+2048]=True; occ[b.pilot_tones+2048]=True
lvl = np.median(rel[occ])
print('median rel power occupied', lvl, 'unoccupied median', np.median(rel[~occ]))
# report bins which disagree
on = rel > lvl*0.1
k = np.arange(-2048,2048)
bad_on = k[on & ~occ]; bad_off = k[~on & occ]
print('energy but model null:', len(bad_on), bad_on[:80])
print('model tone but no energy:', len(bad_off), bad_off[:80])
# null structure around each 80 centre
for c in (-1536,-512,512,1536):
    print(c, ''.join('#' if on[c+j+2048] else '.' for j in range(-8,9)), ' edge lo', ''.join('#' if on[c+j+2048] else '.' for j in range(-506,-494)), ' edge hi', ''.join('#' if on[c+j+2048] else '.' for j in range(494,507)))
