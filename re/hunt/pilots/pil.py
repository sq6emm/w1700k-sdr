"""pil.py: per-pilot power against the neighbouring data tones, from band 1's receiver, for the endless random stream."""
import sys; _A = sys.argv[1:]; sys.argv = sys.argv[:1]
from timeline import *
import iq, gapcap
PIL = np.array([18, 86, 152, 220, 266, 334, 400, 468]); PT = np.sort(np.concatenate([c+s*PIL for c in (-1536, -512, 512, 1536) for s in (1, -1)]))
def syms(x):
    """aligned data-symbol FFTs (nsym, 4096), fftshifted, of the longest burst; None if there is none"""
    x = x-x.mean(); f = 320; p = (abs(x[:len(x)//f*f])**2).reshape(-1, f).mean(1); hi = np.percentile(p, 90); on = p > hi/4
    e = np.flatnonzero(np.diff(np.concatenate([[0], on.astype(int), [0]]))).reshape(-1, 2); a, b = e[np.argmax(e[:, 1]-e[:, 0])]; y = x[a*f:b*f]
    if len(y) < 80000: return None
    y = y[25000:]; c = y[:-4096]*y[4096:].conj(); w = np.cumsum(np.concatenate([[0], c])); s = abs(w[256:]-w[:-256]); P2 = np.cumsum(np.concatenate([[0], abs(y)**2])); s = s/(P2[256:len(s)+256]-P2[:len(s)]+1e-20)
    m = s[:len(s)//4352*4352].reshape(-1, 4352).mean(0); o = int(m.argmax())
    X = np.array([np.fft.fftshift(np.fft.fft(y[i+192:i+192+4096])) for i in range(o, len(y)-4400, 4352)])[:-2]
    return X, float(m[o]), 10*np.log10(hi+1e-20)
def measure(n=6, slices=64):
    """dB pilot/neighbour power for each of the 64 pilots, kurtosis, data power, over n grabs"""
    num = np.zeros(4096); q4 = np.zeros(4096); k = 0; cp = []; pw = []
    for _ in range(n*3):
        r = syms(np.asarray(iq.grab(slices)[2]))
        if r is None or r[1] < .3: continue
        X, c, h = r; a2 = abs(X)**2; num += a2.sum(0); q4 += (a2**2).sum(0); k += len(X); cp.append(c); pw.append(h)
        if len(cp) >= n: break
    if not k: return None
    P2 = num/k; K = q4/k/P2**2; i = PT+2048; nb = np.mean([P2[i+d] for d in (-4, -3, -2, 2, 3, 4)], 0); r = 10*np.log10(P2[i]/nb)
    return dict(ratio=r, kur=K[i], kd=np.mean([K[i+d] for d in (-3, 3)], 0), P=P2, n=k, cp=float(np.mean(cp)), pw=float(np.mean(pw)))
def show(nm, m):
    if m is None: print(nm, 'no burst', flush=True); return
    r = m['ratio']; print(f'{nm}: {m["n"]} sym cp {m["cp"]:.2f} pw {m["pw"]:.1f} dB | pilot/data dB: mean-power {10*np.log10(np.mean(10**(r/10))):.1f} median {np.median(r):.1f} p10 {np.percentile(r,10):.1f} p90 {np.percentile(r,90):.1f} | kurt pil {np.median(m["kur"]):.2f} dat {np.median(m["kd"]):.2f}', flush=True)
TXV = [0x8328a830+4*i for i in range(12)]
def txv(t): return ' '.join(f'{v:08x}' for v in t.w.run([rf.r32(a) for a in TXV]))
class S2(Stream):
    nss = 1; spe = None; dw3 = 0; mcs = 13
    def rate(s, r, mmss=0, win=7):
        r = 0x3c0 | s.mcs | (s.nss-1) << 10
        if s.spe is not None: s.lw[6] = s.lw[6] & ~0xf80 | s.spe << 7
        Stream.rate(s, r, mmss, win)
DBPS = {m: 3920*b*r for m, (b, r) in {0: (1, .5), 1: (2, .5), 2: (2, .75), 3: (4, .5), 4: (4, .75), 5: (6, 2/3), 7: (6, 5/6), 9: (8, 5/6), 11: (10, 5/6), 13: (12, 5/6)}.items()}
def lens2(ns, dbps):
    L = int((ns*dbps-16)//8); left = L//128; F = []
    while left: f = min(31, left); F.append(f*128-8); left -= f
    return L, F
def setup2(t, ns, secs=60):
    """ns symbols at nss streams, random bytes"""
    L, F = lens2(ns, DBPS[t.mcs]*t.nss); per = len(F); np_ = max(1, min(8, 4096//per)); print(f'{per} frames, {L} B a PPDU')
    t.memory([A.X.frame_bytes(n=26, seq=1+k % per)+os.urandom(F[k % per]-26) for k in range(per*np_)]); return t.start(per, per*np_, F[0], F[-1], secs, ns*13.6+60+2.05*per)
