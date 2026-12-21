"""imagefit.py AVG.npz CODED.npy: with the decoded BPSK symbols known, fit per tone
Y_n(k) = A(k) x_n(k) + B(k) x_n(-k)  (IQ-image model) and compare residuals."""
import numpy as np, sys
sys.path.insert(0, '/work/ehtmodel')
import eht_sel as E
z = np.load(sys.argv[1]); coded = np.load(sys.argv[2])
p = E.EHTParams(mcs=0, gi_us=0.8, gamma_on_data=False)
b = E.band(p); dt = b.data_tones
slot, bitpos = E.symbol_layout(p)
nsym = len(coded) // len(slot)
lab = np.zeros((nsym, len(dt)), np.uint8)
lab[:, slot] = coded.reshape(nsym, -1)
X = np.zeros((nsym, 4096)); X[:, dt + 2048] = 2.0 * lab - 1
Y = z['Dm'] * z['H'][None, :]
use = range(4)
pos = {t: i for i, t in enumerate(dt)}
ra, rb, sigp, img_ratio, hb = [], [], [], [], []
for t in dt:
    if -t not in pos: continue
    k, km = t + 2048, -t + 2048
    y = Y[list(use), k]
    M1 = X[list(use), k][:, None]
    M2 = np.stack([X[list(use), k], X[list(use), km]], 1)
    a1 = np.linalg.lstsq(M1, y, rcond=None)[0]; e1 = y - M1 @ a1
    a2 = np.linalg.lstsq(M2, y, rcond=None)[0]; e2 = y - M2 @ a2
    ra.append(np.mean(np.abs(e1)**2)); rb.append(np.mean(np.abs(e2)**2)); sigp.append(abs(a2[0])**2)
    img_ratio.append(abs(a2[1])**2 / abs(a2[0])**2); hb.append(abs(z['H'][km])**2 / max(abs(z['H'][k])**2, 1e-30))
ra, rb, sigp, img_ratio, hb = map(np.array, (ra, rb, sigp, img_ratio, hb))
print('median EVM with A only: %.1f dB; with A+B image: %.1f dB' % (10*np.log10(np.median(ra/sigp)), 10*np.log10(np.median(rb/sigp))))
# note: with 4 symbols and 2 unknowns, the A+B fit absorbs 2/4 of noise: compare with expectation
print('median |B/A|^2 (dB): %.1f' % (10*np.log10(np.median(img_ratio))))
c = np.corrcoef(10*np.log10(img_ratio), 10*np.log10(hb))[0, 1]
print('corr( |B/A|^2 dB , |H(-k)/H(k)|^2 dB ) = %.3f' % c)
q = 10*np.log10(img_ratio) - 10*np.log10(hb)
print('image rejection estimate |B/A|^2 / |H(-k)/H(k)|^2 : median %.1f dB, IQR %.1f..%.1f' % (np.median(q), *np.percentile(q, [25, 75])))
