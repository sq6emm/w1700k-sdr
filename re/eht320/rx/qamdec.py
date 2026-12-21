"""qamdec.py EQ.npz MCS PSDU_LEN BODY.bin: soft-demap QAM data with the fixed model's mapping/layout, LDPC
decode, descramble, compare with the expected MAC PSDU (delimiter + Retry header + body + FCS)."""
import sys, zlib, numpy as np
import eht_sel as E
from ldpcdec import Dec
sys.path.insert(0, 'model'); from pbgen import delimiter
z = np.load(sys.argv[1]); mcs = int(sys.argv[2]); L = int(sys.argv[3]); body = open(sys.argv[4], 'rb').read()
hdr = bytearray(bytes(np.load('vec/vec_fbufev_uc996.npz')['psdu_wo_fcs'][:26])); hdr[1] |= 8
mpdu = bytes(hdr) + body; psdu = delimiter(L - 4) + mpdu + zlib.crc32(mpdu).to_bytes(4, 'little')
assert len(psdu) == L
p = E.EHTParams(mcs=mcs, gi_us=0.8); b = E.band(p); dt = b.data_tones + 2048
X = E.encode(psdu, p)['X'][:, dt]
D, W, Dm = z['D'], z['W'], z['Dm']
nsym = D.shape[1]
Da = np.zeros_like(D)
for i in range(len(D)):
    for n in range(nsym):
        Da[i, n] = D[i, n] * np.exp(-1j * np.angle(np.vdot(Dm[n], D[i, n])))
Wf = W[:, :, None].astype(float); cnt = np.maximum(Wf.sum(0), 1)
mu = ((Da * Wf).sum(0) / cnt)[:, dt]
var = (((np.abs(Da - (Da * Wf).sum(0) / cnt) ** 2) * Wf).sum(0) / np.maximum(cnt - 1, 1))[:, dt] / cnt + 1e-9
g = np.vdot(X.ravel(), mu.ravel()) / np.vdot(X.ravel(), X.ravel())   # one global complex gain
y = mu / g; v = var / abs(g) ** 2
evm = 10 * np.log10(np.mean(np.abs(y - X) ** 2) / np.mean(np.abs(X) ** 2))
print(f'PPDUs {len(D)}; global gain {abs(g):.3f}; EVM of averaged symbol vs model X: {evm:.1f} dB')
nbit = {9: 8, 10: 10, 11: 10, 12: 12, 13: 12}[mcs]
labs = np.array([[(i >> (nbit - 1 - j)) & 1 for j in range(nbit)] for i in range(2 ** nbit)], np.uint8)
C = E.map_points(labs[None], p).ravel()
# hard symbol errors vs model
hard = np.argmin(np.abs(y[..., None] - C) ** 2, axis=-1)
xi = np.argmin(np.abs(X[..., None] - C) ** 2, axis=-1)
print(f'hard symbol error rate vs model: {np.mean(hard != xi):.3f}  bit error rate: {np.mean(labs[hard] != labs[xi]):.4f}')
# max-log LLRs (>0 -> bit 0)
d2 = np.abs(y[..., None] - C) ** 2 / v[..., None]
llr = np.zeros(y.shape + (nbit,))
for j in range(nbit):
    m0 = labs[:, j] == 0
    llr[..., j] = np.min(d2[..., ~m0], -1) - np.min(d2[..., m0], -1)
llr = np.clip(llr, -50, 50)
pl = E.plan(L, p); slot, bitpos = E.symbol_layout(p)
lc = llr[:, slot, bitpos].reshape(-1)
mp = E.ldpc_maps(pl, p); code = E.LDPC.get(pl['L'], pl['rate']); dec = Dec(code.H); k = mp['k']
U = np.zeros((pl['ncw'], k), np.uint8); conv = 0; corr = []
for i in range(pl['ncw']):
    Lc = np.zeros(code.n); Lc[k - mp['shr'][i]:k] = 100
    sel = mp['tx_cw'] == i
    np.add.at(Lc, mp['tx_pos'][sel], lc[:pl['navbits']][sel])
    h, ok, it = dec.decode(Lc); conv += ok
    txm = np.zeros(code.n, bool); txm[mp['tx_pos'][sel]] = True
    corr.append(int(((Lc < 0)[txm] != h[txm]).sum())); U[i] = h[:k]
scr = U[mp['info_cw'], mp['info_pos']]
ks = E.lfsr(0x5df, 'eht11', len(scr))
got = E.bits_to_bytes((scr ^ ks)[16:16 + 8 * L])
print(f'LDPC: {conv}/{pl["ncw"]} codewords converged (L={pl["L"]}, rate {pl["rate"]}); corrections per cw: {corr}')
print(f'decoded PSDU == expected: {got == psdu}; byte errors {sum(a != c for a, c in zip(got, psdu))}/{L}; body equal: {got[30:30 + len(body)] == body}')
# mapping check robust to the distortion floor: local complex gain per 32-tone block, then per-bit BER
yl = np.zeros_like(y)
for s in range(0, y.shape[1], 32):
    sl = slice(s, s + 32); gg = np.vdot(X[:, sl].ravel(), mu[:, sl].ravel()) / np.vdot(X[:, sl].ravel(), X[:, sl].ravel()); yl[:, sl] = mu[:, sl] / gg
hl = np.argmin(np.abs(yl[..., None] - C) ** 2, axis=-1)
print('local-gain EVM %.1f dB; per-bit-position BER (label bit 0..%d):' % (10 * np.log10(np.mean(np.abs(yl - X) ** 2) / np.mean(np.abs(X) ** 2)), nbit - 1),
      np.round(np.mean(labs[hl] != labs[xi], axis=(0, 1)), 3))
bright = np.abs(X) > np.median(np.abs(X))
print('sign agreement Re/Im on bright tones: %.3f %.3f (0.5 = no relation)' % (np.mean(np.sign(yl.real[bright]) == np.sign(X.real[bright])), np.mean(np.sign(yl.imag[bright]) == np.sign(X.imag[bright]))))
# same with a deliberately wrong hypothesis (I/Q swapped) for reference
print('  reference, I/Q swapped model: %.3f' % np.mean(np.sign(yl.real[bright]) == np.sign(X.imag[bright])))
print('hypothesis test (same PSDU encoded under each variant; local-gain EVM vs capture, lower = better):')
for kw in [dict(), dict(mapper_msb_first=False), dict(mapper_iq='QI'), dict(seg_chunk_mult=2), dict(seg_chunk_mult=4)]:
    pv = E.EHTParams(mcs=mcs, gi_us=0.8, **kw)
    Xv = E.encode(psdu, pv)['X'][:, dt]
    e = []
    for s in range(0, Xv.shape[1], 32):
        sl = slice(s, s + 32); gg = np.vdot(Xv[:, sl].ravel(), mu[:, sl].ravel()) / np.vdot(Xv[:, sl].ravel(), Xv[:, sl].ravel())
        e.append(np.sum(np.abs(mu[:, sl] / gg - Xv[:, sl]) ** 2))
    print('   ', kw or 'model default', '%.2f dB' % (10 * np.log10(np.sum(e) / np.sum(np.abs(Xv) ** 2))))
