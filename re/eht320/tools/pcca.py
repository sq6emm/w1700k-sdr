import sys, time
sys.path.insert(0, '/home/dawszy/git/my/w1700k-sdr/host')
from w1700k import config as c, rf
from w1700k.unit import Unit
from w1700k.wm import Wm
rst = int(sys.argv[1], 0) if len(sys.argv) > 1 else 0
with Wm(Unit(c.load().unit)) as w:
    w.unlock_tx()
    if rst:
        cur = w.run([rf.r32(0x83280014)])[0]
        w.run([rf.w32(0x83280014, cur | rst), rf.delay(10), rf.w32(0x83280014, cur)])
        print('reset pulse', hex(rst), 'on', hex(cur))
    w.run([rf.r32(0x830eda70), rf.r32(0x830ed020)]); time.sleep(0.5)
    p, idle = w.run([rf.r32(0x830eda70), rf.r32(0x830ed020)])
    print('P_CCA us/0.5s', p, 'idle', idle & 0xffff)
