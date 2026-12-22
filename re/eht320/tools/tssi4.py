"""tssi4.py: the TSSI loop cleared, run for N PPDUs, then stopped: which N leave the transmitter on? TRANSMITS (dummy loads)."""
import sys; _A = sys.argv[1:]; sys.argv = sys.argv[:1]
from runs import *; import iq, gapcap
F = 0x8328fd00
def go():
    gapcap.recv(40000000)
    with Stream() as t:
        setup(t, 100, secs=600); time.sleep(.3); alive(t); a, c = t.rd(F) & 0x7fffffff, t.rd(F+8)
        for clr in (1, 0):
            for n in (0, 1, 2, 4, 6, 7, 8, 9, 11, 13, 15, 16, 17, 20, 24, 28):
                r = []
                for _ in range(3):
                    ops = [rf.w32(F, a)]+([rf.w32(F+8, c | 1 << 31), rf.delay(20), rf.w32(F+8, c)] if clr else [])+[rf.w32(F, a | 1 << 31)]+[rf.delay(1735)]*n+[rf.w32(F, a)]; t.w.run(ops); time.sleep(.04)
                    p = np.concatenate([env(np.asarray(iq.grab(256)[2]), 10) for _ in range(2)]); r.append(round(float((p > -40).mean()), 2))
                print('clear' if clr else 'no clear', 'N', n, 'on air', r, flush=True); alive(t)
        t.stop()
persist(go)
