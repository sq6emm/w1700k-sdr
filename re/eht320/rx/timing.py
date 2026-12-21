import numpy as np, sys
from rxlib import *
fn = sys.argv[1]
d, snaps = load(fn)
pp = [p for p in find_ppdus(snaps) if lchan(snaps[p[0]], p[1])[2] and 10*np.log10(np.mean(np.abs(lchan(snaps[p[0]],p[1])[0][lchan(snaps[p[0]],p[1])[1]])**2)/lchan(snaps[p[0]],p[1])[2])>28]
si, t0 = pp[0][0], pp[0][1]
x = snaps[si][t0:t0+200*US]
def cpm(N, G):
    p = x[:-N]*np.conj(x[N:])
    c = np.convolve(p, np.ones(G), 'valid')
    e = np.convolve(np.abs(x[:-N])**2+np.abs(x[N:])**2, np.ones(G), 'valid')/2
    return np.abs(c)/(e+1e-12)
for N, G in [(1024,256),(4096,256),(4096,1024),(2048,256),(256,256),(64,64)]:
    m = cpm(N, G)
    # local maxima above 0.7, separated
    pk=[]; i=0
    while i < len(m):
        if m[i] > 0.7:
            j = i + int(np.argmax(m[i:i+G+1]))
            if not pk or j - pk[-1][0] > G//2: pk.append((j, m[j]))
            i = j + G//2
        else: i += 1
    print(f'N={N} G={G}: ' + ' '.join(f'{j/US:.2f}({v:.2f})' for j, v in pk[:40]))
# end of burst
p = np.abs(snaps[si][t0:t0+250*US])**2
pm = np.convolve(p, np.ones(64)/64, 'same')
lvl = np.median(pm[20*US:40*US])
end = np.flatnonzero(pm > lvl*0.1)[-1]
print('energy end at %.2f us' % (end/US))
