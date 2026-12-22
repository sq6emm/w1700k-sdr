"""bigmpdu.py LEN[:LIMIT[:B8]]...: A-MPDUs of frames longer than 4095 B (up to four TXP buffers) with PLE MACTX_LENGTH_LIMIT raised. TRANSMITS (dummy loads)."""
import sys; _A = sys.argv[1:]; sys.argv = sys.argv[:1]
from timeline import *
def txp(at, n, piece=4080):
    b = []
    while n: k = min(piece, n); b.append((at, k)); at += k; n -= k
    assert len(b) <= 4; w = [0]*4; w = [0xff01, 0, b[0][0], 0, 0, 0, 0, 0]
    ln = [k | (0x8000 if i == len(b)-1 else 0) for i, (_, k) in enumerate(b)]+[0]*4
    w[3] = ln[0] | ln[1] << 16; w[4] = b[1][0] if len(b) > 1 else 0; w[5] = b[2][0] if len(b) > 2 else 0; w[6] = ln[2] | ln[3] << 16; w[7] = b[3][0] if len(b) > 3 else 0; return w
def one(t, n, lim, b8, cnt=16, cop=4):
    t.off(); t.flush(); t.edca(); t.no_report(); t.no_fill(); t.limits(cnt); t.rate(0x3cd); fids = []
    if lim: t.wr([(P+0xbc, lim << 16 | lim)])
    if b8: t.wr([(P+0xb8, b8)])
    pitch = (n+4095)//4096*4096
    for q in range(cnt*cop):
        f = t.w.run([rf.w32(P+0x358, 0x80000000 | n+4), rf.w32(P+0x350, 0xa0000010), rf.w32(P+0x354, 0x80000000), rf.delay(3), rf.r32(P+0x354)])[4] & 0x1fff; fids.append(f); at = t.dma[0]+(q % cnt)*pitch
        t.wr([(0xa0000000 | f << 15 | 4*m, x) for m, x in enumerate([QN << 25 | n+32, 0x040da003, 0x28, 0xc0000800 | (q % 512) << 16, 1, 0, 0x1c, 0x1fff0000]+txp(at, n))])
    for f in fids: t.w.run([rf.w32(P+0x324, f << 16 | f), rf.w32(P+0x320, 0x8001a000 | QN << 24 | W), rf.delay(2)])
    c0 = t.rd(0x8328c084) & 0xffff; r = t.go(20, 200); time.sleep(.02); t.off(); e = t.err()
    print(f'{n} B x{cnt} limit {lim:x} b8 {b8:x}: PPDUs', (t.rd(0x8328c084)-c0) & 0xffff, 'lengths', brief(r)[-3:], 'wanted', (n+8+3)//4*4*cnt, 'err', [hex(x) for x in e], 'free', t.rd(P+0x3a0) & 0xfff, flush=True); return e[1]
def go():
    with Stream() as t:
        t.put_host([os.urandom(4095) for _ in range(1024)]); print('0xb8, 0xbc', hex(t.rd(P+0xb8)), hex(t.rd(P+0xbc)))
        for a in _A:
            n, lim, b8 = (a.split(':')+['0', '0'])[:3]
            if one(t, int(n), int(lim, 16), int(b8, 16)): break
persist(go)
