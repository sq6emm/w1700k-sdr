import numpy as np, sys
sys.path.insert(0, '/work/ehtmodel')
import eht_sel as E
scr = np.load(sys.argv[1])
ks = E.lfsr(E.state_from_keystream(scr[:11], 'eht11'), 'eht11', len(scr))
cands = {'eht11': scr ^ ks, 'none': scr}
best = []
for name, raw in cands.items():
  for off in range(0, 64):
    r = raw[16 + off:]
    n = len(r) // 64 * 64
    r = r[:n]
    for perm in ('lsb', 'msb'):
        for sw in (1, 2, 4, 8):
            by = np.frombuffer(E.bits_to_bytes(r, perm), np.uint8)
            by = by[:len(by) // sw * sw].reshape(-1, sw)[:, ::-1].reshape(-1)
            d = (by[1:].astype(int) - by[:-1]) % 256
            f1 = np.mean(d == 1)
            # also sequences of equal byte-with-step-1 within words
            best.append((f1, name, off, perm, sw))
best.sort(reverse=True)
print(best[:8])
