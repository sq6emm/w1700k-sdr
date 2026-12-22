"""stream.py: an endless A-MPDU stream, the WM's own feeder (firmware/stream/txa.h) over frames in the host's transmit memory. Library, and a test:
stream.py SECONDS [NSYM]: random payload; PPDUs, gaps and errors over the run. TRANSMITS (dummy loads)."""
import sys, os; ARGS = sys.argv[1:]
from ampdu import *
T0 = 0x90f280; MAGIC = 0x41505854
def lens_for(ns):
    L = (ns*39200-16)//8; left = L//128; F = []
    while left: f = min(31, left); F.append(f*128-8); left -= f
    return L, F
class Stream(Tx):
    def memory(s, frames):
        """every frame in its 4 KiB slot, up to 4096 of them"""
        for c in range(0, len(frames), 1024): s.put_host(frames[c:c+1024], c >> 10)
    def start(s, per, slots, ln, last, seconds, period_us, lead=1, keep=200, pace=0):
        # TMAC 0x4004 bit 16 cleared: with it set the first PPDU goes out 20 MHz wide (5 ms for 29 frames), and every later one starts at the wrong
        # frame; cleared, each PPDU is one whole set of `per` frames from the first on
        s.off(); s.flush(); s.edca(); s.no_report(); s.no_fill(); s.limits(per); s.rate(0x3cd); s.wr([(0x830e4004, s.rd(0x830e4004) & ~(1 << 16))]); s.period = period_us; s.per = per
        s.wr([(T0+4, 0), (T0+8, int(seconds*1e6/period_us)*per+lead), (T0+12, slots), (T0+16, per), (T0+20, ln | last << 16), (T0+24, lead | 3960 << 16), (T0+28, W | QN << 16 | int(os.environ.get('TID2', 3)) << 24), (T0+32, keep), (T0+0x2c, 0)]+[(T0+0x30+4*i, s.dma[i]) for i in range(4)])
        s.wr([(T0, MAGIC)]); time.sleep(.05); s.wr([(T0+0x2c, pace)]); s.c0 = s.rd(0x8328c084) & 0xffff; st = s.status(); s.w.run([rf.rmw32(ARB, 256, 0)]); s.held = s.hold_power(); return st
    def hold_power(s):
        """The TSSI loop, averaging 8 packets, mutes the transmitter for 8 PPDUs, drives it for 8, and so on. Cleared, let run for ~11 PPDUs and
        stopped there, it leaves the transmitter on for good (8..15 PPDUs: 15 times in 15)."""
        F = 0x8328fd00; a, c = s.rd(F) & 0x7fffffff, s.rd(F+8) & 0x7fffffff; n0 = 0
        for _ in range(100):                                              # PPDUs going out
            if (s.rd(0x8328c084)-s.c0) & 0xffff > 2: break
            time.sleep(.005)
        us = 11.5*(s.period+s.per*2.05+20); k = int(us//20000)+1          # counted by the WM: the host is 10 ms away
        v = s.w.run([rf.w32(F, a), rf.w32(F+8, c | 1 << 31), rf.delay(20), rf.w32(F+8, c), rf.w32(F, a | 1 << 31), rf.r32(0x8328c084)]+[rf.delay(int(us/k))]*k+[rf.w32(F, a), rf.r32(0x8328c084)]); return (v[-1]-v[5]) & 0xffff
    def status(s):
        v = s.w.run([rf.r32(T0+4), rf.r32(T0+0x24), rf.r32(T0+0x28), rf.r32(P+0x3a0), rf.r32(0x8328c084)]); return dict(state=v[0], queued=v[1], most_free=v[2], free=v[3] & 0xfff, ppdus=(v[4]-s.c0) & 0xffff)
    def stop(s): s.wr([(T0, 0)]); time.sleep(.005); s.off(); s.flush()
if __name__ == '__main__':
    secs, ns = float(ARGS[0]), int(ARGS[1]) if len(ARGS) > 1 else 380
    with Stream() as t:
        L, F = lens_for(ns); per = len(F); np_ = min(8, 4096//per); print(per, 'frames a PPDU,', np_, 'PPDUs in the loop')
        t.memory([A.X.frame_bytes(n=26, seq=1+k % per)+os.urandom(F[k % per]-26) for k in range(per*np_)]); print(t.start(per, per*np_, F[0], F[-1], secs, ns*13.6+53)); t1 = time.time()
        while time.time()-t1 < secs+.3:
            time.sleep(min(1, secs/5)); print(f'{time.time()-t1:.2f} s', t.status(), 'err', [hex(x) for x in t.err()], flush=True)
        t.stop(); print('TXV length', t.rd(0x8328a858) & 0x3fffff, 'wanted', L)
