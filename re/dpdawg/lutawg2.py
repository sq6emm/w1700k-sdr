"""TRANSMITS (band 0 chain 1, into the load): group tests of DPD enables with the LUTs far from flat."""
from lutawg1 import *
lutw = [0xa000 + (n << 8) + 4*i for n in range(10) for i in range(32)]
memt = [t + 4*i for t in (0x9000, 0x9500, 0x9a00, 0xb000, 0xb500) for i in list(range(112)) + list(range(128, 144)) + list(range(160, 176))]
pg = txclient.Page(); time.sleep(0.3); key(pg)
try:
    with Wm(Unit(c.load().unit)) as w:
        w.unlock_tx()
        saved = cw.apply(w, base)
        def rd(l): return [v for k in range(0, len(l), 64) for v in w.run([rf.r32(ch(o)) for o in l[k:k+64]])]
        def wr(l, vals):
            for k in range(0, len(l), 64): w.run([rf.w32(ch(o), v) for o, v in zip(l[k:k+64], vals[k:k+64])])
        try:
            print('af writable', [hex(x) for x in w.run([rf.w32(ch(0xaf00), M), rf.w32(ch(0xaf04), M), rf.w32(ch(0xaf08), M), rf.r32(ch(0xaf00)), rf.r32(ch(0xaf04)), rf.r32(ch(0xaf08)), rf.w32(ch(0xaf00), 0), rf.w32(ch(0xaf04), 0), rf.w32(ch(0xaf08), 0)])])
            ff = w.run([rf.r32(bn(0xff00 + 4*i)) for i in range(64)]); print('ff00..', [hex(v) for v in ff])
            L0 = rd(lutw)
            m19 = [('m', ch(0xd010), 1 << 19, 1 << 19)]; s19 = cw.apply(w, m19); M0 = rd(memt)
            meas('base')
            wr(lutw, [0x00800020]*len(lutw)); wr(memt, [0x08000800 & 0x07ff3fff | 0x02000400]*len(memt)); print('mem rb', hex(w.run([rf.r32(ch(0x9010))])[0]))
            meas('tables changed, MEM_EN')
            AF = lambda v0, v4, v8: [('m', ch(0xaf00), M, v0), ('m', ch(0xaf04), M, v4), ('m', ch(0xaf08), M, v8)]
            SEL = [('m', bn(0xff00), 0x70f, 0x600), ('m', bn(0xff44), 0x3ff, 7)] + [('m', bn(o), M, M) for o in range(0xff48, 0xff64, 4)]
            MEM = [('m', ch(0xd374), 0x90000000, 0x90000000), ('m', ch(0xd378), 0x3e000000, 0x32000000), ('m', ch(0xd37c), M, 0x7fff0000), ('m', ch(0xd010), 0x90000, 0x90000)]
            MAN = [('m', ch(0xd000), 1 << 25, 1 << 25)]
            CLK = lambda n: [('m', ch(0xd004), 7 << 13, n << 13)]
            DS = [('m', bn(0xfc04), 1 << 21, 1 << 21)]; FF = [('m', bn(0xfc04), 0x80a00000, 0x80a00000)]
            stock = AF(0, 0xe3000000, 0xaa000000)
            G = {'AF ones': AF(M, M, M), 'AF 0,1,1': AF(0, M, M), 'AF 0,1,0': AF(0, M, 0), 'AF 0,0,1': AF(0, 0, M), 'AF stock': stock, 'SEL': SEL, 'SEL+AFstock': SEL + stock, 'SEL+AF ones': SEL + AF(M, M, M), 'SEL+AF011': SEL + AF(0, M, M),
                 'SEL+AFstock+DS': SEL + stock + DS, 'SEL+AF011+DS': SEL + AF(0, M, M) + DS, 'SEL+AF111+FF': SEL + AF(M, M, M) + FF,
                 'MEM': MEM, 'MEM+DS': MEM + DS, 'MEM+FF': MEM + FF, 'MEM+SEL': MEM + SEL, 'MEM+SEL+AF011+FF': MEM + SEL + AF(0, M, M) + FF,
                 **{f'MAN clk{n}': MAN + CLK(n) for n in range(8)}, **{f'MAN clk{n}+SEL+AF011+DS': MAN + CLK(n) + SEL + AF(0, M, M) + DS for n in range(8)},
                 **{f'MAN clk{n}+MEM+FF': MAN + CLK(n) + MEM + FF for n in range(8)}}
            for t, seq in G.items():
                s2 = cw.apply(w, seq); meas(t); cw.restore(w, seq, s2)
            wr(memt, M0); wr(lutw, L0); cw.restore(w, m19, s19); meas('end')
        finally: cw.restore(w, base, saved)
finally: print('unkey', pg.call(op='tx', on=False).get('ok'))
