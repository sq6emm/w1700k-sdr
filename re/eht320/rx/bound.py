import numpy as np, sys
z = np.load(sys.argv[1]); H = z['H'] if z['H'].ndim == 1 else z['H'].mean(0)
for j in range(1, 16):
    k = -2048 + 256 * j + 2048
    if j % 4 == 0: continue
    a = H[k - 2]; b = H[k + 2]; c = H[k - 4]; d = H[k + 4]
    typ = np.median(np.abs(np.angle(H[k+2:k+200:2] / H[k:k+198:2])))
    print(f'boundary {k-2048:5d}: phase step across boundary (k-2 -> k+2) {np.degrees(np.angle(b / a)):7.1f} deg, (k-4->k-2) {np.degrees(np.angle(a / c)):6.1f}, (k+2->k+4) {np.degrees(np.angle(d / b)):6.1f}, typical 2-tone step {np.degrees(typ):.1f}')
