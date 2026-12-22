"""ofdmscan.py [START END]: one bit at a time in the PHY's OFDM transmit registers (band 2 BN + 0xb000.. by default) while the endless stream runs; band 1's
receiver says whether the symbol (CP repeat, 13.6 us period), the pilots or the power changed. TRANSMITS (dummy loads). Results: ofdmscan.json."""
import sys; _A = sys.argv[1:]; sys.argv = sys.argv[:1]
from timeline import *
import iq, subprocess, gapcap
B2 = 0x83280000; PIL = np.array([18, 86, 152, 220, 266, 334, 400, 468]); PT = np.concatenate([c+s*PIL for c in (-1536, -512, 512, 1536) for s in (1, -1)])
def look(settle=.12, tries=6):
    for _ in range(tries):
        o = look1(settle)
        if 'pil' in o and o['p'] > -22: break
    return o
def look1(settle):
    """CP correlation at lags 4096 (and the symbol period found), pilot kurtosis (1: constant modulus; ~1.4-2: data), power"""
    time.sleep(settle); x = np.asarray(iq.grab(64)[2]); x = x-x.mean(); f = 320; p = (abs(x[:len(x)//f*f])**2).reshape(-1, f).mean(1); hi = np.percentile(p, 90); on = p > hi/4
    e = np.flatnonzero(np.diff(np.concatenate([[0], on.astype(int), [0]]))).reshape(-1, 2); a, b = e[np.argmax(e[:, 1]-e[:, 0])]; y = x[a*f:b*f]; out = dict(p=round(float(10*np.log10(hi+1e-20)), 1), us=int(b-a))
    if len(y) < 60000: return out
    c = y[:-4096]*y[4096:].conj(); w = np.cumsum(np.concatenate([[0], c])); s = abs(w[256:]-w[:-256]); P = np.cumsum(np.concatenate([[0], abs(y)**2])); s = s/(P[256:len(s)+256]-P[:len(s)]+1e-20); best = max(range(4096+32, 4096+1100, 32), key=lambda L: s[:len(s)//L*L].reshape(-1, L).mean(0).max()); m = s[:len(s)//best*best].reshape(-1, best).mean(0); o = int(m.argmax()); out.update(cp=round(float(m[o]), 2), period=best)
    X = np.array([np.fft.fftshift(np.fft.fft(y[i+192:i+192+4096])) for i in range(o, len(y)-4400, best)])[6:-3]
    if len(X) > 8:
        Q = X/np.sqrt((abs(X)**2).mean(0)); k = (abs(Q)**4).mean(0); out.update(pil=round(float(np.median(k[PT+2048])), 2), dat=round(float(np.median(k[PT+2048+3])), 2))
    return out
if __name__ == '__main__':
    lo, hi = (int(a, 16) for a in (_A or ['b000', 'b100'])[:2]); OUT = 'ofdmscan.json'; done = json.load(open(OUT)) if os.path.exists(OUT) else {}; SKIP = {0xb010}
    jobs = [(B2+o, b) for o in range(lo, hi, 4) if o not in SKIP for b in range(32) if f'{B2+o:x}.{b}' not in done]; print(len(jobs), 'bits', flush=True)
    while jobs:
        try:
            gapcap.recv(320000000)
            with Stream() as t:
                setup(t, 300, secs=900); alive(t); time.sleep(.3); base = look(); print('base', base, look(), look(), flush=True); ok = base.get('cp', 0) > .3
                while ok and jobs:
                    a, b = jobs.pop(0); o = t.rd(a); t.wr([(a, o ^ 1 << b)]); r = t.rd(a); st = (r ^ o) >> b & 1; q = None
                    if st:
                        q = look(); n = t.rd(0x8328c084); time.sleep(.02); q['run'] = (t.rd(0x8328c084)-n) & 0xffff; t.wr([(a, o)])
                        odd = abs(q['p']-base['p']) > 2 or q.get('period') != base['period'] or abs(q.get('cp', 0)-base['cp']) > .2 or abs(q.get('pil', 0)-base['pil']) > .15 or q['run'] < 4
                        if odd: g = look(); print(f'{a:x} bit {b} (was {o:08x}):', q, 'restored:', g, flush=True); ok = g.get('cp', 0) > .3
                    done[f'{a:x}.{b}'] = (hex(o), st, q); json.dump(done, open(OUT, 'w'))
                t.stop()
        except Exception as e: print('lost:', repr(e)[:150], flush=True)
        if jobs: print(subprocess.run(['./acload.sh'], capture_output=True, text=True).stdout.strip()[:60], flush=True)
