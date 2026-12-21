import numpy as np, sys
sys.path.insert(0, '/work/ehtmodel')
import eht_sel as E
from gf2 import bm
scr = np.load(sys.argv[1]); cap = np.load(sys.argv[2]); L = int(sys.argv[3]); mcs = int(sys.argv[4]) if len(sys.argv) > 4 else 0
p = E.EHTParams(mcs=mcs, gamma_on_data=False); pl = E.plan(L, p); mp = E.ldpc_maps(pl, p)
ncw, k = pl['ncw'], mp['k']
U = -np.ones((ncw, k), int); U[mp['info_cw'], mp['info_pos']] = scr
ki = k - mp['shr']
cws = [U[i, :ki[i]] for i in range(ncw)]
Z = pl['L'] // 24
def h_seq(): return np.concatenate(cws)
def h_rev(): return np.concatenate([c[::-1] for c in cws])
def h_cwrev(): return np.concatenate(cws[::-1])
def h_rr():
    n = sum(ki); out = -np.ones(n, int); ptr = np.zeros(ncw, int); j = 0
    while j < n:
        for i in range(ncw):
            if ptr[i] < ki[i] and j < n: out[j] = cws[i][ptr[i]]; ptr[i] += 1; j += 1
    return out
def h_zrev():   # reverse inside each Z-block
    out = []
    for i in range(ncw):
        u = U[i].copy(); u = u.reshape(-1, Z)[:, ::-1].reshape(-1); out.append(u[u >= 0])
    return np.concatenate(out)
def h_ztr():    # column-wise read of (kb x Z)
    out = []
    for i in range(ncw):
        u = U[i].reshape(-1, Z).T.reshape(-1); out.append(u[u >= 0])
    return np.concatenate(out)
m = bytes(cap['psdu_wo_fcs'])
tgt = m[4:22]
for name, f in [('seq', h_seq), ('rev', h_rev), ('cwrev', h_cwrev), ('rr', h_rr), ('zrev', h_zrev), ('ztr', h_ztr)]:
    q = f().astype(np.uint8)
    res = []
    for order in ('lsb', 'msb'):
        e = E.bytes_to_bits(tgt, order)
        for off in range(0, min(1200, len(q) - len(e))):
            Lc = bm(q[off:off+len(e)] ^ e)[0]
            if Lc < 40: res.append((Lc, order, off))
    z = q[300:1500] ^ q[300+2048:1500+2048]
    print(name, 'header hits', sorted(res)[:3], ' lag2048 BM', bm(z)[0])
