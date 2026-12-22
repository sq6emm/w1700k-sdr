"""bf.py: the PHY's beamforming profile memory (PFMU) of band 2 through its port at BN+0x5004.. (stock TESTMODE WM e00acede.. / e00ada48)."""
from pil import *
B = 0x83280000; CMD = B+0x5004; WR = [B+0x5008+4*i for i in range(6)]+[B+0x51a4+4*i for i in range(24)]+[B+0x5900+4*i for i in range(30)]
RD = [B+0x5020+4*i for i in range(7)]+[B+0x513c+4*i for i in range(26)]+[B+0x540c]+[B+0x5700+4*i for i in range(33)]
def clk(t, on):
    if on: t.ck = (t.rd(B+4), t.rd(B+8)); t.wr([(B+8, t.ck[1] | 0x1fffe), (B+4, t.ck[0] | 0x1fffe)])
    else: t.wr([(B+4, t.ck[0]), (B+8, t.ck[1])])
def cmd(sel, p, idx, wr): return 1 << 26 | idx & 0x3ff | p << 10 | sel << 20 | (1 << 31 if wr else 1 << 30)
def put(t, sel, p, idx, words): t.w.run([rf.w32(a, v) for a, v in zip(WR, words)]+[rf.w32(CMD, cmd(sel, p, idx, 1)), rf.delay(5)])
def get(t, sel, p, idx, n):
    v = t.w.run([rf.w32(CMD, cmd(sel, p, idx, 0)), rf.delay(20)]+[rf.r32(a) for a in RD[:min(n, 28)]]); o = v[2:]
    for i in range(28, n, 28): o += t.w.run([rf.r32(a) for a in RD[i:min(n, i+28)]])
    return o
def tag1(p, nr, nc, ebf=1, dbw=4, lm=4, cb=3, ng=0, rows=(0, 1, 2, 3), bw=0x1ff): return [p | ebf << 10 | dbw << 11 | lm << 14 | (nr-1) << 18 | (nc-1) << 21 | cb << 24 | ng << 26, rows[0] << 7 | rows[1] << 23, rows[2] << 7 | rows[3] << 23, bw, 0x20202020, 0x20202020]
def tag2(se=0): return [se << 24, 0, 0]
def ang(phi11, psi21, phi21=0, psi31=0, phi31=0, psi41=0, phi22=0, psi32=0):
    """one segment's 14 words, angle codes (phi 9 bits, psi 7)"""
    w = [0]*14; w[0] = phi11 | psi21 << 9 | phi21 << 16 | psi31 << 25; w[1] = phi31 | psi41 << 9; w[3] = phi22 << 16 | psi32 << 25; return w
PSI45 = 64
def psi(deg): return int(np.clip(round(np.deg2rad(deg)/(np.pi/256)-.5), 0, 127))
def phi(deg): return int(round(np.deg2rad(deg)/(np.pi/256)-.5)) % 512
def fill(t, p, codes):
    """codes[seg, idx] = low 16 bits (phi11 | psi21 << 9) for a 2-antenna profile; segments are words 0, 14, 28, 42"""
    R = [WR[i] for i in (0, 14, 28, 42)]; ops = [rf.w32(a, 0) for a in WR[56:60]]; t.w.run(ops); ops = []
    for idx in range(codes.shape[1]):
        ops += [rf.w32(a, int(codes[s, idx])) for s, a in enumerate(R)]+[rf.w32(CMD, cmd(0, p, idx, 1)), rf.delay(1)]
        if len(ops) >= 96: t.w.run(ops); ops = []
    if ops: t.w.run(ops)
def bfon(t, p=1, on=True):
    if on: t.wr([(B+0x5000, t.rd(B+0x5000) | 2), (B+0x5230, t.rd(B+0x5230) | 0x418), (B+0x5490, t.rd(B+0x5490) & 0x7fffffff)])
class SB(S2):
    pf = None
    def rate(s, r, mmss=0, win=7):
        if s.pf is not None: s.lw[3] = s.lw[3] & ~0x7f00ff00 | s.pf << 8 | 1 << 30
        S2.rate(s, r, mmss, win)
if __name__ == '__main__':
    def go():
        with S2() as t:
            t.off(); print('BN+4/8/44/5000/5230/5490', [hex(t.rd(B+a)) for a in (4, 8, 0x44, 0x5000, 0x5230, 0x5490, 0x5004)], 'lw', [hex(x) for x in t.lw[:8]])
            clk(t, 1)
            try:
                for s, n in ((1, 7), (2, 4)): print('tag', s, 'before', [hex(x) for x in get(t, s, 1, 0, n)])
                put(t, 1, 1, 0, tag1(1, 2, 2)); put(t, 2, 1, 0, tag2(0))
                for s, n in ((1, 7), (2, 4)): print('tag', s, 'after', [hex(x) for x in get(t, s, 1, 0, n)])
                pat = [0x11110000+i*0x101 for i in range(30)]
                for idx in (0, 1, 100, 255, 256, 511, 512, 1023): put(t, 0, 1, idx, [v ^ idx << 20 for v in pat])
                for idx in (0, 1, 100, 255, 256, 511, 512, 1023): print('data', idx, ' '.join(f'{x:08x}' for x in get(t, 0, 1, idx, 67)))
            finally: clk(t, 0)
            print('BN+4/8', [hex(t.rd(B+a)) for a in (4, 8)])
    persist(go)
