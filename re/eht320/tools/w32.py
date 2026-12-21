"""w32.py ADDR=VAL ... (our WM, TXUN) ; prints read-back"""
import sys
sys.path.insert(0, '/home/dawszy/git/my/w1700k-sdr/host')
from w1700k import config as c, rf
from w1700k.unit import Unit
from w1700k.wm import Wm
P = [tuple(int(x, 16) for x in a.split('=')) for a in sys.argv[1:]]
with Wm(Unit(c.load().unit)) as w:
    w.unlock_tx(); w.run([rf.w32(a, v) for a, v in P])
    print(' '.join(f'{a:08x}={v:08x}' for (a, _), v in zip(P, w.run([rf.r32(a) for a, _ in P]))))
