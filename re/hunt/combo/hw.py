"""hw.py OUTDIR WFILE...: each file streamed on band 2, chain 0 only, and captured with band 1. TRANSMITS (dummy loads). Run under the lock."""
import sys, os; _ARG = sys.argv[1:]; sys.argv = sys.argv[:1]
H = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); R = os.path.dirname(os.path.dirname(H)); T = R+'/re/eht320/tools'; os.chdir(T); sys.path[:0] = [H+'/pilots', T, R+'/host']
from e15 import *
SECS = float(os.environ.get('SECS', 0)); GI3 = [0]; VAR = float(os.environ.get('PHI11', -.5)); TAG = os.environ.get('TAG', '')
def fill11(t, p, half):
    """as fillf(CASES['cancel (180 deg)']), and phi11 = half * phi22's slope, which shares the rotation between the two columns"""
    ops = [rf.w32(a, 0) for a in WR[:60]]
    for idx in range(1024):
        i = idx if idx < 512 else idx-1024; m = 4*(i//4); w = ang(phi((half*11.25*m) % 360), 64, phi22=phi((11.25*m+180) % 360)); o = [rf.w32(WR[14*s+q], w[q]) for s in range(4) for q in (0, 3)]+[rf.w32(CMD, cmd(0, p, idx, 1)), rf.delay(2)]
        if len(ops)+len(o) > 110: t.w.run(ops); ops = []
        ops += o
    t.w.run(ops)
class C2(SB):
    def rate(s, r, mmss=0, win=7):
        SB.rate(s, r, mmss, win); s.lw[5] = s.lw[5] & ~(3 << 24) | GI3[0] << 24; s.tables()
def cap(n):
    K = []; seen = set()
    for _ in range(3*n):
        x = np.asarray(iq.grab(256)[2]); h = hash(x[:4096].tobytes())
        if h in seen: time.sleep(.05); continue
        seen.add(h); K.append(np.stack([x.real, x.imag], 1)*8191)
        if len(K) >= n: break
    return np.round(np.array(K)).astype(np.int16)
def main(out, files, n=int(os.environ.get('NCAP', 10))):
    left = list(files)
    def go():
        gapcap.recv(320000000)
        while left:
            f = left[0]; d = np.load(f); nss, mcs, gi, ns = (int(d[k]) for k in ('nss', 'mcs', 'gi', 'ns')); o = np.r_[0, np.cumsum(d['lens'])]; fr = [d['bytes'][a:b].tobytes() for a, b in zip(o, o[1:])]
            C2.nss, C2.mcs, C2.spe = nss, mcs, 0; C2.pf = 1 if nss == 2 else None; GI3[0] = 3 if gi == 128 else 0
            with C2() as t:
                t.off(); sv = {c: hold(t, c) for c in (1, 2)}
                try:
                    assert en(t)[1:3] == ['000023c1']*2
                    if nss == 2: clk(t, 1); put(t, 1, 1, 0, tag1(1, 3, 2)); put(t, 2, 1, 0, tag2(0)); fill11(t, 1, VAR); t.wr([(B+0x5254, t.rd(B+0x5254) | 1 << 19)]); clk(t, 0); bfon(t)
                    per = int(d['per']) if 'per' in d.files else len(fr); t.memory(fr); t.start(per, len(fr), len(fr[0]), len(fr[per-1]), 90+SECS, ns*(4096+gi)/320+60+2.05*per); alive(t); time.sleep(SECS); time.sleep(.2); K = cap(n); st = t.status(); e = t.err()
                    np.savez(f'{out}/c_{os.path.basename(f)[:-4]}{TAG}.npz', iq=K); print(os.path.basename(f), len(K), 'captures', st, [hex(x) for x in e], 'TXV len', t.rd(0x8328a858) & 0x3fffff, 'want', int(d['L']), 'TXV3', hex(t.rd(0x8328a83c)), 'rms', round(float(np.sqrt((K.astype(float)**2).mean())), 1), 'peak', int(abs(K).max()), flush=True)
                finally:
                    t.stop(); t.wr([(B+0x5254, t.rd(B+0x5254) & ~(1 << 19))])
                    for c, o_ in sv.items(): release(t, c, o_)
            left.pop(0)
    persist(go)
main(_ARG[0], _ARG[1:])
