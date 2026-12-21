"""null-tone floor of the averaged raw data FFT (PPDUs aligned)."""
import numpy as np, sys
sys.path.insert(0, '/work/ehtmodel')
import eht_sel as E
from eqavg import *
fn = sys.argv[1]
R = extract(fn); c = R['cfg']
b = E.band(E.EHTParams())
occ = np.zeros(4096, bool); occ[b.data_tones + 2048] = True; occ[b.pilot_tones + 2048] = True
YL = np.nan_to_num(R['Y_ltf']); YD = R['Y_data']
lt = OCC[OCC % 2 == 0] if c['ltf'] == '2x' else OCC
ref = 0
w = np.zeros(4096); w[lt] = np.abs(YL[ref][lt]) ** 2
k = np.arange(-2048, 2048)
acc = []; single = []
for i in range(len(YD)):
    q = np.zeros(4096, complex); q[lt] = YL[i][lt] / YL[ref][lt]
    a, ph = fit_align(q, w)
    yd = YD[i] * np.exp(-1j * (a * k + ph))
    for n in range(c['nsym']):
        r = np.vdot(YD[ref][n][occ], yd[n][occ]); yd[n] *= np.exp(-1j * np.angle(r))
    acc.append(yd)
acc = np.array(acc)
Ym = acc.mean(0)
for name, Y in (('averaged', Ym), ('single', acc[0])):
    P = np.abs(Y) ** 2
    out = []
    for lo, hi in ((-1035, -1013), (1013, 1035), (-11, 11), (-1538, -1534), (-514, -510), (510, 514), (1534, 1538)):
        nul = np.arange(lo, hi + 1) + 2048
        nb = np.concatenate([np.arange(lo - 40, lo), np.arange(hi + 1, hi + 41)]) + 2048
        nb = nb[occ[nb]]
        out.append('%d..%d: %.1f dB' % (lo, hi, 10 * np.log10(P[:, nul].mean() / P[:, nb].mean())))
    print(fn, name, ' | '.join(out))
P = np.abs(Ym) ** 2
for lo, hi in ((-1045, -1003), (1003, 1045), (-2048, -2030), (2030, 2047)):
    nb = np.arange(lo, hi + 1) + 2048
    ref = np.median(P[:, occ].mean(0))
    print('%d..%d' % (lo, hi), ' '.join('%.0f' % (10 * np.log10(P[:, t].mean() / ref)) for t in nb))
