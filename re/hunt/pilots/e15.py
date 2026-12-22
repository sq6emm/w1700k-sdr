"""e15.py: smoothing bypassed (BN+0x5254 bit 19), row 0 = (1, -e^{+j theta(k)})/sqrt 2: pilots of the two streams cancel at port 0. Only chain 0 radiates."""
from e11lib import *
def fillf(t, p, F):
    """F(i) -> (psi21, phi22) codes for entry i = -512..511, all four segments"""
    ops = [rf.w32(a, 0) for a in WR[:60]]
    for idx in range(1024):
        ps, b = F(idx if idx < 512 else idx-1024); w = ang(0, ps, phi22=b); o = [rf.w32(WR[14*s+q], w[q]) for s in range(4) for q in (0, 3)]+[rf.w32(CMD, cmd(0, p, idx, 1)), rf.delay(2)]
        if len(ops)+len(o) > 110: t.w.run(ops); ops = []
        ops += o
    t.w.run(ops)
def sl(c0, off=0, fine=0): return lambda i: (64, phi((11.25*((i+off) if fine else 4*((i+off)//4))+c0) % 360))
CASES = {'add (0 deg)': sl(0), 'cancel (180 deg)': sl(180), 'cancel, entry phase of its own index': sl(180, 0, 1), 'cancel, +1 tone': sl(180+11.25), 'cancel, +2 tones': sl(180+22.5)}
def run(names, cases, out, mcs=4, meas=lambda: measure(8), rep=None):
    OUT = {}
    def go():
        gapcap.recv(320000000); S2.nss, S2.spe, SB.pf, S2.mcs = 2, 0, 1, mcs
        for nm in names:
            if nm in OUT: continue
            with SB() as t:
                t.off(); sv = {c: hold(t, c) for c in (1, 2)}
                try:
                    assert en(t)[1:3] == ['000023c1']*2
                    clk(t, 1); put(t, 1, 1, 0, tag1(1, 3, 2)); put(t, 2, 1, 0, tag2(0)); fillf(t, 1, cases[nm]); t.wr([(B+0x5254, t.rd(B+0x5254) | 1 << 19)]); clk(t, 0); bfon(t)
                    setup2(t, 200 if mcs else 250, 60); alive(t); time.sleep(.2); n = meas(); e = en(t)
                    if n is not None: OUT[nm] = n; (rep or (lambda a, b: (show(a+', port 0 only', b), table(b))))(nm, n)
                    print('enables', e, 'err', [hex(x) for x in t.err()], flush=True)
                finally:
                    t.stop(); t.wr([(B+0x5254, t.rd(B+0x5254) & ~(1 << 19))])
                    for c, o in sv.items(): release(t, c, o)
    persist(go); np.save(out, OUT, allow_pickle=True); return OUT
if __name__ == '__main__': run(list(CASES), CASES, 'e15.npy')
