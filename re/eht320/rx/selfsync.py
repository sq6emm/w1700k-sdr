import numpy as np, sys, itertools
s = np.load(sys.argv[1]).astype(np.uint8)
st = 600; n = 3000
best = []
for a, b in itertools.combinations(range(1, 40), 2):
    p = s[40:].copy()
    p ^= s[40-a:len(s)-a]; p ^= s[40-b:len(s)-b]
    z = p[st:st+n] ^ p[st+2048:st+2048+n]
    best.append((z.mean(), a, b))
best.sort()
print(best[:5])
