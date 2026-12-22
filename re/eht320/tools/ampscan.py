"""ampscan.py [what...]: TRANSMITS (band 2, dummy loads). Looks for what makes the MAC aggregate: 4 short frames in the station's AC queue,
one bit changed at a time, the longest PSDU (TXV word 10) of the first PPDUs. what: txd lwtbl uwtbl agg arb"""
import sys, os, json, time, struct, subprocess
sys.argv, WHAT = sys.argv[:1], sys.argv[1:] or ['txd', 'lwtbl', 'agg']
import ehttx as X
from ehttx import rf, Wm, Unit, c, R, P, ARB, W
import api
N, FL, QN = 4, 300, 8
def words(b): return list(struct.unpack(f'<{len(b)//4}I', b))
class S:
    a2 = 0
    def __enter__(s): s.w = Wm(Unit(c.load().unit)); s.w.__enter__(); s.setup(); return s
    def __exit__(s, *a): s.w.__exit__(*a)
    def rd(s, a): return s.w.run([rf.r32(a)])[0]
    def wr(s, l):
        for i in range(0, len(l), 32): s.w.run([rf.w32(a, v) for a, v in l[i:i+32]])
    def setup(s):
        s.w.unlock_tx(); regs = dict(R['regs_common']); regs.update({'830ee008': '00000090', '83281000': 'a4000000'}); sh = -22
        for k in list(regs):
            if 0x830e4140 <= int(k, 16) < 0x830e42e4:
                by = [((x+128) % 256)-128 for x in int(regs[k], 16).to_bytes(4, 'little')]; regs[k] = bytes((x if x == 0x7f else max(-128, x+sh)) & 0xff for x in by)[::-1].hex()
        s.wr([(int(k, 16), int(v, 16)) for k, v in regs.items()]); s.wr([(X.TXFD7, 0x5d000), (X.TXFD7, 0x15d000)])
        s.lw = [int(v, 16) for v in R['lwtbl_wcid3_eht320']]; s.uw = [int(v, 16) for v in R['uwtbl_wcid3_eht320']]
        s.lw[4] = 0x78000004; s.lw[5] = 0x0040081f; s.tables(); s.wr([(0x830e3170+4*i, 0xffffffff) for i in range(4)])
        s.wr([(0x8328fd00, s.rd(0x8328fd00) & 0x7fffffff)])          # TSSI_PKT_MODE off: its loop, averaging 8 packets, muted every other 8 PPDUs
        s.wr([(0x8328c070, s.rd(0x8328c070) | 2), (0x8328c070, 1)])
        s.buf = 0xe0100000
        for k in range(N):                               # the frames once, in CRAM
            fw = words(X.frame_bytes(n=FL, unicast=True, seq=k))
            for i in range(0, len(fw), 32): s.wr([(s.buf+k*0x4000+4*(i+j), v) for j, v in enumerate(fw[i:i+32])])
        for k in range(0, 0x40000, 64*128): s.w.run([rf.r32(0xe0180000+k+64*i) for i in range(128)])
    def tables(s, lw=None, uw=None):
        s.wr([(X.WDUCR, 0)]+[(0x820d8000 | W << 8 | d << 2, v) for d, v in enumerate(lw or s.lw)]); s.wr([(X.UWDUCR, 0)]+[(0x820c6000 | W << 6 | d << 2, v) for d, v in enumerate(uw or s.uw)])
    def flush(s):
        r = s.w.run([rf.rmw32(ARB, 256, 256), rf.delay(400), rf.w32(P+0x3e0, 0x80220000 | QN << 24 | W), rf.delay(5), rf.r32(P+0x3e8), rf.r32(P+0x3ec)])
        if r[5] & 0x1fff: s.w.run([rf.w32(P+0x334, (r[4] >> 16 & 0x1fff) << 16 | r[4] & 0x1fff), rf.w32(P+0x338, 0x7f00c000), rf.w32(P+0x340, 0x1fff), rf.w32(P+0x330, 0x8093a000 | QN << 24 | W), rf.delay(200)])
    def shot(s, txd=None, n=N, steps=12, us=120):
        s.flush(); fids = []
        for k in range(n):
            s.w.run([rf.w32(P+0x358, s.a2 | FL+32), rf.w32(P+0x350, 0xa0000010), rf.w32(P+0x354, 0x80000000), rf.delay(3)]); f = s.rd(P+0x354)
            if f >> 31 or f & 0x1fff == 0x1fff: return -1, 0, 0
            t = [QN << 25 | FL+32, 0x040da003, 0x28, 0xc0000800 | k << 16, 1, 0, 0x1c, 0x1fff0000]
            if txd: t[txd[0]] ^= txd[1]
            s.wr([(0xa0000000 | (f & 0x1fff) << 15 | 4*i, v) for i, v in enumerate(t+[0xff01, 0, s.buf+k*0x4000, FL | 0xc000, 0, 0, 0, 0])]); fids.append(f & 0x1fff)
        for f in fids: s.w.run([rf.w32(P+0x324, f << 16 | f), rf.w32(P+0x320, 0x8001a000 | QN << 24 | W), rf.delay(5)])
        c0 = s.rd(0x8328c084) & 0xffff; ops = [rf.rmw32(ARB, 256, 0)]
        for _ in range(steps): ops += [rf.delay(us), rf.r32(0x8328a858), rf.r32(0x8328c084)]
        v = s.w.run(ops)[1:]; e = s.w.run([rf.rmw32(ARB, 256, 256), rf.r32(P+0x308)])[1]
        L = [v[3*i+1] & 0xfffff for i in range(steps)]; cnt = [v[3*i+2] & 0xffff for i in range(steps)]
        return max([l for l, q in zip(L, cnt) if q != c0] or [0]), cnt[-1]-c0, e
def ok_load():
    for _ in range(3):
        if subprocess.run(['sh', 'goodload.sh', '25'], capture_output=True).returncode == 0: return
    sys.exit('no good load')
def scan():
    base = json.load(open('ampdone.json')) if os.path.exists('ampdone.json') else {}
    jobs = []
    if 'txd' in WHAT: jobs += [('txd', d, 1 << b) for d in (0, 1, 2, 3, 5, 6, 7) for b in range(32) if not (d == 0 and (b < 16 or b > 24)) and not (d == 1 and b < 12) and not (d == 7 and 16 <= b < 29)]
    if 'lwtbl' in WHAT: jobs += [('lwtbl', d, 1 << b) for d in (2, 3, 4, 5, 6, 7, 9, 28, 29, 30, 31, 33) for b in range(32)]
    if 'uwtbl' in WHAT: jobs += [('uwtbl', d, 1 << b) for d in (0, 8, 9) for b in range(32)]
    if 'agg' in WHAT: jobs += [('reg', a, 1 << b) for a in (0x830e2000, 0x830e2004, 0x830e200c, 0x830e2010, 0x830e2014, 0x830e2028, 0x830e2038, 0x830e203c, 0x830e2040, 0x830e2044, 0x830e2050, 0x830e2064, 0x830e2100) for b in range(32)]
    jobs = [j for j in jobs if repr(j) not in base]; print(len(jobs), 'jobs', flush=True); bad = 0
    while jobs:
        with S() as s:
            r = s.shot(); r = s.shot(); print('reference', r, flush=True)
            if r[1] < 1: bad += 1
            else:
                while jobs:
                    j = jobs.pop(0)
                    try:
                        if j[0] == 'txd': r = s.shot(txd=j[1:])
                        elif j[0] == 'reg':
                            o = s.rd(j[1]); s.wr([(j[1], o ^ j[2])]); r = s.shot(); s.wr([(j[1], o)])
                        else:
                            t = list(s.lw if j[0] == 'lwtbl' else s.uw); t[j[1]] ^= j[2]; s.tables(**{'lw' if j[0] == 'lwtbl' else 'uw': t}); r = s.shot(); s.tables()
                    except Exception as e: r = (-2, 0, repr(e)[:80])
                    base[repr(j)] = r; json.dump(base, open('ampdone.json', 'w'))
                    if r[0] > 370 or r[0] < 300: print(f'{j[0]} {j[1]:x} bit {j[2].bit_length()-1}: {r}', flush=True)
                    if r[1] < 1:
                        z = s.shot()
                        if z[1] < 1: break
                else: return
        ok_load()
if __name__ == '__main__': scan()
