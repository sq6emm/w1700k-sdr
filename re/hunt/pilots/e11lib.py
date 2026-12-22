"""e11.py: two streams on three antennas (chains 1 and 2 held in standby, only chain 0 radiates): row 0 of the steering matrix = (1, e^{j beta(k)})/sqrt 2
with beta cancelling the 400 ns cyclic shift of stream 2 and turning it by 180 deg, so that the pilots, equal in both streams, cancel at port 0."""
from e10lib import *
def hold(t, c):
    """chain c's analog bank in standby under software control; returns what to put back"""
    o = t.w.read_rf([(0x20 | c, 0x10), (0x20 | c, 0x11)]); t.w.run([rf.aw(rf.reg(2, c, 0x10), 0x000023c1), rf.aw(rf.reg(2, c, 0x11), o[1] | 1 << 31)]); return o
def release(t, c, o): t.w.run([rf.aw(rf.reg(2, c, 0x11), o[1]), rf.aw(rf.reg(2, c, 0x10), o[0])])
def en(t): return ['%08x' % v for v in t.w.read_rf([(0x20 | c, 0x80) for c in range(4)])]
def fillw(t, p, W14):
    """W14[idx] = {word: value} of one segment, the same in all four"""
    ops = [rf.w32(a, 0) for a in WR[:60]]
    for idx in range(1024):
        o = [rf.w32(WR[14*s+w], v) for s in range(4) for w, v in W14[idx].items()]+[rf.w32(CMD, cmd(0, p, idx, 1)), rf.delay(1)]
        if len(ops)+len(o) > 110: t.w.run(ops); ops = []
        ops += o
    t.w.run(ops)
def row(slope, const, ps=64):
    r = []
    for idx in range(1024):
        i = idx if idx < 512 else idx-1024; m = 4*((i+0)//4); b = phi((slope*11.25*m+const) % 360); w = ang(0, ps, phi22=b); r.append({0: w[0], 3: w[3]})
    return r
