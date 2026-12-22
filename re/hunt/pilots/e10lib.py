"""e10.py: every pilot nulled at port 0 of a ONE-stream frame. The profile's control points sit at tones = 0 mod 4 of each 80 MHz block (entry tone+3), with the
complex weights interpolated linearly between them: a pilot at 0 mod 4 gets a control point of 90 deg, one at 2 mod 4 a sign flip between its two neighbours."""
from e7lib import *
from hh import H2
def design(extra=None):
    c = np.zeros((4, 1024), int); s = 0; g = np.zeros(1024)          # g: the gain expected at port 0, tone offset -512..511
    m = np.arange(-512, 512, 4); w = np.ones(len(m));
    for i, t in enumerate(m):
        if any(p == t-2 for p in np.r_[-PIL, PIL]): s ^= 256
        nul = t in np.r_[-PIL, PIL]; code = (127 << 9 if nul else 0) | s; w[i] = 0 if nul else (-1 if s else 1)
        if extra is not None: code ^= extra(t)
        for d in range(4): c[:, (t+d) % 1024] = code
    g = np.interp(np.arange(-512, 512), m, w); return c, g
def table(n):
    r = n['ratio'].reshape(4, 16); print('   offsets   ', ' '.join(f'{int(o):5d}' for o in np.r_[-PIL[::-1], PIL]))
    for s in range(4): print(f'   80 MHz #{s} dB', ' '.join(f'{x:5.1f}' for x in r[s]))
    P = n['P']; fl = np.concatenate([P[2048+s+505:2048+s+520] for s in (-1536, -512, 512)]); ed = np.concatenate([P[2048+s+470:2048+s+500] for s in (-1536, -512, 512)]); print('   empty tones between the 80 MHz blocks against the data beside them:', round(float(10*np.log10(fl.mean()/ed.mean())), 1), 'dB')
