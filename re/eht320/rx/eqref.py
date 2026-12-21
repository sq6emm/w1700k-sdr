"""eqref.py CAPTURE OUT_PREFIX REF_INDEX: equalise every PPDU with the EHT-LTF channel of PPDU REF,
aligning time/phase by the L-LTF (identical in all PPDUs).  Writes OUT_PREFIX_<i>.npz per PPDU
(single-PPDU eq files compatible with dec0.py)."""
import numpy as np, sys
from eq import *
from eqavg import fit_align
fn, pre, ref = sys.argv[1], sys.argv[2], int(sys.argv[3])
R = extract(fn); c = R['cfg']
He, _ = heff(np.nan_to_num(R['Y_ltf'][ref]), R['H_L'][ref], R['mask'], c['ltf'])
nz = He != 0
HL = R['H_L']; m = R['mask']
k1 = np.arange(-512, 512)
k4 = np.arange(-2048, 2048)
for i in range(len(R['pp'])):
    q = np.zeros(1024, complex); q[m] = HL[i][m] / HL[ref][m]
    w = np.zeros(1024); w[m] = np.abs(HL[ref][m]) ** 2
    a, ph = fit_align(q, w)            # rad per 312.5 kHz tone
    corr = np.exp(-1j * (a / 4 * k4 + ph))
    D = np.zeros((c['nsym'], 4096), complex)
    D[:, nz] = R['Y_data'][i][:, nz] * corr[nz] / He[nz]
    # per-symbol common phase: BPSK -> angle of sum D^2 / 2 (choose branch near 0)
    for n in range(c['nsym']):
        th = np.angle(np.sum(D[n, nz] ** 2 * np.abs(He[nz]) ** 2)) / 2
        D[n] *= np.exp(-1j * th)
    np.savez(f'{pre}_{i}.npz', Dm=D, D=D[None], W=np.ones((1, c['nsym']), bool), H=He[None])
    print(i, R['pp'][i][:2], 'L-LTF align slope %.4f rad/tone phase %.2f' % (a, ph))
