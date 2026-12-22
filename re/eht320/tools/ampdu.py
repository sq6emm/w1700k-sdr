"""ampdu.py: A-MPDUs of our own bytes from the station's AC queue, band 2 (TRANSMITS; dummy loads). The key is AGG_EN, bit 31 of
the PLE's ALLOCATE_2 word. Library; aggbig() at the end is a size test."""
import sys, time, os, json, subprocess
UNIT = 'root@192.168.12.83'
import ampscan as A
from ampscan import rf, P, W, ARB, words
QN = 8; PITCH = 0x1000; CRAM = 0xe0100000; NMAX = 128
class Tx(A.S):
    def rate(s, r, mmss=0, win=7):
        for i in (10, 11, 12, 13): s.lw[i] = r << 16 | r
        s.lw[4] = 0x78000000 | win; s.lw[5] = 0x0040081f & ~0x700 | mmss << 8; s.tables()
    def edca(s, v=0x00000001):
        """contention of every AC of every WMM set: [7:0] AIFSN, [15:8] CWmin, [23:16] CWmax (exponents)"""
        s.wr([(0x830e30b0+4*i, v) for i in range(36)])
    def no_fill(s):
        """TMAC CTCR0: no null delimiters put between MPDUs once the PPDU is older than INS_DDLMT_REFTIME (0x3f: ~126 us)"""
        v = s.rd(0x830e4114); s.wr([(0x830e4114, 0x60000 | int(os.environ.get('REFT', '0'), 0))]); return v, s.rd(0x830e4114)
    STOCK = {'agg': {0x830e2004: 0x360, 0x830e2014: 0x02701f03, 0x830e2028: 0x4008, 0x830e2038: 0x204e, 0x830e2044: 0x0410a409, 0x830e2050: 0x04000f40, 0x830e205c: 0x1558},
             'arb': {0x830e3010: 0x40000030, 0x830e3014: 0x91, 0x830e3150: 0x0111fc18, 0x830e315c: 0xffff, 0x830e31e0: 0x1ffff, 0x830e31e4: 0x3159, 0x830e32a0: 0xba81ffff, 0x830e32a4: 0x04000000, 0x830e32a8: 0x01000000, 0x830e32ac: 0xf5080048},
             'ple': {0x820c0060: 0xffe20010, 0x820c0094: 0x04000705, 0x820c0098: 0x00050b01, 0x820c00b8: 0x42}}
    def stock(s):
        for g in filter(None, os.environ.get('STOCK', '').split(',')): s.wr(list(s.STOCK[g].items()))
    def no_report(s):
        """frames with host payload: no tx-done report (nobody drains it, and the PLE pages would stay with it)"""
        s.w.run([rf.rmw32(P+0x90, 2, 2)]); s.wr([(P+0x60, 0xffe20010)])      # stock PLE_FUNC_CTRL_0 (ours 0xffa20050): else the MAC gets each next frame's pointers only after the last one ended
    def limits(s, n=0x3ff):
        s.wr([(a, n << 16 | n) for a in (0x830e2020, 0x830e2024, 0x830e2128, 0x830e212c, 0x830e2130, 0x830e2134, 0x830e2138, 0x830e213c, 0x830e2140)])
    def put(s, frames):
        """frame bytes into CRAM (one 4 KiB page each), then out of the WM's write-back D-cache"""
        assert len(frames) <= NMAX and max(map(len, frames)) <= 4095
        for k, f in enumerate(frames):
            fw = words(f+b'\0'*(-len(f) % 4)); s.wr([(CRAM+k*PITCH+4*i, v) for i, v in enumerate(fw)])
        s.lens = [len(f) for f in frames]; s.at = [CRAM+k*PITCH for k in range(len(frames))]; s.host = False
        for k in range(0, 0x40000, 64*128): s.w.run([rf.r32(0xe0180000+k+64*i) for i in range(128)])
    def put_host(s, frames, chunk=0):
        """frame bytes into the host's transmit memory (driver TX_MEM), one 4 KiB page each: the MAC fetches them over PCIe"""
        assert max(map(len, frames)) <= 4095; blob = b''.join(f+b'\0'*(PITCH-len(f)) for f in frames); assert len(blob) <= 4 << 20
        r = subprocess.run(['ssh', '-o', 'BatchMode=yes', UNIT, f'w1700k-txmem /dev/w1700k-sdr - {chunk << 22}'], input=blob, capture_output=True); j = json.loads(r.stdout)
        assert j['ok'], j
        s.dma = [int(a, 16) for a in j['dma']]; s.lens = [len(f) for f in frames]; s.at = [s.dma[chunk]+k*PITCH for k in range(len(frames))]; s.host = True
    def queue(s, dw3=0xc0000800, agg=True, sn0=0, copies=1, lead=0, wrap=4096):
        """one PLE page (TXD + TXP) per frame, all enqueued while TX is off; copies: the whole set again and again, sequence numbers running on"""
        s.flush(); s.fids = []; jobs = []
        # lead: the first PPDU after TX is opened takes 115 KB of the queue whatever the limit (29 frames of 3960 B);
        # spend it on throwaway frames, and every later PPDU is one whole copy
        jobs += [(q, 0, 3960, agg) for q in range(lead)]
        for c in range(copies): jobs += [(len(jobs)+q, k, n, agg) for q, (k, n) in enumerate(enumerate(s.lens))]
        for i in range(0, len(jobs), 8):
            part = jobs[i:i+8]; ops = []
            for q, k, n, ag in part: ops += [rf.w32(P+0x358, (0x80000000 if ag else 0) | (n+4 if ag else n+32)), rf.w32(P+0x350, 0xa0000010), rf.w32(P+0x354, 0x80000000), rf.delay(3), rf.r32(P+0x354)]
            v = s.w.run(ops); fs = [v[5*m+4] for m in range(len(part))]
            if any(f >> 31 or f & 0x1fff == 0x1fff for f in fs): raise RuntimeError(f'no PLE page at frame {i}')
            wr = []
            for f, (q, k, n, ag) in zip(fs, part):
                f &= 0x1fff; s.fids.append(f)
                t = [QN << 25 | n+32, 0x040da003, 0x28, dw3 | ((sn0+q) % wrap & 0xfff) << 16, 1, 0, 0x1c, 0x1fff0000, 0xff01, 0, s.at[k], n | (0x8000 if s.host else 0xc000)]
                wr += [(0xa0000000 | f << 15 | 4*m, x) for m, x in enumerate(t)]
            s.wr(wr)
        for i in range(0, len(s.fids), 20):
            ops = []
            for f in s.fids[i:i+20]: ops += [rf.w32(P+0x324, f << 16 | f), rf.w32(P+0x320, 0x8001a000 | QN << 24 | W), rf.delay(2)]
            s.w.run(ops)
    def go(s, steps=20, us=150):
        c0 = s.rd(0x8328c084) & 0xffff; ops = [rf.rmw32(ARB, 256, 0)]
        for _ in range(steps): ops += [rf.delay(us), rf.r32(0x8328a858), rf.r32(0x8328c084)]
        v = s.w.run(ops)[1:]; return [(v[3*i+2]-c0 & 0xffff, v[3*i+1] & 0x3fffff) for i in range(steps)]
    def off(s): s.w.run([rf.rmw32(ARB, 256, 256)])
    def err(s): return tuple(s.w.run([rf.r32(P+0x304), rf.r32(P+0x308), rf.r32(0x8328c088)]))
def brief(r):
    o = []
    for x in r:
        if not o or o[-1] != x: o.append(x)
    return o
if __name__ == '__main__':
    with Tx() as t:
        for mcs, n, fl in ((13, 4, 4063), (13, 8, 4063), (13, 32, 4063), (13, 64, 4063), (13, 128, 4063)):
            t.rate(0x3c0 | mcs); t.put([A.X.frame_bytes(n=fl, seq=k) for k in range(n)]); t.queue(); r = t.go(); t.off()
            print(f'MCS{mcs} {n} x {fl} B = {n*(fl+9)//4*4} B: (PPDUs, PSDU length) {brief(r)} err {[hex(x) for x in t.err()]}', flush=True)
            if t.err()[1]: break
