"""eq.py CAPTURE OUT.npz: channel estimate from L-LTF + EHT-LTF, equalise data, average over PPDUs."""
import numpy as np, sys
from ppdu import *

def cp_quality(x, start, N, G):
    a = x[start:start+G]; b = x[start+N:start+N+G]
    return abs(np.vdot(a, b))/np.sqrt(np.vdot(a,a).real*np.vdot(b,b).real+1e-30)

from signs import viterbi_signs
import eht_sel as E
_B = E.band(E.EHTParams())
OCC = np.sort(np.concatenate([_B.data_tones, _B.pilot_tones])) + 2048


def heff(YL, HL, m, ltf, mode='viterbi'):
    """H_eff on all 4096 bins.  Only the model's occupied tones get a value (others 0)."""
    Hi = interp_h(HL, m)
    r = YL / Hi
    if ltf == '2x':
        ev = OCC[OCC % 2 == 0]
        if mode == 'viterbi':
            s = viterbi_signs(YL[ev], r[ev], ev)
        else:
            s = np.sign(r[ev].real)
        He = np.zeros(4096, complex)
        He[ev] = YL[ev] / s
        od = np.arange(1, 4095, 2)
        a, b = He[od - 1], He[od + 1]
        na, nb = (a != 0).astype(float), (b != 0).astype(float)
        He[od] = (a + b) / np.maximum(na + nb, 1)
        return He, r[ev]
    k = OCC
    s = viterbi_signs(YL[k], r[k], k) if mode == 'viterbi' else np.sign(r[k].real)
    He = np.zeros(4096, complex)
    He[k] = YL[k] / s
    return He, r[k]

def run(fn, ref_idx=None, qmin=0.95):
    R = extract(fn)
    c = R['cfg']
    d, snaps = load(fn)
    P = len(R['pp'])
    # per-symbol CP quality
    Q = np.zeros((P, c['nsym'] + 1))
    for i, (si, t0, snr) in enumerate(R['pp']):
        x = snaps[si]
        tl = t0 + 44*US
        if c['ltf'] == '4x':
            Q[i, 0] = cp_quality(x, tl, 4096, 1024); td = tl + 5120
        else:
            Q[i, 0] = cp_quality(x, tl, 2048, 256); td = tl + 2304
        for n in range(c['nsym']):
            Q[i, n+1] = cp_quality(x, td + n*(c['gi']+4096), 4096, c['gi'])
    print('CP quality per PPDU [LTF, data...]:')
    for i in range(P): print('  ', R['pp'][i][:2], np.round(Q[i], 3))
    okltf = Q[:, 0] >= qmin
    # channel: average H_eff over PPDUs with good LTF (after per-PPDU phase alignment to the first good)
    Hs, rs = [], []
    for i in np.flatnonzero(okltf):
        He, r = heff(R['Y_ltf'][i], R['H_L'][i], R['mask'], c['ltf'])
        Hs.append(He); rs.append(r)
    rs = np.array(rs)
    print('EHT-LTF / L-LTF ratio: frac |Re|>|Im| =', np.mean(np.abs(rs.real) > np.abs(rs.imag)),
          ' median |Im/Re| =', np.median(np.abs(rs.imag/rs.real)))
    # data per PPDU, equalised with its own H_eff, phase-corrected per symbol (BPSK: mod pi; for QAM use pilots later)
    Ds, W = [], []
    for j, i in enumerate(np.flatnonzero(okltf)):
        D = np.zeros_like(R['Y_data'][i])
        nz = Hs[j] != 0
        D[:, nz] = R['Y_data'][i][:, nz] / Hs[j][nz]
        Ds.append(D); W.append(Q[i, 1:] >= qmin)
    return dict(R=R, Q=Q, H=np.array(Hs), D=np.array(Ds), W=np.array(W), ratio=rs)

if __name__ == '__main__':
    fn, out = sys.argv[1], sys.argv[2]
    r = run(fn)
    D, W = r['D'], r['W']
    # align each PPDU's per-symbol common phase to the weighted mean of the first one (robust: via pilots-free BPSK/any: use correlation with PPDU 0)
    ref = None
    for i in range(len(D)):
        if W[i].all(): ref = i; break
    if ref is None: ref = 0
    Da = np.zeros_like(D)
    for i in range(len(D)):
        for n in range(D.shape[1]):
            ph = np.vdot(D[ref, n], D[i, n]); Da[i, n] = D[i, n] * np.exp(-1j*np.angle(ph))
    Wf = W[:, :, None].astype(float)
    Dm = (Da * Wf).sum(0) / np.maximum(Wf.sum(0), 1)
    # EVM of individual vs mean
    np.savez(out, Dm=Dm, D=D, W=W, H=r['H'], Q=r['Q'], pp=np.array([p[:2] for p in r['R']['pp']]),
             ratio=r['ratio'], pre=r['R']['pre'], H_L=r['R']['H_L'], Y_ltf=r['R']['Y_ltf'])
    print('saved', out, 'n ppdus', len(D), 'weights per symbol', W.sum(0))
