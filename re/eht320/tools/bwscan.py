"""bwscan.py: in TXFD mode 3 the MAC falls back to 20 MHz: which MAC or PHY bit keeps 320? Also reports any other change of the TXV. TRANSMITS (dummy loads). bwscan.json"""
import sys; _A = sys.argv[1:]; sys.argv = sys.argv[:1]
from mode3h import *; import gapscan as G
AR = [a for g in ('agg', 'arb', 'tmac') for a in G.GROUPS[g]]+[0x830e2000, 0x830e2004, 0x830e2008, 0x830e200c, 0x830e2010, 0x830e2014, 0x830ee000, 0x830ee004, 0x830ee008, 0x830ee00c]+[0x830e4200+4*i for i in range(0x3c, 0x90)]+[0x830e4400+4*i for i in range(16)]
MODE = int(os.environ.get('MODE', 3)); OUT = f'bwscan{MODE}.json'; done = json.load(open(OUT)) if os.path.exists(OUT) else {}; jobs = [(a, b) for a in AR for b in range(32) if f'{a:x}.{b}' not in done]; print(len(jobs), flush=True)
def go():
    with Stream() as t:
        setup(t, 100, secs=900); alive(t); t.wr([(R12, MODE << 4)]); time.sleep(.1); sig = lambda: tuple(t.w.run([rf.r32(0x8328a830), rf.r32(0x8328a858), rf.r32(0x8328a840)])); base = sig(); print('base', [hex(x) for x in base], flush=True)
        while jobs:
            a, b = jobs.pop(0); o = t.rd(a); t.wr([(a, o ^ 1 << b)]); st = (t.rd(a) ^ o) >> b & 1; s = base
            if st: c0 = t.rd(0x8328c084); time.sleep(.03); s = sig(); c1 = t.rd(0x8328c084)
            t.wr([(a, o)]); done[f'{a:x}.{b}'] = (st, s); json.dump(done, open(OUT, 'w'))
            if st and (s != base or c1 == c0):
                time.sleep(.04); print(f'{a:x} bit {b} (was {o:08x})', [hex(x) for x in s], 'PPDUs', (c1-c0) & 0xffff, 'restored', [hex(x) for x in sig()], flush=True)
                c0 = t.rd(0x8328c084); time.sleep(.05)
                if t.rd(0x8328c084) == c0: raise Dead('stopped')
        t.stop()
persist(go, 20)
