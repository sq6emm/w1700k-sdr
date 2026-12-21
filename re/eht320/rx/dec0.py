"""dec0.py EQ.npz CAPTURE PSDU_LEN [k=v ...]: soft-decode the BPSK data with the model layout, then
recover the scrambler keystream against the known MPDU."""
import numpy as np, sys, zlib
from oracle import *
from ldpcdec import Dec
z = np.load(sys.argv[1]); cap = np.load(sys.argv[2]); psdu_len = int(sys.argv[3])
kw = {}
import os
SHORTLLR = float(os.environ.get("SHORTLLR", "100"))
for a in sys.argv[4:]:
    k, v = a.split('='); kw[k] = {'True': True, 'False': False}.get(v, int(v) if v.lstrip('-').isdigit() else (float(v) if v.replace('.', '').isdigit() else v))
kw.setdefault('gi_us', 0.8); p = E.EHTParams(mcs=0, gamma_on_data=False, **kw)
b = E.band(p); dt = b.data_tones + 2048
D, W = z['D'], z['W']
nsym = D.shape[1]
# phase-align to the mean, per symbol, BPSK-aware (mod pi) -> use D^2
Dm = z['Dm']
Da = np.zeros_like(D)
for i in range(len(D)):
    for n in range(nsym):
        Da[i, n] = D[i, n] * np.exp(-1j * np.angle(np.vdot(Dm[n], D[i, n])))
Wf = W[:, :, None].astype(float)
cnt = np.maximum(Wf.sum(0), 1)
mu = (Da * Wf).sum(0) / cnt
var = ((np.abs(Da - mu) ** 2) * Wf).sum(0) / np.maximum(cnt - 1, 1)
# per-tone noise: average over symbols
vt = var.mean(0) / cnt.mean(0) + 1e-6
if (cnt < 2).all():  # single PPDU: noise from the EHT-LTF smoothness is not available; use |H|-based weights
    Hm = np.abs(z['H'][0]) ** 2
    vt = np.where(Hm > 0, np.median(Hm[Hm > 0]) * 1e-3 / np.maximum(Hm, 1e-12), 1)
dd = mu[:, dt]
print('mean SNR per data tone (dB) percentiles 5/50/95:', np.round(10*np.log10(np.percentile(np.abs(dd)**2 / vt[dt], [5, 50, 95])), 1))
llr_tone = -2 * dd.real / vt[dt] / 2           # >0 -> bit 0 (point -1)
llr_tone = np.clip(llr_tone, -50, 50)
pl = E.plan(psdu_len, p)
slot, bitpos = E.symbol_layout(p)
llr = llr_tone[:, slot].reshape(-1)
mp = E.ldpc_maps(pl, p)
code = E.LDPC.get(pl['L'], pl['rate'])
dec = Dec(code.H)
k = mp['k']
U = np.zeros((pl['ncw'], k), np.uint8)
hard_raw = (llr < 0).astype(np.uint8)
nerr = []
CW = []
for i in range(pl['ncw']):
    Lc = np.zeros(code.n)
    Lc[k - mp["shr"][i]:k] = float(kw.pop("_shortllr", 100.0)) if False else SHORTLLR
    sel = mp['tx_cw'] == i
    np.add.at(Lc, mp['tx_pos'][sel], llr[:pl['navbits']][sel])
    h, ok, it = dec.decode(Lc)
    raw = (Lc < 0).astype(np.uint8)
    txm = np.zeros(code.n, bool); txm[mp['tx_pos'][sel]] = True
    nerr.append(int((raw[txm] != h[txm]).sum()))
    print(f' cw {i}: converged {ok} iters {it} corrected {nerr[-1]} of {txm.sum()} short-bits-zero {not h[k-mp["shr"][i]:k].any()} ({h[k-mp["shr"][i]:k].sum()} ones)')
    U[i] = h[:k]
    CW.append(h)
scr = U[mp['info_cw'], mp['info_pos']]
np.save(sys.argv[1].replace('.npz', '_scr.npy'), scr)
CW = np.array(CW)
coded = np.concatenate([CW[mp['tx_cw'], mp['tx_pos']], hard_raw[pl['navbits']:]])
np.save(sys.argv[1].replace('.npz', '_coded.npy'), coded)
# post-FEC padding bits as received (hard)
post = hard_raw[pl['navbits']:]
print('post-FEC pad bits', len(post), 'ones', post.sum(), post[:64])
print('SERVICE scrambled bits (= keystream if SERVICE=0):', ''.join(map(str, scr[:16])))
