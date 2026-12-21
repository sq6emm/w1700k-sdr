import numpy as np, rxlib as R, ppdu as P
import eht_sel as E
US = R.US
for t in ['996', 'zero_s5d', 'ff_s5d', 'cnt_s2a', 'cnt_s7f']:
    fn = f'vec/vec_mcs0gi08_{t}.npz' if t != '996' else 'vec/vec_mcs0gi08_996_s5d.npz'
    _, snaps = R.load(fn)
    allrms = np.sqrt(np.mean(np.abs(np.concatenate(snaps)) ** 2))
    g = P.good_ppdus(snaps)
    pr = [np.sqrt(np.mean(np.abs(snaps[si][t0 + int(51.2 * US):t0 + int(119.2 * US)]) ** 2)) for si, t0, _ in g]
    lr = [np.sqrt(np.mean(np.abs(snaps[si][t0 + 8 * US:t0 + 16 * US]) ** 2)) for si, t0, _ in g]
    bs = [(si, len(R.bursts(s))) for si, s in enumerate(snaps)]
    print(f'{t:9s} capture rms {allrms:.3f}  ours: n {len(g)}  data rms {np.median(pr):.3f}  L-LTF rms {np.median(lr):.3f}  bursts/snap {[b for _, b in bs]}')
z = np.load('out/eq_mcs0gi08_996_scr.npy'); n = np.load('out/eq_zero_s5d_scr.npy')
ks = lambda s: E.lfsr(E.state_from_keystream(s[:11], 'eht11'), 'eht11', len(s))
d = (z ^ ks(z)) ^ (n ^ ks(n))
d = d[16:16 + 8 * 1039]
print('old cnt vs new: differing bits', d.sum(), 'of', len(d), ' bytes differing', np.count_nonzero(d.reshape(-1, 8).any(1)))
pos = np.flatnonzero(d)
print(' bit position within byte histogram', np.bincount(pos % 8, minlength=8), ' within 32-bit word', np.bincount(pos % 32, minlength=32))
print(' by 128-B page', np.bincount((pos // 8 + 0) // 128, minlength=9))
