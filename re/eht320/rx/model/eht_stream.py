"""eht_stream.py: any 320 MS/s waveform -> the frames of one A-MPDU whose EHT-320 data symbols approximate it.

Each data symbol (13.6 us at GI 0.8) carries 12.8 us = 4096 samples of the waveform exactly placed; the 0.8 us before them is the cyclic
prefix (a copy of the symbol's end). The payload bits that nobody fixes (not delimiters, headers, FCS) are chosen so that every data
subcarrier lands near the wanted complex point; LDPC's parity and the FCSs are absorbed by the least significant bits."""
import sys, zlib, numpy as np
from multiprocessing import Pool
import eht_tx_fixed as E
from eht_paint import psdu_len_for, _bits_to_int
NFFT, GI = 4096, 256
_G = {}

def crc8(bits):
    c = 0xff
    for b in bits: c = (c >> 1) ^ (0xe0 if (c ^ b) & 1 else 0)
    return c ^ 0xff
def layout(ns, p, hdr, retry, fmax=4060, sn0=0):
    """frame lengths (header + body, without FCS) of an A-MPDU that fills ns symbols; PSDU template and its constant mask"""
    from pbgen import delimiter
    # The MAC plans the PPDU with every subframe rounded up (to 32..128 B), so subframes are whole 128 B units
    L = psdu_len_for(ns, p); left = L//128; F = []; mx = (fmax+8)//128
    while left: f = min(mx, left); f = f-1 if left-f == 0 and f > mx else f; F.append(f*128-8); left -= f
    t = bytearray(); c = bytearray(); spans = []
    for k, f in enumerate(F):
        h = bytearray(hdr); h[1] = (h[1] & ~8) | (8 if retry else 0); h[22:24] = ((sn0+k & 0xfff) << 4).to_bytes(2, 'little'); s = len(t)
        t += delimiter(f+4)+h+bytes(f-26)+bytes(4); c += b'\1'*30+bytes(f-26+4); spans.append((s+4, s+4+f))   # CRC covers [a, b), FCS at b
    while len(t) < L: t += delimiter(0); c += b'\1'*4
    return L, F, bytes(t[:L]), np.frombuffer(bytes(c[:L]), np.uint8).astype(bool), spans

def _one(job):
    """a group of codewords (one, or those that hold one FCS): solved info bits"""
    G, m = job; g_ = _G; n, kk, code, p = g_['n'], g_['k'], g_['code'], g_['p']; info_of, cst, val, cost, tgt, ks = (g_[q] for q in ('info_of', 'cst', 'val', 'cost', 'tgt', 'ks'))
    ii = np.concatenate([np.full(n, i) for i in G]); pp = np.tile(np.arange(n), len(G)); gi = info_of[ii, pp]; var = ~((pp < kk) & (gi < 0)) & ~((gi >= 0) & cst[np.maximum(gi, 0)])
    vi, vp, vg = ii[var], pp[var], gi[var]; NV = len(vi); vc = cost[vi, vp]+1e-6*np.random.default_rng(G[0]).random(NV); rank = np.empty(NV, int); rank[np.argsort(vc, kind='stable')] = np.arange(NV)
    rk = np.full((len(G), n), -1); rk[np.searchsorted(G, vi), vp] = rank; rows = []
    for a, i in enumerate(G):
        for r in range(code.m):
            row = rhs = 0
            for pos in code.rows[r]:
                q = rk[a, pos]
                if q >= 0: row |= 1 << int(q)
                else:
                    g = info_of[i, pos]; rhs ^= int(val[g]) if g >= 0 else 0
            rows.append(row | rhs << NV)
    if m is not None:
        s, e = g_['spans'][m]; msg = bytearray(g_['known'][s:e]); b0, b1 = 16+8*s, 16+8*e; sel = np.flatnonzero((vg >= b0) & (vg < b1)); lo = (int(vg[sel].min())-16)//8 if len(sel) else e
        for x in vg[sel]: q = int(x)-16; msg[q//8-s] &= ~(1 << q % 8) & 0xff
        crc0 = zlib.crc32(bytes(msg)); T = e-lo; z0 = zlib.crc32(bytes(T)); fr = [0]*32; fh = [(crc0 >> t) & 1 for t in range(32)]
        for j in sel:
            q = int(vg[j])-16; d = bytearray(T); d[q//8-lo] = 1 << q % 8; dd = zlib.crc32(bytes(d)) ^ z0; bit = 1 << int(rank[j]); kb = int(ks[vg[j]])
            for t in range(32):
                if dd >> t & 1: fr[t] |= bit; fh[t] ^= kb
        pos = {int(x): j for j, x in enumerate(vg) if b1 <= x < b1+32}
        for t in range(32): rows.append(fr[t] | 1 << int(rank[pos[b1+t]]) | (fh[t] ^ int(ks[b1+t])) << NV)
    low = (1 << NV)-1; B = {}; bad = 0
    for row in rows:
        while row & low:
            q = (row & -row).bit_length()-1
            if q in B: row ^= B[q]
            else: B[q] = row; break
        else: bad += bool(row)
    bits = np.zeros(NV, np.uint8); bits[rank] = tgt[vi, vp]; bits[list(B)] = 0; A = _bits_to_int(bits)
    for q in sorted(B, reverse=True): r = B[q]; A |= (((r >> NV) & 1) ^ ((r & low & ~(1 << q) & A).bit_count() & 1)) << q
    ab = np.unpackbits(np.frombuffer(A.to_bytes(NV//8+1, 'little'), np.uint8), bitorder='little'); sol = ab[rank]; f = vg >= 0; return vg[f], sol[f], bad

def shape(target, p, hdr, retry=0, sn0=0, procs=28, fmax=4060):
    """target (ns, N_SD) complex in axis-level units. -> dict(frames, psdu, points, nmse_db)"""
    ns = target.shape[0]; b = E.band(p); L, F, tpl, cb, spans = layout(ns, p, hdr, retry, fmax, sn0); pl = E.plan(L, p); assert pl['nsym'] == ns, (pl['nsym'], ns)
    nb = pl['nbpscs']; h = nb//2; top = (1 << h)-1; q_ = lambda v: np.clip(2*np.round((v-1)/2)+1, -top, top).astype(int); lev = np.stack([q_(target.real), q_(target.imag)]); mp = E.ldpc_maps(pl, p); code = E.LDPC.get(pl['L'], pl['rate']); npld, ncbps, ncw = pl['npld'], pl['ncbps'], pl['ncw']
    ct = np.zeros((2*top+1, h)); lb = np.zeros((2*top+1, h), np.uint8)
    for x in range(-top, top+1, 2):
        lab = E.level_bits(np.array([x]), h, p.mapper_msb_first)[0]; lb[x+top] = lab
        for i in range(h): f = lab.copy(); f[i] ^= 1; ct[x+top, i] = (int(E.axis_levels(f[None], p.mapper_msb_first)[0])-x)**2
    slot, bp = E.symbol_layout(p); j = np.arange(pl['navbits']); sy, m = j//ncbps, j % ncbps; tl = lev[bp[m]//h, sy, slot[m]]+top; ab = bp[m] % h; cost = np.zeros((ncw, code.n)); tgt = np.random.default_rng(1).integers(0, 2, (ncw, code.n)).astype(np.uint8)
    tgt[mp['tx_cw'], mp['tx_pos']] = lb[tl, ab]; np.add.at(cost, (mp['tx_cw'], mp['tx_pos']), ct[tl, ab]); ks = E.keystream(p, npld)
    cst = np.ones(npld, bool); raw = np.zeros(npld, np.uint8); raw[16:16+8*L] = E.bytes_to_bits(tpl, 'lsb'); cst[16:16+8*L] = np.repeat(cb, 8); nm = pl['npad_pre']//8
    if nm: raw[16+8*L:16+8*L+8*nm] = E.bytes_to_bits(bytes([p.mac_pad_byte])*nm, 'lsb')
    info_of = -np.ones((ncw, code.n), int); info_of[mp['info_cw'], mp['info_pos']] = np.arange(npld); val = raw ^ ks; sol = val.copy(); used = set(); fg = []
    for q, (s, e) in enumerate(spans): c = sorted(set(mp['info_cw'][16+8*e:16+8*e+32].tolist())); assert not used & set(c), 'two FCSs in one codeword'; used |= set(c); fg.append((c, q))
    _G.update(n=code.n, k=mp['k'], code=code, p=p, info_of=info_of, cst=cst, val=val, cost=cost, tgt=tgt, ks=ks, spans=spans, known=None); bad = 0
    with Pool(procs) as po:
        for g, v, x in po.imap_unordered(_one, [([i], None) for i in range(ncw) if i not in used], 4): sol[g] = v; bad += x
    for job in fg:                                             # in order: the codeword with one MPDU's FCS holds the next one's first bytes
        s, e = spans[job[1]]; k_ = bytearray(L); lo, hi = 16+8*s, 16+8*e; k_[s:e] = E.bits_to_bytes((sol ^ ks)[lo:hi], 'lsb'); _G['known'] = bytes(k_)
        g, v, x = _one(job); sol[g] = v; bad += x
    psdu = E.bits_to_bytes((sol ^ ks)[16:16+8*L], 'lsb'); 
    for s, e in spans: assert zlib.crc32(psdu[s:e]).to_bytes(4, 'little') == psdu[e:e+4], 'FCS'
    pts = np.array(E.encode(psdu, p)['points'])/E.kmod(nb); c = np.vdot(target, pts)/np.vdot(target, target)
    fr = [psdu[s:e] for s, e in spans]; fr = [bytes([f[0], f[1] & ~8])+f[2:] for f in fr]        # the MAC sets Retry itself
    return dict(frames=fr, psdu=psdu, points=pts, bad=bad, nmse_db=float(10*np.log10((abs(pts-c*target)**2).sum()/(abs(c*target)**2).sum())))

def tones(x, ns, p):
    """waveform (ns * 4352 samples from the first data symbol's prefix on) -> wanted points on the data tones"""
    x = np.asarray(x)[:ns*(NFFT+GI)].reshape(ns, NFFT+GI)[:, GI:]; return np.fft.fftshift(np.fft.fft(x, axis=1), axes=1)[:, E.band(p).data_tones+NFFT//2]/64
def from_waveform(x, ns, p, hdr, q=.995, **kw):
    X = tones(x, ns, p); top = 2**(E.plan(1, p)['nbpscs']//2)-1; m = np.maximum(abs(X.real), abs(X.imag)); return shape(X/np.quantile(m, q)*top, p, hdr, **kw)
