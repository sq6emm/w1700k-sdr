"""For each model data index k, find the physical tone whose received 4-symbol BPSK pattern matches the
decoded codeword bits of index k (offset search)."""
import numpy as np, sys
sys.path.insert(0, '/work/ehtmodel')
import eht_sel as E
z = np.load(sys.argv[1]); coded = np.load(sys.argv[2])
p = E.EHTParams(mcs=0, gi_us=0.8, gamma_on_data=False)
b = E.band(p); T = b.data_tones
slot, _ = E.symbol_layout(p)
lab = np.zeros((5, len(T)), np.uint8); lab[:, slot] = coded.reshape(5, -1)
D = z['Dm'][:4]                     # (4, 4096) over all tones
H = z['H'] if z['H'].ndim == 1 else z['H'].mean(0)
# for tones where H == 0 (model nulls/pilots-not-in-OCC?) D = 0: recompute from raw if available
hard = np.sign(D.real)
exp = 2.0 * lab[:4] - 1
offs = np.zeros(len(T), int); amb = 0
for k, t in enumerate(T):
    best = []
    for o in range(-8, 9):
        tt = t + o + 2048
        if not (0 <= tt < 4096) or H[tt] == 0: continue
        sc = np.sum(hard[:, tt] == exp[:, k])
        best.append((sc, -abs(o), o))
    best.sort(reverse=True)
    offs[k] = best[0][2] if best[0][0] == 4 else 99
# report runs of nonzero offsets
cur = None
for k in range(len(T)):
    o = offs[k]
    if o != 0 and o != 99 and (k == 0 or offs[k-1] != o):
        j = k
        while j + 1 < len(T) and offs[j+1] == o: j += 1
        if j - k >= 1: print(f'model data tones {T[k]}..{T[j]} (rel {((T[k]+2048)%1024)-512}..{((T[j]+2048)%1024)-512}) best-matching offset {o:+d}')
print('offset histogram:', {int(v): int((offs == v).sum()) for v in np.unique(offs)})
