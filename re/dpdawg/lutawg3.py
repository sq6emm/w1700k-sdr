"""TRANSMITS (band 0 chain 1, into the load): DPD path on as in the stock training; how the LUT contents act on the tone."""
from lutawg1 import *
lutw = [0xa000 + (n << 8) + 4*i for n in range(10) for i in range(32)]
pg = txclient.Page(); time.sleep(0.3); key(pg)
try:
    with Wm(Unit(c.load().unit)) as w:
        w.unlock_tx(); saved = cw.apply(w, base)
        def rd(l): return [v for k in range(0, len(l), 64) for v in w.run([rf.r32(ch(o)) for o in l[k:k+64]])]
        def wr(l, vals):
            for k in range(0, len(l), 64): w.run([rf.w32(ch(o), v) for o, v in zip(l[k:k+64], vals[k:k+64])])
        try:
            L0 = rd(lutw)
            meas('base')
            st = [('m', ch(0xaf00), M, 0), ('m', ch(0xaf04), M, 0xe3000000), ('m', ch(0xaf08), M, 0xaa000000)]
            s = cw.apply(w, st)
            for v in (0, 0x20, 0x40, 0x80, 0xc0, 0xff, 0x1c0, 0x180, 0x00400000, 0x01000000, 0x04000000): wr(lutw, [v]*len(lutw)); meas(f'all LUT {v:#x}')
            for n in range(10):
                wr(lutw, [0xc0 if (o >> 8 & 15) == n else 0 for o in lutw]); meas(f'only LUT {n} = 0xc0')
            wr(lutw, [0xc0]*len(lutw))
            for t, b4, b8 in [('af04 only', 0xe3000000, 0), ('af08 only', 0, 0xaa000000)] + [(f'af04 -b{b}', 0xe3000000 & ~(1 << b), 0xaa000000) for b in (24, 25, 29, 30, 31)] + [(f'af08 -b{b}', 0xe3000000, 0xaa000000 & ~(1 << b)) for b in (25, 27, 29, 31)] + [('sum af04 [19:10]=0x40', 0xe3010000, 0xaa000000), ('0x100', 0xe3040000, 0xaa000000), ('[9:0]=0x100', 0xe3000100, 0xaa000000)]:
                w.run([rf.w32(ch(0xaf04), b4), rf.w32(ch(0xaf08), b8)]); meas(t)
            wr(lutw, L0); cw.restore(w, st, s); meas('end')
        finally: cw.restore(w, base, saved)
finally: print('unkey', pg.call(op='tx', on=False).get('ok'))
