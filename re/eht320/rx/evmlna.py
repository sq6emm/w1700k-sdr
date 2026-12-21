import numpy as np
import iqtest as T, rxlib as R, ppdu as P, eht_sel as E
US = R.US
p = E.EHTParams(mcs=0, gi_us=0.8); b = E.band(p)
X = E.encode(T.air_psdu(T.hdr0, 1039), p)['X']
tones = np.sort(np.concatenate([b.data_tones, b.pilot_tones]) + 2048)
def evm(Y, blk=16):
    res = sig = 0
    for q in range(Y.shape[0]):
        for s in range(0, len(tones), blk):
            k = tones[s:s + blk]; y = Y[q][:, k].ravel(); x = X[:, k].ravel(); a = np.vdot(x, y) / np.vdot(x, x)
            res += np.sum(np.abs(y - a * x) ** 2); sig += np.sum(np.abs(a * x) ** 2)
    return 10 * np.log10(res / sig)
for tag in ['evm_lna0', 'evm_lna2', 'evm_lna4', 'fbufev_uc996']:
    fn = f'vec/vec_{tag}.npz'
    Y = T.raw_syms(fn, 5)
    d, snaps = R.load(fn)
    pp = [(si, t0) for si, t0, snr in P.good_ppdus(snaps, 25)]
    seg = np.concatenate([snaps[si][t0:t0 + int(119.2 * US)] for si, t0 in pp])
    allx = np.concatenate(snaps)
    I, Q = np.abs(seg.real), np.abs(seg.imag); m = max(I.max(), Q.max())
    mall = max(np.abs(allx.real).max(), np.abs(allx.imag).max())
    cnt = lambda v, t: np.mean(v >= t)
    top = np.sort(np.concatenate([I, Q]))[-8:] * 8191
    print(f'{tag:12s}: PPDUs {len(pp)}  EVM {evm(Y):5.1f} dB  PPDU rms {np.sqrt(np.mean(np.abs(seg)**2)):.3f}  PPDU max|I|,|Q| {m:.3f} ({m*8191:.0f} cnt)  capture max {mall:.3f}  '
          f'frac >=0.99*max {cnt(np.concatenate([I,Q]), 0.99*m):.1e}  >=0.9*max {cnt(np.concatenate([I,Q]), 0.9*m):.1e}  PAPR(|x|) {20*np.log10(np.abs(seg).max()/np.sqrt(np.mean(np.abs(seg)**2))):.1f} dB')
    print('     top 8 |I|/|Q| counts in PPDUs:', np.round(top).astype(int), ' L-LTF SNR median %.1f dB' % np.median([s for _, _, s in P.good_ppdus(snaps, 25)]))
    h, e = np.histogram(np.concatenate([I, Q]), bins=20, range=(0.5 * m, m))
    print('     histogram |I|,|Q| from 0.5 max to max:', h)
