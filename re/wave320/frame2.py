"""enc2.py: waveform -> A-MPDU frames for 1 or 2 spatial streams (EHT-320, GI 0.8 or 0.4 us).
Two streams: the port sends s1 - s2, i.e. on every axis the level difference a - b. With binary level indices i, j (Gray labels are linear in them), flipping the same
index bit in both leaves i - j as it was wherever the two bits agree: those directions cost nothing and take up the LDPC parity and the FCS."""
import sys, os, zlib, ctypes, numpy as np
from multiprocessing import Pool
import eht_tx_fixed as E
GF2 = ctypes.CDLL(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'gf2.so')); GF2.gf2_solve.argtypes = [ctypes.c_void_p]+[ctypes.c_int]*3+[ctypes.c_void_p]
V_, I_ = ctypes.c_void_p, ctypes.c_int; GF2.gf2_build.argtypes = [V_, I_, V_, V_, I_, I_, I_, V_, V_, I_, V_, I_, I_, V_]; GF2.gf2_build.restype = None
def packed(R): z = np.packbits(R, axis=0, bitorder='little').T; o = np.zeros((len(z), -(-z.shape[1]//8)*8), np.uint8); o[:, :z.shape[1]] = z; return o.view(np.uint64)
N, FS = 4096, 320e6
g_ = {}
def params(mcs): return E.EHTParams(mcs=mcs, gi_us=.8)
B_ = E.band(params(13)); DT, PT = B_.data_tones, B_.pilot_tones
def plan(L, mcs, nss):
    """E.plan for nss streams (all per-symbol bit counts times nss)"""
    p = params(mcs); nb, rs = E.MCS[mcs]; R = E.Fr(rs); cb = 3920*nb*nss; cs = 984*nb*nss; db, ds = int(cb*R), int(cs*R); nbits = 8*L+16; n0 = E._ceil(E.Fr(nbits, db)); ex = nbits % db; a = 4 if ex == 0 else min(E._ceil(E.Fr(ex, ds)), 4)
    npld = (n0-1)*db+(a*ds if a < 4 else db); nav = (n0-1)*cb+(a*cs if a < 4 else cb); lp = E.ldpc_codeword_params(npld, nav, R); assert not lp['extra_needed'], 'extra LDPC symbol'
    nrep = max(0, int(nav-lp['ncw']*lp['L']*(1-R)-npld)); return dict(nbpscs=nb, R=R, rate=rs, ncbps=cb, ndbps=db, npld=npld, navbits=nav, nsym=n0, a=a, nrep=nrep, npad_pre=npld-nbits, **lp)
def psdu_len(ns, mcs, nss):
    nb, rs = E.MCS[mcs]; L = (ns*int(3920*nb*nss*E.Fr(rs))-16)//8; q = plan(L, mcs, nss); assert q['nsym'] == ns and q['a'] == 4 and q['npad_pre'] < 8 and q['nrep'] == 0, q; return L
def slots(mcs, nss):
    """coded bits of one symbol in groups of h (one axis of one point): data-tone slot, axis (0 I, 1 Q), stream"""
    nb = E.MCS[mcs][0]; h = nb//2; slot, bp = E.symbol_layout(params(mcs)); s0, a0 = slot[::h], bp[::h]//h; assert (slot.reshape(-1, h) == s0[:, None]).all() and (bp.reshape(-1, h) % h == np.arange(h)).all()
    q = np.arange(len(s0)*nss); return s0[q//nss], a0[q//nss], q % nss
def crc8(b):
    c = 0xff
    for x in b:
        for i in range(8): c = (c >> 1) ^ (0xe0 if (c ^ (x >> i)) & 1 else 0)
    return c ^ 0xff
def delimiter(m, eof=0): b = (eof | (m >> 12 & 3) << 2 | (m & 0xfff) << 4).to_bytes(2, 'little'); return b+bytes([crc8(b), 0x4e])
HFREE = [False]        # True: addresses 1 (but its first byte), 2 and 3 of every MPDU are the encoder's to choose
def layout(ns, mcs, nss, hdr, sn0=1, fmax=4060):
    L = psdu_len(ns, mcs, nss); left = L//128; F = []; mx = (fmax+8)//128
    while left: f = min(mx, left); F.append(f*128-8); left -= f
    t = bytearray(); c = bytearray(); sp = []
    for k, f in enumerate(F):
        h = bytearray(hdr); h[1] &= ~8; h[22:24] = ((sn0+k & 0xfff) << 4).to_bytes(2, 'little'); s = len(t); t += delimiter(f+4)+h+bytes(f-22); c += (b'\1'*9+bytes(17)+b'\1'*4 if HFREE[0] else b'\1'*30)+bytes(f-22); sp.append((s+4, s+4+f))
    while len(t) < L: t += delimiter(0); c += b'\1'*4
    return L, F, bytes(t[:L]), np.frombuffer(bytes(c[:L]), np.uint8).astype(bool), sp
def labels(idx, h): g = idx ^ (idx >> 1); return ((g[..., None] >> np.arange(h-1, -1, -1)) & 1).astype(np.uint8)
def index(lab): return E._gray_decode((lab.astype(np.int64) << np.arange(lab.shape[-1]-1, -1, -1)).sum(-1))
def tables(h, need, nq=16):
    """two streams: for every (rounded difference m, position of the target inside the step) the pairs (i, j) whose cheapest directions cost least"""
    M = 1 << h; dm = np.arange(-(M-1), M); w = np.array([1.]*int(need)+[max(need-int(need), .3)]+[.02]); T = {}
    for m in dm:
        i = np.arange(max(m, 0), M+min(m, 0)); j = i-m
        for q in range(nq):
            e = -1+2*(q+.5)/nq; C = np.array([dirs(i_, j_, 2*m+e, h)[1] for i_, j_ in zip(i, j)]); s = np.sort(C, 1)[:, :len(w)]@w; ok = np.flatnonzero(s < s.min()+1e-6); T[int(m)+M-1, q] = np.stack([i[ok], j[ok]], 1)
    return T
def dirs(i, j, t, h):
    """directions as index-bit masks (di, dj) and their costs, target t for 2(i - j)"""
    D = []; C = []; L = 2*(i-j); e0 = (L-t)**2
    for k in range(h):
        b = 1 << k
        if not (i ^ j) & b: D.append((b, b)); C.append(0.); si = (2*((i ^ b)-j)-t)**2-e0; sj = (2*(i-(j ^ b))-t)**2-e0; D.append((b, 0) if si < sj else (0, b)); C.append(max(min(si, sj), 1e-3))
        else:
            for d in ((b, 0), (0, b)): D.append(d); C.append(max((2*((i ^ d[0])-(j ^ d[1]))-t)**2-e0, 1e-3))
    return np.array(D), np.array(C)
def moves(lab, t, h):
    """two streams, axes with labels lab and targets t: 2h directions each as label bits (axis, label bit, direction), and their costs"""
    i, j = index(lab[:, :h]), index(lab[:, h:]); w = 2*h; Di = np.zeros((len(t), w), int); Dj = np.zeros((len(t), w), int); C = np.zeros((len(t), w)); e0 = (2*(i-j)-t)**2
    for k in range(h):
        b = 1 << k; ag = ((i ^ j) & b) == 0; si = (2*((i ^ b)-j)-t)**2-e0; sj = (2*(i-(j ^ b))-t)**2-e0; Di[:, 2*k] = b; Dj[:, 2*k] = np.where(ag, b, 0); C[:, 2*k] = np.where(ag, 0, np.maximum(si, 1e-3)); Di[:, 2*k+1] = np.where(ag & (si < sj), b, 0); Dj[:, 2*k+1] = np.where(ag & (si < sj), 0, b); C[:, 2*k+1] = np.maximum(np.where(ag, np.minimum(si, sj), sj), 1e-3)
    return np.concatenate([labels(Di, h), labels(Dj, h)], 2).transpose(0, 2, 1), C
def _solve(job):
    """a group of codewords (with the FCS of MPDU m, or None): tx-bit values"""
    G, m = job; g = g_; n, K, H = g['n'], g['K'], g['H']; w = g['w']; info_of, x0, cst, ks = g['info_of'], g['x0'], g['cst'], g['ks']; off = {c: a*n for a, c in enumerate(G)}; nx = n*len(G); R = [np.zeros((H.shape[0]*len(G), nx), np.uint8)] if m is not None or len(G) > 1 else [None]
    for a in range(len(G)) if R[0] is not None else (): R[0][a*H.shape[0]:(a+1)*H.shape[0], a*n:(a+1)*n] = H
    x = np.concatenate([x0[c] for c in G]); io = np.concatenate([info_of[c] for c in G]); fixed = np.concatenate([cst[c] for c in G]); rhs = [np.concatenate([np.unpackbits(np.bitwise_xor.reduce(g['hp'][x0[c] != 0], axis=0).view(np.uint8), bitorder='little')[:H.shape[0]] for c in G]).astype(np.int64)]
    if m is not None:
        s, e = g['spans'][m]; b0, b1 = 16+8*s, 16+8*e; msg = bytearray(g['known'][s:e]); sel = np.flatnonzero((io >= b0) & (io < b1)); q = io[sel]-b0
        for z in np.unique(q//8): msg[z] = 0
        val = x[sel] ^ ks[io[sel]]; assert len(sel) % 8 == 0 or True
        kn = np.frombuffer(g['known'][s:e], np.uint8)                       # bytes only partly in this group keep their known bits
        for z in np.unique(q//8): msg[z] = int(kn[z])
        for z, b, v in zip(q//8, q % 8, val): msg[z] = msg[z] & ~(1 << int(b)) & 0xff | int(v) << int(b)
        crc = zlib.crc32(bytes(msg)); F = np.zeros((32, nx), np.uint8); d = (e-s)-1-q//8; dc = g['dcrc'][d, q % 8]; F[:, sel] = (dc[None] >> np.arange(32)[:, None]) & 1; f = np.flatnonzero((io >= b1) & (io < b1+32)); assert len(f) == 32; F[io[f]-b1, f] ^= 1
        R.append(F); fv = np.zeros(32, np.int64); fv[io[f]-b1] = x[f] ^ ks[io[f]]; rhs.append(((crc >> np.arange(32)) & 1) ^ fv)
    rhs = np.concatenate(rhs); nr = len(rhs); hp = g['hp'] if len(R) == 1 and len(G) == 1 else packed(np.concatenate(R)); assert hp.shape[1] <= 64; cost = []
    tx0 = [np.arange(g['st'][c], g['st'][c+1]) for c in G]; ps = np.concatenate([g['tx_pos'][t]+off[c] for t, c in zip(tx0, G)]); t = np.concatenate(tx0); ax = t//w; pl = t % w
    A, st, cn = np.unique(ax, return_index=True, return_counts=True); full = g['smart'][A] & (cn == w) & (t[np.minimum(st+w-1, len(t)-1)] == t[st]+w-1); A1, S1 = A[full], st[full]; P = np.zeros((0, w), np.int64); D = np.zeros((0, w, w), np.uint8)
    if len(A1): P = ps[S1[:, None]+np.arange(w)].astype(np.int64); D, C1 = moves(g['lab'][A1], g['t'][A1], g['h']); D = np.ascontiguousarray(D); cost.append(C1.ravel())
    one = ~np.isin(ax, A1) & ~fixed[ps]; p1 = ps[one]; cost.append(g['c1'][t[one]]); sent = np.zeros(nx, bool); sent[ps] = 1; pu = np.flatnonzero(~sent & (np.arange(nx) % n >= K)); cost.append(np.zeros(len(pu))); lone = np.r_[p1, pu].astype(np.int64)
    cost = np.concatenate(cost); o = np.argsort(cost+1e-6*np.random.default_rng(G[0]).random(len(cost)), kind='stable').astype(np.int64); NC = len(o); nw = NC//64+1; pk = np.empty((nr, nw), np.uint64); r8 = rhs.astype(np.uint8)
    GF2.gf2_build(hp.ctypes.data, hp.shape[1], P.ctypes.data, D.ctypes.data, len(P), w, w, lone.ctypes.data, o.ctypes.data, NC, r8.ctypes.data, nr, nw, pk.ctypes.data); X_ = np.zeros(nw, np.uint64); bad = GF2.gf2_solve(pk.ctypes.data, nr, nw, NC, X_.ctypes.data); assert bad >= 0
    c = np.zeros(NC, np.uint8); c[o] = np.unpackbits(X_.view(np.uint8), bitorder='little')[:NC]; i = 0
    if len(A1): k = len(A1)*w; x[P.ravel()] ^= ((D@c[:k].reshape(len(A1), w, 1).astype(np.int64))[..., 0] & 1).astype(np.uint8).ravel(); i = k
    x[p1] ^= c[i:i+len(p1)]; i += len(p1); x[pu] ^= c[i:]; return G, x.reshape(len(G), n), bad
def points(bits, mcs, nss):
    """tx bits (ns, ncbps) -> odd axis levels as complex points (ns, 3920) per stream"""
    nb = E.MCS[mcs][0]; h = nb//2; s, a, q = slots(mcs, nss); lv = 2*index(bits.reshape(len(bits), -1, h))-(2**h-1); o = np.zeros((nss, len(bits), 3920), complex)
    for z in range(nss): o[z][:, s[(q == z) & (a == 0)]] += lv[:, (q == z) & (a == 0)]; o[z][:, s[(q == z) & (a == 1)]] += 1j*lv[:, (q == z) & (a == 1)]
    return o
def forward(psdu, mcs, nss):
    """PSDU -> the level points of each stream (independent of the solver)"""
    p = params(mcs); q = plan(len(psdu), mcs, nss); mp = maps(q, p); code = E.LDPC.get(q['L'], q['rate']); raw = np.zeros(q['npld'], np.uint8); raw[16:16+8*len(psdu)] = E.bytes_to_bits(psdu); scr = raw ^ E.keystream(p, q['npld']); U = np.zeros((q['ncw'], mp['k']), np.float32); U[mp['info_cw'], mp['info_pos']] = scr
    C = np.concatenate([U.astype(np.uint8), ((U@code.P.astype(np.float32)).astype(np.int64) & 1).astype(np.uint8)], 1); return points(C[mp['tx_cw'], mp['tx_pos']].reshape(q['nsym'], -1), mcs, nss), C
_maps = {}
def maps(q, p):
    """E.ldpc_maps, kept: the same for every transmission of a size (encode.py calls this before it forks), in 32-bit words"""
    k = (q['npld'], q['navbits'], q['rate'], q['ncbps'])
    if k not in _maps: _maps[k] = {a: v.astype(np.int32) if isinstance(v, np.ndarray) and v.dtype == np.int64 else v for a, v in E.ldpc_maps(q, p).items()}
    return _maps[k]
def shape(T, mcs, nss, hdr, sn0=1, procs=26, seed=1, hfree=False):
    """T (ns, 3920): wanted points in level units (nss 1: |axis| <= 2^h-1; nss 2: s1-s2, |axis| <= 2(2^h-1)) -> frames, points per stream"""
    ns = len(T); L, F, tpl, cb, spans = layout(ns, mcs, nss, hdr, sn0); p = params(mcs); q = plan(L, mcs, nss); mp = maps(q, p); code = E.LDPC.get(q['L'], q['rate']); nb = q['nbpscs']; h = nb//2; w = h*nss; M = 1 << h; rng = np.random.default_rng(seed); ncw, n = q['ncw'], code.n
    s, a, _ = slots(mcs, nss); s, a = s[::nss], a[::nss]; TT = np.stack([T.real, T.imag]); t = np.stack([TT[a, k, s] for k in range(ns)]).ravel(); top = M-1; t = np.clip(t, -nss*top, nss*top); nA = len(t)
    if nss == 1: i = np.clip(np.round((t+top)/2), 0, M-1).astype(int); lab = labels(i, h)
    else:
        m = np.clip(np.round(t/2), -(M-1), M-1).astype(int); qq = np.clip(((t-2*m)+1)/2*16, 0, 15).astype(int); tb = tables(h, 2*h*(1-float(q['R']))); key = (m+M-1)*16+qq; i = np.zeros(nA, int); j = np.zeros(nA, int); o = np.argsort(key, kind='stable'); u, st = np.unique(key[o], return_index=True)
        for k, I in zip(u, np.split(o, st[1:])): P = tb[k//16, k % 16]; r = P[rng.integers(0, len(P), len(I))]; i[I], j[I] = r[:, 0], r[:, 1]
        lab = np.concatenate([labels(i, h), labels(j, h)], 1)
    ks = E.keystream(p, q['npld']); raw = np.zeros(q['npld'], np.uint8); raw[16:16+8*L] = E.bytes_to_bits(tpl); ci = np.ones(q['npld'], bool); ci[16:16+8*L] = np.repeat(cb, 8); kn = raw ^ ks
    info_of = np.full((ncw, n), -1, np.int32); info_of[mp['info_cw'], mp['info_pos']] = np.arange(q['npld']); cst = np.zeros((ncw, n), bool); cst[:, :mp['k']] = 1; cst[mp['info_cw'], mp['info_pos']] = ci
    tc, tp = mp['tx_cw'], mp['tx_pos']; cbit = cst[tc, tp].reshape(nA, w); kv = np.zeros((ncw, n), np.uint8); kv[mp['info_cw'], mp['info_pos']] = kn*ci; kb = kv[tc, tp].reshape(nA, w); touched = cbit.any(1)
    # axes with fixed bits: the best label among those the fixed bits allow
    al = ((np.arange(1 << w)[:, None] >> np.arange(w-1, -1, -1)) & 1).astype(np.uint8); lv = 2*index(al[:, :h])-top; lv = lv if nss == 1 else lv-(2*index(al[:, h:])-top); W2 = 1 << np.arange(w-1, -1, -1)
    for z in np.flatnonzero(touched): ok = (np.arange(1 << w) & int(cbit[z]@W2)) == int((kb[z]*cbit[z])@W2); e = np.where(ok, (lv-t[z])**2, 1e9); f = np.flatnonzero(e < e.min()+1e-6); lab[z] = al[f[rng.integers(len(f))]]
    # cost of flipping single label bits
    def level(l): v = 2*index(l[:, :h])-top; return v if nss == 1 else v-(2*index(l[:, h:])-top)
    l0 = level(lab); c1 = np.zeros((nA, w), np.float32)
    for b in range(w): f = lab.copy(); f[:, b] ^= 1; c1[:, b] = np.maximum((level(f)-t)**2-(l0-t)**2, 1e-3)
    smart = ~touched if nss == 2 else np.zeros(nA, bool)
    x0 = kv.copy(); x0[tc, tp] = lab.ravel(); st = np.r_[0, np.flatnonzero(np.diff(tc))+1, len(tc)]
    z = 1200; dc = np.zeros((z, 8), np.int64); base = zlib.crc32(bytes(z))
    for d in range(z):
        for b in range(8): mm = bytearray(z); mm[z-1-d] = 1 << b; dc[d, b] = zlib.crc32(bytes(mm)) ^ base
    used = {}; fg = []
    for k, (sa, e) in enumerate(spans):
        c = sorted(set(mp['info_cw'][16+8*e:16+8*e+32].tolist())); assert not set(c) & set(used), 'two FCSs in one codeword'; used.update(dict.fromkeys(c)); fg.append((c, k))
    g_.update(n=n, K=mp['k'], H=code.H, hp=packed(code.H.astype(np.uint8)), w=w, info_of=info_of, x0=x0, cst=cst, ks=ks, spans=spans, dcrc=dc, st=st, tx_pos=tp, smart=smart, lab=lab, t=t, h=h, c1=c1.ravel(), known=None); X = x0.copy(); bad = 0
    with Pool(procs) as po:
        for G, x, b in po.imap_unordered(_solve, [([c], None) for c in range(ncw) if c not in used], 8): X[G] = x; bad += b
    psdu = lambda: E.bits_to_bytes((X[mp['info_cw'], mp['info_pos']] ^ ks)[16:16+8*L])
    known = bytearray(psdu())
    for c, k in fg:
        g_['known'] = known; G, x, b = _solve((c, k)); X[G] = x; bad += b; I = np.flatnonzero(np.isin(mp['info_cw'], c)); lo, hi = max((I[0]-16)//8, 0), min((I[-1]-16)//8+1, L); known[lo:hi] = E.bits_to_bytes((X[mp['info_cw'][16+8*lo:16+8*hi], mp['info_pos'][16+8*lo:16+8*hi]] ^ ks[16+8*lo:16+8*hi]))
    P = psdu(); nf = sum(zlib.crc32(P[u:v]).to_bytes(4, 'little') != P[v:v+4] for u, v in spans); assert bad == 0 and nf == 0, (bad, nf)
    pts, CC = forward(P, mcs, nss); assert (CC == X).all(), 'not codewords'
    y = pts[0]-pts[1] if nss == 2 else pts[0]; return dict(frames=[P[u:v] for u, v in spans], psdu=P, points=pts, port=y, nmse=float(10*np.log10((abs(y-T)**2).sum()/(abs(T)**2).sum())), fixed=float(touched.mean()))
# ------------------------------------------------------------------ waveforms and tones
def syn(X, gi): x = np.fft.ifft(X, axis=1, norm='ortho'); return np.concatenate([x[:, -gi:], x], 1).ravel()
def bins(d, tones=None): X = np.zeros((len(d), N), complex); X[:, (DT if tones is None else tones) % N] = d; return X
def solve_tones(x, gi, pil=None):
    """least squares over the whole time (prefix included) on the data tones"""
    S = N+gi; adj = lambda y: (lambda y: np.fft.fft(np.concatenate([y[:, gi:-gi], y[:, -gi:]+y[:, :gi]], 1), axis=1, norm='ortho')[:, DT % N])(y.reshape(-1, S))
    r0 = x if pil is None else x-syn(bins(pil, PT), gi); rhs = adj(r0); d = np.zeros_like(rhs); r = rhs.copy(); q = r.copy(); rs = np.vdot(r, r).real; r1 = rs
    for _ in range(30):
        if rs < 1e-9*r1: break
        A = adj(syn(bins(q), gi)); al = rs/np.vdot(q, A).real; d += al*q; r -= al*A; nn = np.vdot(r, r).real; q = r+nn/rs*q; rs = nn
    return d
def pilots(ns, mcs, z=None): p = params(mcs); return E.pilot_values(p, ns)/E.kmod(E.MCS[mcs][0])     # in level units
db = lambda v: float(10*np.log10(max(v, 1e-30)))
def err(s, x): c = np.vdot(s, x)/np.vdot(s, s); return db((abs(c*s-x)**2).sum()/(abs(x)**2).sum())
def wave(name, n, seed=5):
    f = np.fft.fftfreq(n, 1/FS); r = np.random.default_rng(seed); t = np.arange(n); nz = lambda lo, hi: np.fft.ifft(np.fft.fft(r.normal(size=n)+1j*r.normal(size=n))*((f > lo) & (f < hi)))
    if name == 'noise300': x = nz(-150e6, 150e6)
    elif name == 'noise36': x = nz(-78e6, -42e6)                         # inside one half of an 80 MHz block
    elif name == 'code': kk = np.arange(-1950, 1951); X = np.zeros(N, complex); X[kk] = np.exp(1j*np.pi*kk**2/3900); x = np.resize(np.fft.ifft(X), n)      # 305 MHz chirp every 12.8 us
    elif name == 'code2': X = np.zeros(N, complex); X[DT % N] = np.exp(1j*np.pi*DT**2/3900); x = np.resize(np.fft.ifft(X), n)      # the same without the pilot and null tones
    elif name == 'sweep': T1 = 136e-6; u = np.mod(t/FS, T1); x = np.exp(2j*np.pi*(-140e6*u+.5*280e6/T1*u*u))
    return (x/np.sqrt((abs(x)**2).mean())).astype(np.complex128)
SC = [1.]            # extra scale of the points
def make(name, ns, mcs, nss, gi, q, old=False, hdr=None, delay=0):
    """old: today's encoder settings: the symbol's body only, prefix ignored"""
    x = wave(name, ns*(N+gi)); top = (2**(E.MCS[mcs][0]//2)-1)*nss; pv = pilots(ns, mcs) if nss == 1 else None
    if old: d = np.fft.fft(x.reshape(-1, N+gi)[:, gi:], axis=1, norm='ortho')[:, DT % N]
    else: d = solve_tones(x, gi)
    ro = np.exp(2j*np.pi*DT*delay/N); d = d*ro                       # the port sends the points as a cyclic delay of `delay` samples
    m = np.maximum(abs(d.real), abs(d.imag)); g = top/np.quantile(m, q)*SC[0]
    assert pv is None or not delay
    if not old and pv is not None: d = solve_tones(x, gi, pv/g)
    r = shape(d*g, mcs, nss, hdr); Y = bins(r['port']*ro.conj());
    if pv is not None: Y[:, PT % N] = pv
    s = syn(Y, gi); r.update(x=x, s=s, total=err(s, x), ideal=err(syn(bins(d*ro.conj()), gi), x), level=db((abs(s)**2).mean()/(2*nss*(4**(E.MCS[mcs][0]//2)-1)/3)*4096/3920)); return r
