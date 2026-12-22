import sys; ARGS0 = sys.argv[1:]; sys.argv = sys.argv[:1]
from hh import *
O10, O11 = rf.reg(2, 1, 0x010), rf.reg(2, 1, 0x011); OUT = {}
SV = [None]
def ch1(t, off):
    """chain 1's analog bank held in standby (receiver blocks only, no PA), or back under the hardware's control"""
    if off: SV[0] = t.w.read_rf([(0x21, 0x10), (0x21, 0x11)]); t.w.run([rf.aw(O10, 0x000023c1), rf.aw(O11, SV[0][1] | 1 << 31)])
    elif SV[0]: t.w.run([rf.aw(O11, SV[0][1]), rf.aw(O10, SV[0][0])]); SV[0] = None
PM = PT % 1024                                       # pilot tones as profile indices
def sel(at, other): c = np.full((4, 1024), other); s = ((PT+2048)//1024); c[s, PM] = at; return c
