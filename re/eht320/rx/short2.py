import numpy as np
import eht_sel as E
def get(f, L):
    scr = np.load(f); raw = scr ^ E.lfsr(E.state_from_keystream(scr[:11], 'eht11'), 'eht11', len(scr))
    return raw[16:16 + 8 * L]
A = {t: get(f'out/eq_{t}_scr.npy', L) for t, L in [('len64', 121), ('len120', 182), ('len300', 366)]}
s1 = get('out/eq_mcs0gi08_996_scr.npy', 1039); s2 = get('out/eq_zero_s5d_scr.npy', 1039)
n = 121 * 8
print('len64 vs len120 vs len300 (first 121 B) differing bits:', (A['len64'] != A['len120'][:n]).sum(), (A['len64'] != A['len300'][:n]).sum())
print('len120 vs len300 (first 182 B):', (A['len120'] != A['len300'][:182*8]).sum())
for t, a in A.items():
    print(f'{t}: bit diff vs session1 {np.mean(a != s1[:len(a)]):.3f}  vs session2 {np.mean(a != s2[:len(a)]):.3f}')
