"""lastsym2.py: EVM of each data symbol on its own; channel from the other symbols; then where in the last symbol it goes wrong."""
import sys, numpy as np
sys.path.insert(0, 'model')
import iqtest as T, eht_sel as E, rxlib as R, ppdu as PP
p = E.EHTParams(mcs=0, gi_us=0.8); b = E.band(p); X = E.encode(T.air_psdu(T.hdr0, 1039), p)['X']
tones = np.sort(np.concatenate([b.data_tones, b.pilot_tones]) + 2048); db = lambda v: round(float(10*np.log10(v)), 1)
for fn in sys.argv[1:]:
    Y = T.raw_syms(fn, 5); print(fn, Y.shape)
    if not len(Y): continue
    for tag, use in (('channel from sym 0-3', [0, 1, 2, 3]), ('sym 0-2', [0, 1, 2])):
        ev = []
        for y in Y:
            A = np.zeros(4096, complex)
            for s in range(0, len(tones), 8):
                k = tones[s:s+8]; kk = tones[max(0, s-4):s+12]; x = X[use][:, kk]; A[k] = np.vdot(x.ravel(), y[use][:, kk].ravel())/np.vdot(x.ravel(), x.ravel())
            e = []
            for n in range(5):
                c = np.vdot(A[tones]*X[n, tones], y[n, tones])/np.sum(abs(A[tones]*X[n, tones])**2); r = y[n, tones]-c*A[tones]*X[n, tones]; e.append(np.sum(abs(r)**2)/np.sum(abs(A[tones]*X[n, tones])**2))
            ev.append(e)
        print(' ', tag, 'EVM per symbol', [db(v) for v in np.mean(ev, 0)])
    # last symbol: sign agreement with the model by tone, per PPDU, and between PPDUs
    y = Y[:, 4][:, tones]/A[tones]; hard = np.sign(y.real); m = np.sign(X[4, tones].real)
    ag = (hard*m > 0).reshape(len(Y), -1); print('  last sym: sign agreement with model per PPDU', ag.mean(1).round(2)[:18], ' |y| spread', round(float(np.std(abs(y))/np.mean(abs(y))), 2), 'Im/Re power', db((y.imag**2).mean()/(y.real**2).mean()))
    print('  agreement by 1/16 of tones', [round(float(v), 2) for v in ag[:, :len(tones)//16*16].reshape(len(Y), 16, -1).mean((0, 2))])
    c = np.corrcoef(hard); print('  PPDU-PPDU hard-bit agreement (first 6)', ((c[:6, :6]+1)/2).round(2).tolist())
    # power around the end
    d, sn = R.load(fn); q = PP.good_ppdus(sn, 25)[:4]
    for si, t0, snr in q:
        x = sn[si]; t = t0+44*320+256+2048; print('  power per 0.8 us from start of last symbol', [db((abs(x[t+4*4352+i*256:t+4*4352+(i+1)*256])**2).mean()+1e-9) for i in range(20)])
