"""mode3p.py: does TXFD mode 3 send our payload? Runs with payload A, B, A (one PPDU over and over); symbols at the same place after the gap compared. TRANSMITS (dummy loads)."""
import sys; _A = sys.argv[1:]; sys.argv = sys.argv[:1]
from mode3h import *
TR = 0x830e4010; NS = 100
def after_gap(x):
    """the capture from the end of an 18 us gap on (fine-aligned on the rising edge), or None"""
    x = x-x.mean(); p = (abs(x[:len(x)//32*32])**2).reshape(-1, 32).mean(1); hi = np.percentile(p, 90); q = np.convolve(p, np.ones(100)/100, 'valid') < hi/20
    if not q.any(): return None
    e = np.flatnonzero(q)[-1]+100; j = np.flatnonzero(p[e-5:] > hi/8)
    if not len(j): return None
    j = j[0]+e-5; return x[j*32-64:]
def run(seed, n=3, mode=3):
    rng = np.random.default_rng(seed); L, F = lens_for(NS); per = len(F); fr = [A.X.frame_bytes(n=26, seq=29+k)+rng.bytes(F[k]-26) for k in range(per)]; out = []
    with Stream() as t:
        t.memory(fr); t.start(per, per, F[0], F[-1], 600, NS*13.6+60+2.05*per); alive(t); o = t.rd(TR); t.wr([(TR, o ^ 1 << 28)]); t.wr([(R12, mode << 4)]); time.sleep(.1)
        for _ in range(40):
            z = after_gap(np.asarray(iq.grab(256)[2]))
            if z is not None and len(z) > 320*700: out.append(z[:320*700].astype(np.complex64))
            if len(out) == n: break
        t.wr([(R12, mode << 4 | 1)]); t.wr([(R12, 0), (TR, o)]); t.stop()
    print('seed', seed, 'mode', mode, len(out), 'captures', flush=True); return np.array(out), fr
def cmp(a, b):
    # fine lag from the first 40 us, then per-100-us correlation
    N = 12800; best = max(range(-200, 201), key=lambda l: abs(np.vdot(a[400:N], b[400+l:N+l]))); o = []
    for s in range(400, min(len(a), len(b))-32000-300, 32000): u, v = a[s:s+32000], b[s+best:s+best+32000]; o.append(round(float(abs(np.vdot(u, v))/np.sqrt(np.vdot(u, u).real*np.vdot(v, v).real)), 2))
    return best, o
def go():
    gapcap.recv(320000000); A1, fa = run(1); B1, fb = run(2); A2, _ = run(1); np.savez('../dumps/mode3p.npz', a=A1, b=B1, a2=A2, fa=np.frombuffer(b''.join(fa), np.uint8), lens=[len(f) for f in fa], fb=np.frombuffer(b''.join(fb), np.uint8))
    print('A with A, one run ', cmp(A1[0], A1[1])); print('A with A, two runs', cmp(A1[0], A2[0])); print('A with B          ', cmp(A1[0], B1[0]))
if __name__ == "__main__": persist(go)
