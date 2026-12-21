"""pleflush.py [flush]: show the band-2 ALTX queue (PID 2 QID 0x1c TGID 2) and optionally move all its frames to the free queue 0x7f."""
import sys, time
sys.path.insert(0, '/home/dawszy/git/my/w1700k-sdr/host')
from w1700k import config as c, rf
from w1700k.unit import Unit
from w1700k.wm import Wm
P = 0x820c0000
with Wm(Unit(c.load().unit)) as w:
    w.unlock_tx()
    def q(wlan):
        r = w.run([rf.w32(P + 0x3e0, 0x9c220000 | wlan), rf.delay(5), rf.r32(P + 0x3e8), rf.r32(P + 0x3ec)])
        return r[2] & 0x1fff, r[2] >> 16 & 0x1fff, r[3] & 0x1fff
    for wl in (0xfff, 0, 3):
        print('wlan %03x head %04x tail %04x pkts %d' % ((wl,) + q(wl)))
    if sys.argv[1:] == ['flush']:
        arb = w.run([rf.r32(0x830e3000)])[0]
        w.run([rf.rmw32(0x830e3000, 1 << 8, 1 << 8)])
        for wl in (0xfff, 0, 3):
            h, t, n = q(wl)
            if not n:
                continue
            w.run([rf.w32(P + 0x334, t << 16 | h), rf.w32(P + 0x338, 0x7f00c000), rf.w32(P + 0x340, 0x1fff),
                   rf.w32(P + 0x330, 0x9c93a000 | wl)])
            for _ in range(50):
                s = w.run([rf.r32(P + 0x33c)])[0]
                if not s >> 31:
                    break
            print('dequeue wlan %03x: status %08x (err %d)' % (wl, s, s >> 30 & 1))
        w.run([rf.w32(0x830e3160, 0x11f), rf.rmw32(0x830e3000, 1 << 8, arb & 1 << 8)])
        for wl in (0xfff, 0, 3):
            print('after: wlan %03x head %04x tail %04x pkts %d' % ((wl,) + q(wl)))
        print('qempty %08x freepg %08x' % tuple(w.run([rf.r32(P + 0x360), rf.r32(P + 0x3a0)])))
