import numpy as np, sys
z = np.load(sys.argv[1])
r = z['ratio']            # (P, ntones) ; 2x -> even tones only
step = 4096 // r.shape[1]
k = np.arange(-2048, 2048, step)
rm = r.mean(0)
H = np.abs(z['H'][0][::step])
ang = np.angle(rm**2)/2
for blk in range(16):
    sel = (k >= -2048+256*blk) & (k < -2048+256*(blk+1)) & (np.abs(rm) > 0)
    a = ang[sel]
    amb = np.mean(np.abs(rm[sel].imag) > np.abs(rm[sel].real))
    print(f'20MHz blk {blk:2d}: median angle {np.degrees(np.median(a)):6.1f} deg, spread {np.degrees(np.std(a)):5.1f}, ambiguous {amb:.2f}, |H| med {np.median(H[sel]):.3g}')
# angle vs tone in a fine view of one block
sel = (k>=-256)&(k<0)
print(' '.join(f'{v:.0f}' for v in np.degrees(ang[sel])))
