"""play.py DIR SECONDS [--captures FILE.npz N]: TRANSMITS what encode.py wrote to DIR, round and round, on band 2, 5760 MHz, chain 0 (only into a dummy load, or as
your licence allows). The unit's band 1 receiver is set to 320 MS/s on the same channel.

Needs this tree's firmware (the A-MSDU mode of firmware/stream/txa.h) and driver (TX_MEM). What it sets up, in order: the PSE quotas and a few ordinary
A-MPDUs that fill them; two streams with a beamforming profile of ours, which cancels the pilots at chain 0 (chains 1 and 2 in standby); guard interval code 3,
a prefix of 0.4 us; short response timeouts; the WM's feeder. All put back at the end."""
import sys, os, json, argparse
ARGS_ = sys.argv[1:]; sys.argv = sys.argv[:1]
HERE = os.path.dirname(os.path.abspath(__file__)); RE = os.path.dirname(HERE); TOOLS_ = RE+'/eht320/tools'; CWD = os.getcwd(); os.environ['TOOLS'] = TOOLS_; os.chdir(TOOLS_)
sys.path[:0] = [TOOLS_, RE+'/hunt/pilots', RE+'/hunt/amsdu', RE+'/hunt/gap', os.path.dirname(RE)+'/host']
from e11lib import *
from amlib import Am, sane
from ampdu import UNIT
from gaplab import CNT, CLK, TOUT
Q0 = 0x820c8000; QUOTA = [(Q0+a, 0x1fff0090) for a in (0x110, 0x124, 0x134)]; QRSV = [Q0+a for a in (0x150, 0x164, 0x174)]
AMSDU, TABLE, MAGIC, CCA, PHY_RST = 1 << 31, 0x00934000, 0x41505854, 0x830eda70, 0x83280014
class Player(Am, SB):
    gi3 = 0
    def rate(s, r, mmss=0, win=7): SB.rate(s, r, mmss, win); s.lw[5] = s.lw[5] & ~(3 << 24) | s.gi3 << 24; s.tables()
    def warm(s):
        """quotas, then ordinary A-MPDUs until the reservations fill: without them the first big frame hangs the MAC"""
        cls = type(s); cls.nss, cls.mcs, cls.spe, cls.pf, cls.gi3 = 1, 13, 0, None, 0
        s.wr(QUOTA+[(P+0xbc, 0x08000800), (P+0xac, 0xffffffff)]); ok = [sane(s) for _ in range(3)][-1]
        if not ok or min(s.rd(a) for a in QRSV) < 0x90: raise Dead('warm-up failed')
    def two(s, mcs):
        cls = type(s); cls.nss, cls.mcs, cls.spe, cls.pf, cls.gi3 = 2, mcs, 0, 1, 3
        s.off(); s.sv = {c: hold(s, c) for c in (1, 2)}
        if en(s)[1:3] != ['000023c1']*2: raise Dead('chains 1 and 2 are not in standby')
        clk(s, 1); put(s, 1, 1, 0, tag1(1, 3, 2)); put(s, 2, 1, 0, tag2(0)); s.profile(1); s.wr([(B+0x5254, s.rd(B+0x5254) | 1 << 19)]); clk(s, 0); bfon(s)
    def profile(s, p):
        """row 0 = (1, -conj(cyclic shift))/sqrt 2; phi11 takes half of phi22's slope, or the PHY's interpolation makes the streams unequal"""
        ops = [rf.w32(a, 0) for a in WR[:60]]
        for idx in range(1024):
            i = idx if idx < 512 else idx-1024; m = 4*(i//4); w = ang(phi((-.5*11.25*m) % 360), 64, phi22=phi((11.25*m+180) % 360)); o = [rf.w32(WR[14*c+q], w[q]) for c in range(4) for q in (0, 3)]+[rf.w32(CMD, cmd(0, p, idx, 1)), rf.delay(2)]
            if len(ops)+len(o) > 110: s.w.run(ops); ops = []
            ops += o
        s.w.run(ops)
    def upload(s, path):
        with open(path, 'rb') as f: r = subprocess.run(['ssh', '-o', 'BatchMode=yes', UNIT, 'w1700k-txmem /dev/w1700k-sdr - 0'], stdin=f, capture_output=True)
        j = json.loads(r.stdout or b'{}')
        if not j.get('ok'): sys.exit(f'transmit memory: {j} {r.stderr[-300:]}')
        s.dma = [int(a, 16) for a in j['dma']]
    def feed(s, d, secs):
        per, slots = d['per'], 4*d['per']*d['count']; s.own = d['symbols']*13.2; s.period = s.own+60; s.per = per; s.base(per, uw8=0x9ec); s.odtr = s.rd(TOUT[0][0]); s.w.run([rf.rmw32(*TOUT[0])])
        n = slots+1023 >> 10; assert len(s.dma) >= n, 'the unit has no driver with that much transmit memory'
        s.wr([(TABLE+4*k, s.dma[k]) for k in range(n)] if slots > 4096 else [(T0+0x30+4*k, s.dma[k]) for k in range(4)])
        s.wr([(T0+4, 0), (T0+8, min(int(secs*1e6/(s.own+100)+1)*per, 0xffffffff)), (T0+12, slots), (T0+16, per), (T0+20, d['bytes'] | d['bytes_last'] << 16), (T0+24, 0), (T0+28, AMSDU | W | QN << 16 | 3 << 24), (T0+32, 200), (T0+0x2c, 0)])
        s.c0 = s.rd(CNT) & 0xffff; s.wr([(T0, MAGIC)]); time.sleep(.1); st = s.status()
        if st['state'] != 1: sys.exit(f'the feeder refused: {st} (is this tree\'s firmware on the unit?)')
        s.open()
    def open(s):
        """ARB_SCR's transmit-disable bit cleared. Now and then the PHY takes the channel for busy without end and nothing goes out: its receiver's reset, with TX closed, frees it."""
        s.unstuck = 0
        for _ in range(4):
            s.c0 = s.rd(CNT) & 0xffff; s.w.run([rf.rmw32(ARB, 256, 0)]); time.sleep(.05)
            if (s.rd(CNT)-s.c0) & 0xffff: s.hold_power(); return
            s.off(); v = s.rd(PHY_RST); s.w.run([rf.w32(PHY_RST, v | 0x80), rf.delay(20), rf.w32(PHY_RST, v & ~0x80), rf.delay(200)]); s.unstuck += 1
        raise Dead('the channel stays busy')
    def undo(s):
        s.wr([(T0, 0)]); time.sleep(.01); s.off(); s.flush(); s.drain(QN, W); s.wr([(B+0x5254, s.rd(B+0x5254) & ~(1 << 19))]+([(TOUT[0][0], s.odtr)] if hasattr(s, 'odtr') else []))
        for c, o in getattr(s, 'sv', {}).items(): release(s, c, o)
    def tick(s): v = s.w.run([rf.r32(CLK), rf.r32(CNT), rf.r32(T0+4)]); return v[0], v[1] & 0xffff, v[2]
def grab(n):
    K = []; seen = set()
    for _ in range(3*n):
        x = np.asarray(iq.grab(256)[2]); h = hash(x[:4096].tobytes())
        if h in seen: time.sleep(.05); continue
        seen.add(h); K.append(np.stack([x.real, x.imag], 1)*8191)
        if len(K) >= n: break
    return np.round(np.array(K)).astype(np.int16)
def play(path, secs, cap=None, rate=320000000):
    """returns a dict of what went out"""
    with open(path+'/plan.json') as f: d = json.load(f)
    R = {}
    def go():
        A.api.cmd({'op': 'stop'})                       # a receiver at 320 MS/s and the upload would fight for the unit's CPU
        with Player() as t:
            try:
                t.off(); t.warm(); t0 = time.time(); t.upload(path+'/slots.bin'); up = time.time()-t0; gapcap.recv(rate); t.two(d['mcs']); t.feed(d, secs+30)
                print(f'on air: {d["count"]} transmissions of {t.own/1000:.2f} ms, uploaded in {up:.1f} s'+(f', receiver freed {t.unstuck} times' if t.unstuck else ''), flush=True)
                b = t.tick(); n = us = 0; t1 = time.time(); K = None; e = t.err()
                while time.time()-t1 < secs:
                    if cap and K is None: K = grab(cap[1]); np.savez(cap[0], iq=K)
                    time.sleep(min(.5, max(.01, secs-(time.time()-t1)))); c = t.tick(); e = t.err(); dn = (c[1]-b[1]) & 0xffff; n += dn; us += (c[0]-b[0]) & 0xffffffff; b = c
                    if any(e[:2]) or c[2] != 1 or not dn: break
                R.update(seconds=us/1e6, sent=n, own=t.own*n/max(us, 1), errors=[hex(x) for x in e], state=b[2], psdu_ok=t.rd(0x8328a858) & 0x3fffff == d['psdu'], unstuck=t.unstuck)
            finally: t.undo()
    persist(go); return R
if __name__ == '__main__':
    p = argparse.ArgumentParser(); p.add_argument('dir'); p.add_argument('seconds', type=float); p.add_argument('--captures', nargs=2); p.add_argument('--rate', type=int, default=320000000, help='of the receiver: 40000000 sees 13 ms at a time'); a = p.parse_args(ARGS_); ab = lambda f: os.path.join(CWD, f)
    r = play(ab(a.dir), a.seconds, (ab(a.captures[0]), int(a.captures[1])) if a.captures else None, a.rate)
    if not r: sys.exit('no load of the unit transmitted')
    print(f'{r["sent"]} transmissions in {r["seconds"]:.1f} s, own signal {r["own"]:.1%} of the time, errors {r["errors"]}, length {"right" if r["psdu_ok"] else "WRONG"}, feeder state {r["state"]}'); sys.exit(any(x != '0x0' for x in r['errors'][:2]) or r['state'] != 1)
