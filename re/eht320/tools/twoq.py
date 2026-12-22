"""twoq.py: PPDU spacing with one queue against two queues in turn (two ACs, or two stations). TRANSMITS (dummy loads)."""
import sys; _A = sys.argv[1:]; sys.argv = sys.argv[:1]
from timeline import *
PER, FL = 100, 3960
def fill(t, plan, per=PER):
    """plan: list of (queue, wcid, tid) a PPDU"""
    t.off()
    for q in {p[0] for p in plan}:
        for w in {p[1] for p in plan}:
            r = t.w.run([rf.w32(P+0x3e0, 0x80220000 | q << 24 | w), rf.delay(5), rf.r32(P+0x3e8), rf.r32(P+0x3ec)])
            if r[3] & 0x1fff: t.w.run([rf.w32(P+0x334, (r[2] >> 16 & 0x1fff) << 16 | r[2] & 0x1fff), rf.w32(P+0x338, 0x7f00c000), rf.w32(P+0x340, 0x1fff), rf.w32(P+0x330, 0x8093a000 | q << 24 | w), rf.delay(200)])
    t.edca(); t.no_report(); t.no_fill(); t.limits(per); t.rate(0x3cd); jobs = []
    for q, w, tid in plan:
        for k in range(per): jobs.append((q, w, tid, 29+k, k))
    for q, w, tid, sn, k in jobs:
        f = t.w.run([rf.w32(P+0x358, 0x80000000 | FL+4), rf.w32(P+0x350, 0xa0000010), rf.w32(P+0x354, 0x80000000), rf.delay(3), rf.r32(P+0x354)])[4] & 0x1fff
        t.wr([(0xa0000000 | f << 15 | 4*m, x) for m, x in enumerate([q << 25 | FL+32, 0x040da000 | w | tid << 21, 0x28, 0xc0000800 | sn << 16, 1, 0, 0x1c, 0x1fff0000, 0xff01, 0, t.dma[0]+k*PITCH, FL | 0x8000])]+[(P+0x324, f << 16 | f), (P+0x320, 0x8001a000 | q << 24 | w)])
def spacing1(t):
    c0 = t.rd(0x8328c084); ops = [rf.rmw32(ARB, 256, 0), rf.delay(5000)]
    for _ in range(41): ops += [rf.delay(100), rf.r32(0x81060068), rf.r32(0x8328c084)]
    v = t.w.run(ops)[2:]; t.off(); T = np.array(v[1::3], np.int64); c = (np.array(v[2::3])-c0) & 0xffff; e = [(int(T[i]-T[0]), int(c[i])) for i in range(1, 41) if c[i] != c[i-1]]; return e, t.err()[1]
def go():
    with Stream() as t:
        t.put_host([A.X.frame_bytes(n=26, seq=k)+os.urandom(FL-26) for k in range(PER)])
        for nm, plan in (('one queue', [(8, 3, 0)]*6), ('two ACs 8/9', [(8, 3, 0), (9, 3, 0)]*3), ('two ACs 8/11', [(8, 3, 0), (11, 3, 0)]*3), ('four ACs', [(8, 3, 0), (9, 3, 0), (10, 3, 0), (11, 3, 0), (8, 3, 0), (9, 3, 0)]), ('one queue', [(8, 3, 0)]*6)):
            fill(t, plan); e, err = spacing1(t); print(nm, e, hex(err), 'mean', round((e[-1][0]-e[0][0])/max(1, e[-1][1]-e[0][1])) if len(e) > 1 else None, flush=True)
persist(go)
