import numpy as np, sys
from ppdu import *
fn = sys.argv[1]
d, snaps = load(fn)
pp = good_ppdus(snaps)
si, t0, _ = pp[0]
x = snaps[si][t0:t0+200*US]
def cp(t, N, G):
    a = x[t:t+G]; b = x[t+N:t+N+G]
    return abs(np.vdot(a, b))/np.sqrt(np.vdot(a,a).real*np.vdot(b,b).real)
for N,G in [(4096,1024),(4096,256),(2048,256)]:
    print(N,G)
    for tu in np.arange(40, 145, 1.0):
        t=int(tu*US); v=max(cp(t+dd,N,G) for dd in range(-16,17,4))
        print(f'{tu:.0f}:{v:.2f}', end=' ')
    print()
# power in 1us bins
p=(np.abs(x[:160*US])**2).reshape(-1,US).mean(1)
print('pwr', ' '.join(f'{v*1e3:.0f}' for v in p))
