"""ampdec.py TAG PSDULEN KNOWN SYM0 SYM1: real decode (soft QAM demap + LDPC) of symbols SYM0..SYM1 of an A-MPDU, channel from the first KNOWN
symbols (predicted right); then the subframe walk: what the MAC really sent."""
import sys, zlib, numpy as np
from multiprocessing import Pool
sys.path.insert(0, 'model')
import eht_sel as E, ppdu as PP, rxlib as R
from ldpcdec import Dec
from pbgen import delimiter
tag, L, KN, S0, S1 = sys.argv[1], *map(int, sys.argv[2:6]); d = np.load(f'vec/amp_{tag}.npz'); o = np.concatenate([[0], np.cumsum(d['lens'])]); fr = [d['bytes'][a:b].tobytes() for a, b in zip(o, o[1:])]; mcs = int(d['mcs'])
def sub(f):
    m = bytearray(f); m[1] |= 8; m = bytes(m); s = delimiter(len(m)+4)+m+zlib.crc32(m).to_bytes(4, 'little'); return s+b'\0'*(-len(s) % 4)
exp = b''.join(map(sub, fr)); exp = (exp+delimiter(0)*((L-len(exp))//4+1))[:L] if len(exp) < L else exp[:L]
p = E.EHTParams(mcs=mcs, gi_us=.8); b = E.band(p); dt = b.data_tones+2048; pt = b.pilot_tones+2048
Y = []
for x in d['iq']:
    x = x-x.mean(); pw = (abs(x[:len(x)//320*320])**2).reshape(-1, 320).mean(1); x = (x*.19/np.sqrt(np.median(pw[pw > pw.max()/5]))).astype(np.complex64); Y += [(x, q[1]) for q in PP.good_ppdus([x], 10)]
x, t0 = Y[0]; X = E.encode(exp, p)['X']; n = min(len(X), (len(x)-t0-44*320-2304-64)//4352); S1 = min(S1, n); y = np.array([R.eht_sym(x, t0+44*320+2304+k*4352, 256, 4096) for k in range(S1)])
T = np.sort(np.concatenate([dt, pt])); num = (y[:KN]*np.conj(X[:KN])).sum(0); den = (abs(X[:KN])**2).sum(0); W = 9; box = lambda v: np.convolve(v, np.ones(W), 'same'); H = box(num)/(box(den)+1e-9)
k = np.arange(4096)-2048; ytil = np.zeros_like(y)
for s in range(S1):                                         # phase and delay per symbol from the pilots
    c = y[s][pt]*np.conj(H[pt]*X[s][pt]); q = max(np.linspace(-.5, .5, 101), key=lambda q: abs(np.sum(c*np.exp(2j*np.pi*k[pt]*q/4096)))); r = np.exp(2j*np.pi*k*q/4096); ytil[s] = y[s]*r*np.exp(-1j*np.angle(np.sum(c*r[pt])))
eq = ytil[:, dt]/H[dt]; nv = np.mean(abs(eq[:KN]-X[:KN][:, dt])**2, 0); nv = np.convolve(nv, np.ones(15)/15, 'same')+1e-5
print('noise dB, first', KN, 'symbols:', round(float(10*np.log10(np.mean(abs(eq[:KN]-X[:KN][:, dt])**2))), 1), 'symbols in the capture', n)
nb = E.plan(L, p)['nbpscs']; h = nb//2; lab = np.array([[(i >> (h-1-j)) & 1 for j in range(h)] for i in range(2**h)], np.uint8); lv = E.axis_levels(lab, p.mapper_msb_first)*E.kmod(nb)
def soft(v, s2): m = (v[..., None]-lv)**2/s2[..., None]; return np.stack([np.min(m[..., lab[:, j] == 1], -1)-np.min(m[..., lab[:, j] == 0], -1) for j in range(h)], -1)
llr = np.stack([np.concatenate([soft(eq[s].real, nv/2*2), soft(eq[s].imag, nv/2*2)], -1) for s in range(S1)])
pl = E.plan(L, p); slot, bp = E.symbol_layout(p); lc = np.clip(llr[:, slot, bp].reshape(-1), -40, 40); mp = E.ldpc_maps(pl, p); code = E.LDPC.get(pl['L'], pl['rate']); K = mp['k']; dec = Dec(code.H)
st = np.concatenate([[0], np.flatnonzero(np.diff(mp['tx_cw']))+1, [len(mp['tx_cw'])]]); ncb = pl['ncbps']; cws = [i for i in range(pl['ncw']) if st[i] >= S0*ncb and st[i+1] <= S1*ncb]
def one(i):
    v = np.zeros(code.n); v[K-mp['shr'][i]:K] = 100; np.add.at(v, mp['tx_pos'][st[i]:st[i+1]], lc[st[i]:st[i+1]]); a, ok, it = dec.decode(v, 80); return i, a[:K], ok
if __name__ == '__main__':
    with Pool(28) as po: res = po.map(one, cws, 4)
    ok = np.array([r[2] for r in res]); print(f'codewords {cws[0]}..{cws[-1]}: {ok.sum()} of {len(ok)} decoded')
    U = np.zeros((pl['ncw'], K), np.uint8); good = np.zeros(pl['ncw'], bool)
    for i, a, q in res: U[i] = a; good[i] = q
    scr = U[mp['info_cw'], mp['info_pos']]; g = good[mp['info_cw']]; ks = E.keystream(p, pl['npld']); raw = scr ^ ks; by = np.frombuffer(E.bits_to_bytes(raw[16:16+8*L]), np.uint8); gb = g[16:16+8*L].reshape(-1, 8).all(1); ex = np.frombuffer(exp, np.uint8)
    lo, hi = np.flatnonzero(gb)[[0, -1]]; bad = np.flatnonzero(gb & (by != ex)); print('decoded bytes', lo, '..', hi, ' first byte that differs from the prediction:', bad[0] if len(bad) else None)
    np.savez(f'out/ampdec_{tag}.npz', by=by, gb=gb, ex=ex)
    # look for valid delimiters on 4-byte boundaries
    a = ((lo+3)//4)*4; seg = []; last = None
    for i in range(a, hi-4, 4):
        w = bytes(by[i:i+4])
        if gb[i:i+4].all() and w[3] == 0x4e:
            v = w[0] | w[1] << 8; m = (v >> 4 & 0xfff) | (v >> 2 & 3) << 12
            if delimiter(m, v & 1) == w: seg.append((i, m, v & 1))
    out = []; 
    for q in seg:
        if out and q[1] == 0 and out[-1][1] == 0 and out[-1][0]+4*out[-1][3] == q[0] and out[-1][2] == q[2]: out[-1][3] += 1
        else: out.append([*q, 1])
    print('delimiters (offset, MPDU length, EOF, how many in a row):'); print([tuple(q) for q in out][:60])
