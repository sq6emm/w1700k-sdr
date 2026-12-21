import numpy as np, sys
for f in sys.argv[1:]:
    s = np.load(f).astype(int); n = len(s)
    r = [(abs(np.mean(s[:n-l] == s[l:]) - 0.5), l, round(np.mean(s[:n-l] == s[l:]), 3)) for l in range(1, n - 1000)]
    r.sort(reverse=True)
    print(f, 'ones', s.mean().round(3), r[:8])
