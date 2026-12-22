"""NO TRANSMISSION. Step 1 (needs wide_store.patch in the DSP image): DSP core 0 writes DPD table bank 0 of band 0 chain 1
(32 words, not in the path at rest) with 4-, 8- and 16-byte stores; words/s and read-back. Restores the table."""
import os, sys, time
R = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '../../..'))
sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), R + '/tools/txbench', R + '/host']
import dspbench
from w1700k import config as c, rf
from w1700k.unit import Unit
from w1700k.wm import Wm
T = 0x8301a000; D = 0x86200000; N = 320000; M = 0x07ff01ff
pat = [((i*0x9e3779b9) ^ 0x13579bdf) & M for i in range(32)]
rd = lambda w: w.run([rf.r32(T + 4*i) for i in range(32)])
wr = lambda w, v: w.run([rf.w32(T + 4*i, x) for i, x in enumerate(v)])
with Wm(Unit(c.load().unit)) as w:
    ok, v = dspbench.safe(w); print('core 0', ok, v)
    if not ok: raise SystemExit('DSP core 0 not idle in our program')
    old = rd(w)
    try:
        wr(w, pat); print('table is writable:', rd(w) == pat)
        w.run([rf.w32(D + 0xd000 + 4*i, x) for i, x in enumerate(pat)])
        for width in (4, 8, 16):
            wr(w, [0]*32)
            r = dspbench.bench(w, T, N, 8, width, T, 128)     # ADDR2 must not be 0: occ.c then takes VALUE2 = VALUE
            g = rd(w)
            print(f'{width:2} bytes: {r["cycles"]/N:.1f} cycles a store, {N*width/4/(r["cycles"]/640):.1f} M words/s; words right {sum(a == b for a, b in zip(g, pat))}/32', flush=True)
    finally:
        wr(w, old); print('restored', rd(w) == old)
