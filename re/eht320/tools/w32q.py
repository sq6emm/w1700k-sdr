import sys
sys.path.insert(0, '/home/dawszy/git/my/w1700k-sdr/host')
from w1700k import config as c, rf
from w1700k.unit import Unit
from w1700k.wm import Wm
with Wm(Unit(c.load().unit)) as w:
    w.unlock_tx()
    for arg in sys.argv[1:]:
        a, _, v = arg.partition('=')
        if v:
            w.run([rf.w32(int(a, 16), int(v, 16))])
        print(a, '%08x' % w.run([rf.r32(int(a, 16))])[0])
