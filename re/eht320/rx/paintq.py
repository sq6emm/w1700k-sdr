"""paintq.py: painted one-symbol frames at several TX powers: on/off contrast, EVM and QAM decisions against the known payload; plot."""
import sys, numpy as np
sys.path.insert(0, 'model')
import iqtest as T, eht_sel as E, ppdu as PP, rxlib as R
_load = R.load
def load(fn):
    d, sn = _load(fn); x = np.concatenate([v-v.mean() for v in sn]); pw = (abs(x[:len(x)//320*320])**2).reshape(-1, 320).mean(1); g = 0.19/np.sqrt(np.median(pw[pw > np.quantile(pw, .98)/8]))
    return d, [(v-v.mean())*g for v in sn]
R.load = load; db = lambda v: round(float(10*np.log10(v+1e-15)), 1); out = {}
for body, mcs, L in (('mcs9_1', 9, None), ('mcs9_1_sq', 9, None), ('mcs10_1', 10, None)):
    p = E.EHTParams(mcs=mcs, gi_us=0.8); b = E.band(p); dt = b.data_tones+2048; pb = open(f'out/pb_{body}.bin', 'rb').read(); fr = T.hdr0[:26]+pb
    n = len(fr)+4+4; L = (len(b.data_tones)*{9: 8, 10: 10}[mcs]*{9: 5/6, 10: 3/4}[mcs]-16)//8
    X = E.encode(T.air_psdu(fr, int(L)), p)['X']; X0 = X[0]; mask = np.load(f'out/pb_{body}_mask.npy').astype(bool); lv = np.unique(np.round(X0[dt].real, 5)); 
    for v in ('0', '-22', '-28'):
        fn = f'vec/vec_pw{v}_{body}.npz'; d, sn = R.load(fn); Pn = []; ev = []; se = []
        for si, t0, snr in PP.good_ppdus(sn, 15):
            x = sn[si]; t = t0+44*320
            if t+2304+4352+64 > len(x): continue
            G = R.eht_sym(x, t, 256, 2048); g = np.zeros(4096); g[0::2] = abs(G)**2*2; g[1:-1:2] = .5*(g[0:-2:2]+g[2::2]); Y = R.eht_sym(x, t+2304, 256, 4096)
            q = abs(Y[dt])**2/np.maximum(g[dt], 1e-12); Pn.append(q)
            Eq = np.zeros(len(dt), complex); W = np.zeros(len(dt))
            for s in range(0, len(dt), 24):
                kk = dt[s:s+24]; u = np.linspace(-1, 1, len(kk)); M = np.stack([X0[kk], X0[kk]*u], 1); c = np.linalg.lstsq(M, Y[kk], rcond=None)[0]; h = c[0]+c[1]*u; Eq[s:s+24] = Y[kk]/h; W[s:s+24] = abs(h)**2
            r = abs(Eq-X0[dt])**2; ev.append((r*W).sum()/((abs(X0[dt])**2*W).sum())); near = lambda z: lv[np.argmin(abs(z[:, None]-lv[None]), 1)]
            ok = (abs(near(Eq.real)-X0[dt].real) < 1e-3) & (abs(near(Eq.imag)-X0[dt].imag) < 1e-3); se.append(1-ok.mean())
        if not Pn: print(fn, 'no PPDUs'); continue
        Pn = np.array(Pn); con = [q[mask].mean()/q[~mask].mean() for q in Pn]; med = np.median(Pn, 0); out[f'{body}|{v}'] = med; mod = db((abs(X0[dt][mask])**2).mean()/(abs(X0[dt][~mask])**2).mean())
        print(f'{body:10s} PWRTAB {v:>4s}: {len(Pn)} PPDUs contrast {db(np.median(con))} dB (robust: medians {db(np.median(med[mask])/np.median(med[~mask]))}; model {mod})  EVM {db(np.median(ev))} (best {db(min(ev))}) wrong QAM points {np.median(se):.3f}', flush=True)
    out[body+'|dt'] = dt; out[body+'|model'] = abs(X0[dt])**2
np.savez('out/paintq.npz', **out)
