"""shiftfind.py NAME: the endless stream repeats one PPDU's frames; which frame do the PPDUs on air start with? (vec/amp_st_NAME.npz, out/st_NAME.npz)"""
import sys, zlib, numpy as np
name = sys.argv[1]; sys.argv = sys.argv[:1]
sys.path.insert(0, 'model')
import eht_sel as E, ppdu as PP, rxlib as R
from pbgen import delimiter
w = np.load(f'out/st_{name}.npz'); ns, L = int(w['ns']), int(w['psdulen']); o = np.r_[0, np.cumsum(w['lens'])]; fr = [w['bytes'][a:b].tobytes() for a, b in zip(o, o[1:])]; p = E.EHTParams(mcs=13, gi_us=.8); b = E.band(p); dt = b.data_tones+2048; pt = b.pilot_tones+2048; k = np.arange(4096)-2048; sg = np.load('out/ltf_sign.npy')
def sub(f, retry):
    f = bytes([f[0], f[1] & ~8 | (8 if retry else 0)])+f[2:]; return delimiter(len(f)+4)+f+zlib.crc32(f).to_bytes(4, 'little')
def X(r, retry): s = b''.join(sub(fr[(r+i) % len(fr)], retry) for i in range(len(fr))); s = (s+delimiter(0)*((L-len(s))//4+1))[:L]; return E.encode(s, p)['X']
d = np.load(f'vec/amp_st_{name}.npz'); Q = [2, 5, 9]
for x in d['iq'][:4]:
    x = x-x.mean(); pw = (abs(x[:len(x)//320*320])**2).reshape(-1, 320).mean(1); x = (x*.19/np.sqrt(np.median(pw[pw > pw.max()/5]))).astype(np.complex64); g = [q for q in PP.good_ppdus([x], 10) if (len(x)-q[1])//4352 > 20]
    if not g: continue
    _, t0, snr = g[0]; z = R.eht_sym(x, t0+44*320, 256, 2048)*sg; H = np.interp(k, k[::2], z.real)+1j*np.interp(k, k[::2], z.imag); Y = [R.eht_sym(x, t0+44*320+2304+q*4352, 256, 4096)*np.conj(H) for q in Q]
    # half-tone interpolation leaves a timing slope: use differential between neighbouring data tones
    df = lambda v: v[dt][1:]*np.conj(v[dt][:-1]); best = []
    for r in range(len(fr)):
        for rt in (0, 1):
            if rt and r % 8: continue
            x_ = X(r, rt); c = [abs(np.vdot(df(x_[q]), df(y)))/np.linalg.norm(df(x_[q]))/np.linalg.norm(df(y)) for q, y in zip(Q, Y)]; best.append((round(float(np.mean(c)), 3), r, rt))
    print('snr', round(snr), 'best (correlation, first frame, retry)', sorted(best)[-3:], 'median', sorted(best)[len(best)//2][0], flush=True); break
