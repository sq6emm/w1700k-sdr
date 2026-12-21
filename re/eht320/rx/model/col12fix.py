import zlib, numpy as np, json
import eht_tx_fixed as E, eht_paint as Pn
from pbgen import delimiter, build
hdr = bytearray(bytes(np.load('/work/ehtrx/vec/vec_fbufev_uc996.npz')['psdu_wo_fcs'][:26])); hdr[1] |= 8
p = E.EHTParams(mcs=10, gi_us=0.8); b = E.band(p); dt = b.data_tones + 2048
L = Pn.psdu_len_for(1, p); blen = L - 4 - 26 - 4
def stats(body):
    m = bytes(hdr) + body; ps = delimiter(len(m) + 4) + m + zlib.crc32(m).to_bytes(4, 'little')
    e = E.encode(ps, p); X = e['X'][0, dt]; xs = e['x'][-4096:]
    return np.mean(np.abs(X) ** 2), 20 * np.log10(np.abs(xs).max() / np.sqrt(np.mean(np.abs(xs) ** 2)))
old = open('/work/ehtrx/out/col_12.bin', 'rb').read()
print('col_12 (painted all-on): <|X|^2> %.2f  PAPR %.1f dB' % stats(old))
X12 = None
rnd = np.random.default_rng(12).integers(0, 256, blen, dtype=np.uint8).tobytes()
print('random body (unpainted):  <|X|^2> %.2f  PAPR %.1f dB' % stats(rnd))
amp = np.ones((1, b.nsd))
for kw in [dict(steer=False), dict(seed=7), dict(steer=False, seed=7)]:
    pre = delimiter(L - 4)
    r = Pn.paint(amp, p, header=bytes(hdr), prefix=pre, **kw)
    print('paint all-on', kw, ': <|X|^2> %.2f  PAPR %.1f dB' % stats(bytes(r['body'])))
open('/work/ehtrx/out/col_12b.bin', 'wb').write(rnd)
np.save('/work/ehtrx/out/col_12b_mask.npy', np.ones(b.nsd, bool))
T = np.load('/work/ehtrx/out/col_img.npy').astype(float)
seq = [l.split()[1] for l in open('/work/ehtrx/out/col_seq.txt') if not l.startswith('#')]
for c, s in enumerate(seq):
    if s == 'col_12.bin': T[:, c] = 0.7          # uniform QAM: on, ~4.5 dB below painted "on"
np.save('/work/ehtrx/out/col_img_b.npy', T)
with open('/work/ehtrx/out/col_seq_b.txt', 'w') as fh:
    fh.write('# as col_seq.txt, col_12.bin (degenerate, PAPR 35 dB) replaced by col_12b.bin (random QAM)\n')
    for c, s in enumerate(seq):
        fh.write(f'{c:2d} {"col_12b.bin" if s == "col_12.bin" else s}\n')
m = bytes(hdr) + rnd
print('col_12b: frame', len(m), 'PSDU', len(m) + 8, 'delim', delimiter(len(m) + 4).hex())
