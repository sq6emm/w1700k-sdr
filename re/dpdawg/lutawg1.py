"""TRANSMITS (band 0 chain 1, into the load): pattern-generator tone, then DPD LUT / MemDPD table and enable changes one at a time;
the received tone's level and the strongest other lines after each. Everything restored."""
import sys, time, os, json
R=os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '../..'))
sys.path.insert(0, R+'/re/eht320/tools'); sys.path.insert(0, R+'/tools/txbench'); sys.path.insert(0, R+'/host')
import numpy as np, iq, txclient, cw
from w1700k import config as c, rf
from w1700k.unit import Unit
from w1700k.wm import Wm
B, CH = 0, 1; M = 0xFFFFFFFF
bn = lambda o: cw.bn(B, o); wc = lambda o: cw.wfcomm(B, o); ch = lambda o: cw.chain_reg(B, CH, o)
TONE = int(os.environ.get('TONE', '0x82040100'), 0)     # bin 1, step 4 = +10 MHz
base = [('m', bn(0xfd00), 0x80000000, 0), ('m', wc(0xd4d0), M, (1 << (24 + CH)) | 0x101f1f01), ('m', wc(0xd4d8), M, 0x101f1f00),
        ('m', bn(0xfc04), M, 0x500), ('m', bn(0xfc00), M, TONE), ('m', bn(0xfc08), M, 0), ('m', bn(0xfc0c), M, 0x3420),
        ('m', bn(0x4), M, 0x1b600000), ('m', bn(0x8), M, 0x1b600000), ('m', bn(0xfc20), M, 1),
        ('m', bn(0xfc0c), M, 0x3421), ('m', bn(0xfc0c), M, 0x3420), ('m', bn(0xfc00), M, TONE | 1 << 30), ('m', ch(0xd008), 0xC0, 0xC0)]
def meas(tag):
    time.sleep(0.15); cc, r, x = iq.grab(64); N = 8192; s = len(x)//N
    P = (np.abs(np.fft.fftshift(np.fft.fft(x[:s*N].reshape(s, N)*np.hanning(N), axis=1), axes=1))**2).mean(0)
    p = 10*np.log10(P+1e-12); f = (np.arange(N)-N/2)*r/N/1e6; q = p.copy(); q[np.abs(f) < 0.3] = -200; out = []
    for _ in range(6):
        k = int(np.argmax(q)); out.append(f'{f[k]:.2f}:{p[k]:.1f}'); q[max(0, k-12):k+13] = -200
    print(f'{tag:34s} floor {np.median(p):5.1f} ', '  '.join(out), flush=True)
def key(pg, mode=os.environ.get('MODE','tone')):
    print('key', pg.call(op='tx', on=True, mode=mode, tone=1000, offset=0, power=0, timeout=40))
    for i in range(60):
        s = pg.last_stats() or {}
        if s.get('verified'): break
        time.sleep(0.25)
    print('verified', s.get('verified'))
if __name__ == '__main__':
    pg = txclient.Page(); time.sleep(0.3); key(pg)
    try:
        with Wm(Unit(c.load().unit)) as w:
            w.unlock_tx() if hasattr(w, 'unlock_tx') else None
            saved = cw.apply(w, base)
            try:
                meas('tone'); meas('tone again')
                regs = [0xaf00+4*i for i in range(18)] + [0xd000, 0xd004, 0xd008, 0xd010, 0xd048, 0xd04c, 0xd374, 0xd378, 0xd37c, 0xd3b0, 0xd3b4]
                print({hex(o): hex(v) for o, v in zip(regs, w.run([rf.r32(ch(o)) for o in regs]))})
                print('ff00..', [hex(v) for v in w.run([rf.r32(bn(o)) for o in (0xff00, 0xff44, 0xff48, 0xff4c, 0xff50)])])
                lut = [0xa000 + (n << 8) + 4*i for n in range(10) for i in range(32)]
                old = [v for k in range(0, len(lut), 64) for v in w.run([rf.r32(ch(o)) for o in lut[k:k+64]])]
                print('lut0', [hex(v) for v in old[:32]])
                def wl(vals):
                    for k in range(0, len(lut), 64): w.run([rf.w32(ch(o), v) for o, v in zip(lut[k:k+64], vals[k:k+64])])
                wl([0x20]*len(lut)); print('rb', hex(w.run([rf.r32(ch(0xa010))])[0])); meas('all LUTs amp 0x20')
                wl([0]*len(lut)); meas('all LUTs 0')
                wl(old); meas('LUTs back')
                tests = {'d000 b25 MANUAL_DPD': [('m', ch(0xd000), 1<<25, 1<<25)],
                         'd004 dpd clk sel 3': [('m', ch(0xd004), 7<<13, 3<<13)], 'd004 dpd clk sel 7': [('m', ch(0xd004), 7<<13, 7<<13)],
                         'd010 b16 PTN_MEM_SELECT': [('m', ch(0xd010), 1<<16, 1<<16)], 'd010 b19 MEM_EN': [('m', ch(0xd010), 1<<19, 1<<19)],
                         'd010 b0': [('m', ch(0xd010), 1, 1)],
                         'd374 MANUAL+EN': [('m', ch(0xd374), 0x90000000, 0x90000000)],
                         'd378 PTN_EN': [('m', ch(0xd378), 1<<25, 1<<25)], 'd378 CAL_MODE': [('m', ch(0xd378), 1<<20, 1<<20)],
                         'd374+d378 PTN': [('m', ch(0xd374), 0x90000000, 0x90000000), ('m', ch(0xd378), 1<<25, 1<<25)],
                         'all ptn + d010 16,19': [('m', ch(0xd374), 0x90000000, 0x90000000), ('m', ch(0xd378), 0x32000000, 0x32000000), ('m', ch(0xd010), 0x90000, 0x90000)],
                         'fc04 DPD_SEL': [('m', bn(0xfc04), 1<<21, 1<<21)], 'fc04 DPD_SEL+all': [('m', bn(0xfc04), 1<<21, 1<<21), ('m', ch(0xd374), 0x90000000, 0x90000000), ('m', ch(0xd378), 0x32000000, 0x32000000), ('m', ch(0xd010), 0x90000, 0x90000)]}
                for b in range(32): tests[f'af00 b{b}'] = [('m', ch(0xaf00), 1<<b, None)]
                for b in range(32): tests[f'af04 b{b}'] = [('m', ch(0xaf04), 1<<b, None)]
                for b in range(32): tests[f'af08 b{b}'] = [('m', ch(0xaf08), 1<<b, None)]
                cur = dict(zip((0xaf00, 0xaf04, 0xaf08), w.run([rf.r32(ch(o)) for o in (0xaf00, 0xaf04, 0xaf08)])))
                sel = os.environ.get('SEL', '')
                for t, seq in tests.items():
                    if sel and sel not in t: continue
                    seq = [(k, a, m, (~cur[a & 0xffff] & m) if v is None else v) for k, a, m, v in seq]
                    s2 = cw.apply(w, seq); meas(t); cw.restore(w, seq, s2)
                meas('end')
            finally: cw.restore(w, base, saved)
    finally: print('unkey', pg.call(op='tx', on=False).get('ok'))
