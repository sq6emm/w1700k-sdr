"""pletag.py: fill the PLE SRAM seen through 0xa0000000|fid<<15 (64-B pages, 4-KB wrap) with tags 0xA5000000 | word_index."""
import sys, time
sys.path.insert(0, '/home/dawszy/git/my/w1700k-sdr/host')
from w1700k import config as c, rf
from w1700k.unit import Unit
from w1700k.wm import Wm
t = time.time()
with Wm(Unit(c.load().unit)) as w:
    w.unlock_tx()
    for n in range(0, 0x2000, 64):
        base = 0xa0000000 | n << 15
        for j in range(0, 1024, 128):
            w.run([rf.w32(base + 4 * (j + i), 0xA5000000 | (n * 16 + j + i)) for i in range(128)])
    chk = w.run([rf.r32(0xa0000000 | 64 << 15), rf.r32(0xa0000000 | 1 << 15), rf.r32(0xa0000000 | 0x1fff << 15)])
print('done in %.1fs, check' % (time.time() - t), ['%08x' % v for v in chk])
