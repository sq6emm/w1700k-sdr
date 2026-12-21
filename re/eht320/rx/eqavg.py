"""eqavg.py CAPTURE OUT.npz: align all good PPDUs to a reference (they are identical), average the raw
EHT-LTF and data FFTs, then estimate the channel once from the averaged EHT-LTF (signs by Viterbi
against the L-LTF), and equalise the averaged data.  Also keeps per-PPDU aligned data for noise."""
import numpy as np, sys
from eq import *

def fit_align(q, w):
    """q = Y_i / Y_ref on tones; fit exp(j(a k + ph)); weights w."""
    k = np.arange(len(q)) - len(q) // 2
    m = np.flatnonzero(w > 0)
    # slope from adjacent-pair products, phase after
    d = q[m[1:]] * np.conj(q[m[:-1]]) * (np.diff(m) <= 2)
    a = np.angle(np.sum(d * np.sqrt(w[m[1:]] * w[m[:-1]]))) / np.median(np.diff(m))
    ph = np.angle(np.sum(q[m] * np.exp(-1j * a * k[m]) * w[m]))
    return a, ph

if __name__ == '__main__':
    fn, out = sys.argv[1], sys.argv[2]
    R = extract(fn); c = R['cfg']; d, snaps = load(fn)
    P = len(R['pp'])
    Q = np.zeros((P, c['nsym'] + 1))
    for i, (si, t0, snr) in enumerate(R['pp']):
        x = snaps[si]; tl = t0 + 44 * US
        if c['ltf'] == '4x':
            Q[i, 0] = cp_quality(x, tl, 4096, 1024); td = tl + 5120
        else:
            Q[i, 0] = cp_quality(x, tl, 2048, 256); td = tl + 2304
        for n in range(c['nsym']):
            Q[i, n + 1] = cp_quality(x, td + n * (c['gi'] + 4096), 4096, c['gi'])
    good = np.flatnonzero(Q.min(1) >= 0.95)
    print('PPDUs', P, 'all-clean', len(good))
    ref = good[0]
    YL = np.nan_to_num(R['Y_ltf']); YD = R['Y_data']
    lt = OCC[OCC % 2 == 0] if c['ltf'] == '2x' else OCC
    w = np.zeros(4096); w[lt] = np.abs(YL[ref][lt]) ** 2
    k = np.arange(-2048, 2048)
    AL, AD, info = [], [], []
    for i in good:
        q = np.zeros(4096, complex); q[lt] = YL[i][lt] / YL[ref][lt]
        a, ph = fit_align(q, w)
        corr = np.exp(-1j * (a * k + ph))
        yl = YL[i] * corr; yd = YD[i] * corr
        # residual common phase per data symbol vs reference (identical data)
        for n in range(c['nsym']):
            r = np.vdot(YD[ref][n][OCC], yd[n][OCC]); yd[n] *= np.exp(-1j * np.angle(r))
            info.append(np.angle(r))
        AL.append(yl); AD.append(yd)
    AL, AD = np.array(AL), np.array(AD)
    print('residual per-symbol phase after LTF alignment: std %.3f rad' % np.std(info))
    YLm, YDm = AL.mean(0), AD.mean(0)
    He, rr = heff(np.where(np.isnan(R['Y_ltf'][ref]), 0, YLm), R['H_L'][ref], R['mask'], c['ltf'])
    nz = He != 0
    Dm = np.zeros_like(YDm); Dm[:, nz] = YDm[:, nz] / He[nz]
    Dp = np.zeros_like(AD); Dp[:, :, nz] = AD[:, :, nz] / He[nz]
    # noise per tone of the mean, from the spread of the aligned PPDUs
    var = np.var(Dp, axis=0).mean(0) / len(good)
    # LTF noise per even tone
    vl = np.var(AL, axis=0) / len(good)
    snr_ltf = np.where(nz, np.abs(YLm) ** 2 / np.maximum(vl, 1e-30), 0)
    print('EHT-LTF mean SNR per tone percentiles 5/50/95 (dB):', np.round(10 * np.log10(np.percentile(snr_ltf[lt], [5, 50, 95])), 1))
    pw = np.mean(np.abs(Dm[:, OCC]) ** 2)
    print('mean |D|^2 on occupied tones', pw)
    np.savez(out, Dm=Dm, var=var, H=He, Dp=Dp, good=good, pp=np.array([p[:2] for p in R['pp']]), YLm=YLm, Q=Q,
             pre=R['pre'][good], H_L=R['H_L'][good])
    print('saved', out)
