"""NO TRANSMISSION. Step 2: MEM_DMA (0x58000000) TX0 -> RX0 with the PHY as destination, by register writes alone (no WM call, so
no full unlock). Occupancy off, receiver stopped. Stages: python3 dma_phy.py dtcm | one | rate. Run them in that order.
  dtcm  control: 255 x 128 B into DSP core 0's DTCM (known to work, ~0.9 GB/s with 4 KiB; less here)
  one   a single 64-byte descriptor into DPD bank 0 of band 0 chain 1, read back, neighbours checked
  rate  255 x 128 B into the same bank, timed with the 1 MHz counter, for each burst size
--dry prints the programs and touches nothing."""
import os, sys, time
R = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '../../..'))
sys.path[:0] = [R + '/host']
from w1700k import config as c, rf
from w1700k.unit import Unit
from w1700k.wm import Wm
E = 0x58000000; TXR, RXR, SRC = 0x00934000, 0x00935000, 0x00936000
LUT = 0x8301a000; TCM = 0x8620d000; CNT = 0x81060068; M = 0x07ff01ff; N = 256
pat = [((i*0x9e3779b9) ^ 0x2468ace1) & M for i in range(32)]
poll = lambda a, m, v, us: (rf._op(rf.POLL if hasattr(rf, 'POLL') else 5, us, 1), a, m, v)
def many(w, ops):
    o = []
    for k in range(0, len(ops), 120): o += w.run(ops[k:k+120])
    return o
def move(w, dest, size, count, bt=None):
    """count descriptors of size bytes, all to dest. Returns (us, ok)."""
    cfg, ct, dt, irq = w.run([rf.r32(E+0x208), rf.r32(E+0x308), rf.r32(E+0x30c), rf.r32(E+0x110)])
    if cfg & 0xa or ct != dt: raise SystemExit(f'MEM_DMA busy: cfg {cfg:#x} cidx {ct} didx {dt}')
    many(w, [rf.w32(E+0x208, cfg & ~5)] +
         [x for i in range(N) for x in (rf.w32(TXR+16*i, SRC), rf.w32(TXR+16*i+4, 0x40000000 | size << 16 if i < count else 0x80000000),
                                        rf.w32(TXR+16*i+8, 0), rf.w32(TXR+16*i+12, 0), rf.w32(RXR+16*i, dest), rf.w32(RXR+16*i+4, size << 16),
                                        rf.w32(RXR+16*i+8, 0), rf.w32(RXR+16*i+12, 0))])
    save = w.run([rf.r32(E+o) for o in (0x300, 0x304, 0x500, 0x504)])
    go = (cfg & ~0xa) | 5
    if bt is not None: go = (go & ~0x30) | bt << 4
    w.run([rf.w32(E+0x300, TXR), rf.w32(E+0x304, N), rf.w32(E+0x308, 0), rf.w32(E+0x500, RXR), rf.w32(E+0x504, N), rf.w32(E+0x508, 0),
           rf.w32(E+0x20c, 1), rf.w32(E+0x280, 1), rf.w32(E+0x508, N-1), rf.w32(E+0x208, go)])
    r = w.run([rf.r32(CNT), rf.w32(E+0x308, count), poll(E+0x50c, 0xfff, count, 50000), poll(RXR+16*(count-1)+4, 1 << 31, 1 << 31, 1000), rf.r32(CNT),
               rf.r32(E+0x30c), rf.r32(E+0x50c), rf.r32(E+0x110)])
    done = r[2] & 0xfff == count and r[3] >> 31
    if done: w.run([rf.w32(E+0x208, cfg & ~5)] + [rf.w32(E+o, v) for o, v in zip((0x300, 0x304, 0x500, 0x504), save)] + [rf.w32(E+0x20c, 1), rf.w32(E+0x280, 1), rf.w32(E+0x308, 0)])
    print(f'  {count} x {size} B -> {dest:#x} bt {bt}: {(r[4]-r[0]) & 0xffffffff} us, tx/rx didx {r[5]}/{r[6]}, irq {r[7]:#x} (before {irq:#x}), done {bool(done)}', flush=True)
    if not done: raise SystemExit('not finished: STOP, engine left as it is, reload the firmware before anything else')
    return (r[4]-r[0]) & 0xffffffff
def main(w, stage):
    rd = lambda a, n: w.run([rf.r32(a+4*i) for i in range(n)])
    many(w, [rf.w32(SRC+4*i, v) for i, v in enumerate(pat)])
    if stage == 'dtcm':
        t = move(w, TCM, 128, 255); print('  right', rd(TCM, 32) == pat, f'{255*32/max(t,1):.0f} M words/s'); return
    old = rd(LUT, 32)
    try:
        w.run([rf.w32(LUT+4*i, 0) for i in range(32)])
        if stage == 'one':
            move(w, LUT, 64, 1); g = rd(LUT, 32)
            print('  words right', sum(a == b for a, b in zip(g[:16], pat)), '/16, next 16 still zero', not any(g[16:]), [hex(x) for x in g[:8]])
        else:
            for bt in (None, 0, 1, 2, 3):
                w.run([rf.w32(LUT+4*i, 0) for i in range(32)])
                t = move(w, LUT, 128, 255, bt); g = rd(LUT, 32)
                print(f'  {255*32/max(t,1):.1f} M words/s, right {sum(a == b for a, b in zip(g, pat))}/32')
    finally: w.run([rf.w32(LUT+4*i, v) for i, v in enumerate(old)])
class Dry:
    def run(s, ops, **k): print(len(ops), 'ops', [tuple(hex(x) for x in o) for o in ops[:3]]); return [0x80000000 | 0xff if o[0] & 0xff == 5 else 0 for o in ops]
if __name__ == '__main__':
    stage = sys.argv[1]; assert stage in ('dtcm', 'one', 'rate')
    if '--dry' in sys.argv: main(Dry(), stage)
    else:
        with Wm(Unit(c.load().unit)) as w: main(w, stage)
