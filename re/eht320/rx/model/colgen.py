"""colgen.py: 2-D picture "SQ6EMM" (5x7 font, x2 vertically = 14 rows of 320/14 MHz, row 0 = top = +160 MHz),
one painted MCS10 1-symbol body per column (36 columns), deduplicated.
Writes out/col_XX.bin (+ _mask.npy), out/col_seq.txt, out/col_notes.txt, out/col_img.npy (14 x 36 target)."""
import json, numpy as np
import eht_tx_fixed as E
from pbgen import build
FONT = {
    'S': ['01111', '10000', '10000', '01110', '00001', '00001', '11110'],
    'Q': ['01110', '10001', '10001', '10001', '10101', '10010', '01101'],
    '6': ['00110', '01000', '10000', '11110', '10001', '10001', '01110'],
    'E': ['11111', '10000', '10000', '11110', '10000', '10000', '11111'],
    'M': ['10001', '11011', '10101', '10101', '10001', '10001', '10001'],
}
TEXT = 'SQ6EMM'
cols = []
for ch in TEXT:
    g = FONT[ch]
    for c in range(5):
        cols.append(tuple(int(g[r][c]) for r in range(7) for _ in range(2)))   # 14 rows, x2
    cols.append((0,) * 14)
img = np.array(cols).T                       # 14 x 36, row 0 = +160 MHz
p = E.EHTParams(mcs=10, gi_us=0.8); b = E.band(p)
f = b.data_tones * 0.078125                  # MHz
row = np.clip(((160 - f) / (320 / 14)).astype(int), 0, 13)
uniq = sorted(set(cols), key=cols.index)
notes, seq = [], []
for u in uniq:
    i = uniq.index(u)
    amp = np.array(u, float)[row][None, :]
    out = f'/work/ehtrx/out/col_{i:02d}.bin'
    notes.append(build(10, 1, out, amp=amp, desc='column pattern rows(top->bottom)=' + ''.join(map(str, u[::2]))))
for c in cols:
    seq.append(uniq.index(c))
with open('/work/ehtrx/out/col_seq.txt', 'w') as fh:
    fh.write('# column body  (36 columns, left to right; "SQ6EMM" 5x7 font, x2 vertically, row 0 = +160 MHz)\n')
    for k, s in enumerate(seq):
        fh.write(f'{k:2d} col_{s:02d}.bin\n')
with open('/work/ehtrx/out/col_notes.txt', 'w') as fh:
    for n in notes:
        fh.write(json.dumps(n) + '\n')
np.save('/work/ehtrx/out/col_img.npy', img)
print(len(uniq), 'unique bodies; sequence', seq)
for n in notes: print(n['file'], n['frame_len_wo_fcs'], n['expected_psdu'], n['bars'], n['model_contrast_db_per_sym'])
