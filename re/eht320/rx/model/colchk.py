import zlib, numpy as np
import eht_tx_fixed as E
from pbgen import delimiter
hdr = bytearray(bytes(np.load('/work/ehtrx/vec/vec_fbufev_uc996.npz')['psdu_wo_fcs'][:26])); hdr[1] |= 8
p = E.EHTParams(mcs=10, gi_us=0.8); b = E.band(p); dt = b.data_tones + 2048
for i in (3, 12, 0):
    body = open(f'/work/ehtrx/out/col_{i:02d}.bin', 'rb').read()
    m = bytes(hdr) + body; ps = delimiter(len(m) + 4) + m + zlib.crc32(m).to_bytes(4, 'little')
    X = E.encode(ps, p)['X'][0, dt]; P = np.abs(X) ** 2
    print(f'col_{i:02d}: mean |X|^2 {P.mean():.3f} (uniform QAM = 1.0); median {np.median(P):.3f}')
