"""ampdec2.py ltf TAG PSDULEN            learn the 2x EHT-LTF signs from a capture whose first 8 symbols are predicted right -> out/ltf_sign.npy
ampdec2.py dec TAG MCS PSDULEN [MAXSYM] blind decode of every PPDU in dumps amp_TAG: channel from the EHT-LTF; prints the subframe walk and
which of the written frames each MPDU is."""
import sys, zlib, numpy as np
from multiprocessing import Pool
sys.path.insert(0, 'model')
import eht_sel as E, ppdu as PP, rxlib as R
from ldpcdec import Dec
from pbgen import delimiter
k = np.arange(4096)-2048
def ppdus(tag, thr=10):
    d = np.load(f'vec/amp_{tag}.npz'); o = np.concatenate([[0], np.cumsum(d['lens'])]); fr = [d['bytes'][a:b].tobytes() for a, b in zip(o, o[1:])]; Y = []; seen = set()
    for x in d['iq']:
        h = hash(x[:4096].tobytes())
        if h in seen: continue
        seen.add(h); x = x-x.mean(); pw = (abs(x[:len(x)//320*320])**2).reshape(-1, 320).mean(1); x = (x*.19/np.sqrt(np.median(pw[pw > pw.max()/5]))).astype(np.complex64); Y += [(x, q[1], q[2]) for q in PP.good_ppdus([x], thr)]
    return fr, Y
def ltf(x, t0): return R.eht_sym(x, t0+44*320, 256, 2048)        # tones -2048..2046 step 2
def sub(f, retry):
    m = bytearray(f); m[1] |= 8*retry; m = bytes(m); s = delimiter(len(m)+4)+m+zlib.crc32(m).to_bytes(4, 'little'); return s+b'\0'*(-len(s) % 4)
def smooth(v, w, W): b = np.ones(W); return np.convolve(v*w, b, 'same')/(np.convolve(w, b, 'same')+1e-9)
if __name__ != '__main__': sys.argv = ['x', 'none', '', '3', '978']
if sys.argv[1] == 'ltf':
    fr, Y = ppdus(sys.argv[2]); L = int(sys.argv[3]); s = b''.join(sub(f, 1) for f in fr); s = (s+delimiter(0)*((max(0, L-len(s)))//4+1))[:L]; p = E.EHTParams(mcs=10, gi_us=.8); b = E.band(p); X = E.encode(s, p)['X']; acc = 0
    T = np.zeros(4096); T[b.data_tones+2048] = 1; T[b.pilot_tones+2048] = 1
    for x, t0, snr in Y:
        y = np.array([R.eht_sym(x, t0+44*320+2304+n*4352, 256, 4096) for n in range(8)]); H = smooth((y*np.conj(X[:8])).sum(0)/((abs(X[:8])**2).sum(0)+1e-9), T, 9); acc = acc+ltf(x, t0)*np.conj(H[::2])
    sg = np.sign(acc.real); print('LTF sign: |Re|/|z| median', np.median(abs(acc.real)/(abs(acc)+1e-9)).round(3), 'on tones', int((abs(acc) > .1*np.median(abs(acc))).sum())); np.save('out/ltf_sign.npy', sg*(T[::2] > 0)); sys.exit()
tag, mcs, L = sys.argv[2], int(sys.argv[3]), int(sys.argv[4]); MS = int(sys.argv[5]) if len(sys.argv) > 5 else 999
sg = np.load('out/ltf_sign.npy'); p = E.EHTParams(mcs=mcs, gi_us=.8); b = E.band(p); dt = b.data_tones+2048; pt = b.pilot_tones+2048; pl = E.plan(L, p); slot, bp = E.symbol_layout(p); mp = E.ldpc_maps(pl, p); code = E.LDPC.get(pl['L'], pl['rate']); K = mp['k']; dec = Dec(code.H); nb = pl['nbpscs']; h = nb//2; ncb = pl['ncbps']
lab = np.array([[(i >> (h-1-j)) & 1 for j in range(h)] for i in range(2**h)], np.uint8); lv = E.axis_levels(lab, p.mapper_msb_first)*E.kmod(nb); st = np.concatenate([[0], np.flatnonzero(np.diff(mp['tx_cw']))+1, [len(mp['tx_cw'])]]); PV = E.pilot_values(p, pl['nsym']); LC = None
def soft(v, s2): m = (v[..., None]-lv)**2/s2[..., None]; return np.stack([np.min(m[..., lab[:, j] == 1], -1)-np.min(m[..., lab[:, j] == 0], -1) for j in range(h)], -1)
def one(i):
    v = np.zeros(code.n); v[K-mp['shr'][i]:K] = 100; np.add.at(v, mp['tx_pos'][st[i]:st[i+1]], LC[st[i]:st[i+1]]); a, ok, it = dec.decode(v, 60); return i, a[:K], ok
if __name__ == '__main__':
    fr, Y = ppdus(tag); print(tag, 'PPDUs', len(Y), {q: pl[q] for q in ('nsym', 'a', 'ncw')})
    for x, t0, snr in Y[:4]:
        n = min(pl['nsym'], (len(x)-t0-44*320-2304-64)//4352, MS); z = ltf(x, t0)*sg; H2 = smooth(z, abs(sg), 5); H = np.interp(k, k[::2], H2.real)+1j*np.interp(k, k[::2], H2.imag); nz = smooth(abs(z-H2)**2, abs(sg), 41); nz = np.interp(k, k[::2], nz)
        y = np.array([R.eht_sym(x, t0+44*320+2304+q*4352, 256, 4096) for q in range(n)]); eq = np.zeros((n, len(dt)), complex)
        for q in range(n):
            c = y[q][pt]*np.conj(H[pt]*PV[q]); d_ = max(np.linspace(-1, 1, 101), key=lambda d_: abs(np.sum(c*np.exp(2j*np.pi*k[pt]*d_/4096)))); r = np.exp(2j*np.pi*k*d_/4096); eq[q] = (y[q]*r)[dt]/H[dt]*np.exp(-1j*np.angle(np.sum(c*r[pt])))
        ga = np.sqrt(np.mean(abs(y[:, pt])**2)/np.mean(abs(H[pt])**2)) ; eq /= ga/np.sqrt(np.mean(abs(PV)**2)); nv = nz[dt]*4/np.maximum(abs(H[dt])**2, 1e-9)+2e-3
        llr = np.stack([np.concatenate([soft(e.real, nv), soft(e.imag, nv)], -1) for e in eq]); LC = np.clip(llr[:, slot, bp].reshape(-1), -40, 40); cws = [i for i in range(pl['ncw']) if st[i+1] <= n*ncb]
        with Pool(28) as po: res = po.map(one, cws, 4)
        U = np.zeros((pl['ncw'], K), np.uint8); good = np.zeros(pl['ncw'], bool)
        for i, a, q in res: U[i] = a; good[i] = q
        raw = U[mp['info_cw'], mp['info_pos']] ^ E.keystream(p, pl['npld']); by = np.frombuffer(E.bits_to_bytes(raw[16:16+8*L]), np.uint8); gb = good[mp['info_cw']][16:16+8*L].reshape(-1, 8).all(1)
        print(f'  PPDU snr {snr:.0f}, {n} symbols: {good.sum()} of {len(cws)} codewords decoded'); out = []; i = 0
        while i < L-4:
            w = bytes(by[i:i+4]); v = w[0] | w[1] << 8; m = (v >> 4 & 0xfff) | (v >> 2 & 3) << 12
            if gb[i:i+4].all() and w[3] == 0x4e and delimiter(m, v & 1) == w:
                if m == 0:
                    if out and out[-1][0] == 'null': out[-1][2] += 1
                    else: out.append(['null', i, 1])
                    i += 4; continue
                s = bytes(by[i+4:i+4+m]); g = gb[i+4:i+4+m]; who = [q for q, f in enumerate(fr) if len(f)+4 == m and np.mean(np.frombuffer(f[60:], np.uint8)[g[60:-4]] == np.frombuffer(s, np.uint8)[60:-4][g[60:-4]]) > .9] if g[60:-4].any() else '?'
                out.append(['mpdu', i, m, 'frame', who, 'hdr', s[:26].hex() if g[:26].all() else '-', 'FCS ok' if g.all() and zlib.crc32(s[:-4]).to_bytes(4, 'little') == s[-4:] else ('FCS BAD' if g.all() else 'part')]); i += 4+(m+3)//4*4; continue
            if out and out[-1][0] == '??': out[-1][2] = i+4-out[-1][1]
            else: out.append(['??', i, 4])
            i += 4
        for q in out[:40]: print('    ', *q)
