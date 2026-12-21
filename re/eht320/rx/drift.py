import numpy as np, sys
sys.path.insert(0, '/work/ehtmodel')
import eht_sel as E
z = np.load(sys.argv[1]); coded = np.load(sys.argv[2])
p = E.EHTParams(mcs=0, gi_us=0.8, gamma_on_data=False)
b = E.band(p); dt = b.data_tones
slot, bitpos = E.symbol_layout(p)
nsym = len(coded) // len(slot)
lab = np.zeros((nsym, len(dt)), np.uint8); lab[:, slot] = coded.reshape(nsym, -1)
D = z['Dm'][:, dt + 2048]
r = D * (2.0 * lab - 1)
H = np.abs(z['H'][dt + 2048]); strong = H > np.percentile(H, 50)
for n in range(nsym):
    rn = r[n, strong]; k = dt[strong]
    sl = np.polyfit(k, np.unwrap(np.angle(rn)), 1)
    print(f'sym {n}: |r| mean {np.mean(np.abs(rn)):.3f}  phase {np.degrees(np.angle(np.mean(rn))):.1f} deg  slope {sl[0]*1e3:.4f} mrad/tone  frac sign err {np.mean(rn.real<0):.4f}')
    # error after removing per-symbol common phase: per 80 MHz subblock
    for blk, c in enumerate((-1536, -512, 512, 1536)):
        s = np.abs(k - c) < 512
        q = rn[s]; q = q / np.mean(q)
        print(f'    sub{blk}: EVM after common phase {10*np.log10(np.mean(np.abs(q-1)**2)):.1f} dB, Im {10*np.log10(np.mean(q.imag**2)):.1f} dB, phase {np.degrees(np.angle(np.mean(rn[s]))):.1f}')
