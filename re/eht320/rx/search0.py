import numpy as np, sys, itertools
from oracle import *
z = np.load(sys.argv[1]); psdu_len = int(sys.argv[2])
Dm = z['Dm']
nsym = Dm.shape[0]
p0 = E.EHTParams(mcs=0, gi_us=0.8)
b = E.band(p0)
g = E.gamma_vec(E.EHTParams(gamma_on_data=True))
dt = b.data_tones + 2048
for gam in (True, False):
    d = Dm * (g if gam else 1)
    assert np.isfinite(d[:, dt]).all() and (np.abs(d[:, dt])>0).all()
    lab = (d[:, dt].real > 0).astype(np.uint8)[..., None]
    print('gamma', gam, ' frac |Re|>|Im|', np.mean(np.abs(d[:, dt].real) > np.abs(d[:, dt].imag)))
    res = []
    for seg_mode, mult, order, tmap, dtm in itertools.product(['he', 'deparse'], [1, 2], ['ascending', 'descending'], ['forward', 'inverse', 'none'], [20]):
        if seg_mode == 'deparse' and mult > 1: continue
        p = E.EHTParams(mcs=0, gi_us=0.8, seg_mode=seg_mode, seg_chunk_mult=mult, seg_order=order, tone_map=tmap, dtm_override=dtm, gamma_on_data=gam)
        s, pl = score(lab[:nsym], psdu_len, p)
        res.append((s.mean(), seg_mode, mult, order, tmap, dtm, np.round(s, 2)))
    res.sort(key=lambda t: -t[0])
    for r in res[:6]: print('  %.3f' % r[0], r[1:6], r[6])
print('plan', {k: v for k, v in pl.items() if k in ('ncw','L','nshrt','npunc','nrep','npld','navbits','nsym','a')})
