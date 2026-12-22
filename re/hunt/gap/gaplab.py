"""gaplab.py - Pause between EHT-320 A-MPDUs for a list of MAC settings. TRANSMITS on band 2 (dummy loads only).

For the agent that owns the unit. Imports the repo's tools (edits none of them). Uses the TXUN unlock only, restores every register and
table it changes, and ends with TX off. Run ./acload.sh in re/eht320/tools first.
  gaplab.py list                 names of the cases
  gaplab.py CASE...|all          trains queued in full before TX opens; start and end of every PPDU timed by the WM on its 1 MHz clock
  gaplab.py sm                   AGG state machines over all 64 debug selectors while the normal endless stream runs
  gaplab.py live SECONDS [HEX]   endless stream; HEX is OR-ed into the feeder's QUEUE word (needs txa_two_queues.patch in the WM)
Env NS = symbols a PPDU (80), NP = PPDUs a train (10), OUT = results file. "pause" is TXD_END of one PPDU to TXV of the next: the TXV leads the
air by a few us, so compare with the case `base`, and confirm a winner with gapcap.py on the receiver."""
import os, sys, json, time
HERE = os.path.dirname(os.path.abspath(__file__)); TOOLS = os.path.abspath(os.environ.get('TOOLS', os.path.join(HERE, '../../eht320/tools')))
OUT = os.path.abspath(os.environ.get('OUT', os.path.join(HERE, 'gaplab.json'))); ARGV = sys.argv[1:]; sys.argv = sys.argv[:1]; os.chdir(TOOLS); sys.path.insert(0, TOOLS)
from timeline import *                                     # Stream, rf, P, W, ARB, PITCH, lens_for, A, np
NS, NP = int(os.environ.get('NS', 80)), int(os.environ.get('NP', 10))
CNT, CLK = 0x8328c084, 0x81060068                          # TXV count [31:16], TXD_END count [15:0]; 1 MHz clock
AGG, ARBR, TMAC = 0x830e2000, 0x830e3000, 0x830e4000
OPEN1, REM31, NOACK = 0xc0000800, 0xc000f800, 1            # TXD DW3: one attempt / unlimited attempts / NO_ACK
# knobs: (address, mask, value)
TOUT = [(TMAC+0xcc, 0xffffffff, 0x00020004)]               # ODTR: CCA timeout 28 -> 2 us, MDRDY 60 -> 4 us; not in gapscan's list
TXOP = [(TMAC+0x36c, 0xffff, 0xffff), (AGG+0x28, 1 << 14, 1 << 14), (AGG+0x38, 1 << 5, 1 << 5)]   # AC20 TXOP limit (0 now, never scanned), TXOP_MODE0, ALWAYS_TX_RESTART
TXOP21 = [(TMAC+0x36c, 0xffffffff, 0xffffffff)]
R2T = [(AGG+0x50, 3, 1)]                                   # MRCR RTY_MODE0 = 1: after a failure R2T then TX
RIFS = [(TMAC+0x0, 1 << 22, 1 << 22), (AGG+0x38, 1 << 7, 1 << 7)]    # TX_RIFS_EN with RIFS_REQ_EN (gapscan tried each alone)
OVERLAP = [(ARBR+0x4, 1 << 2, 0), (AGG+0x44, 1 << 20, 0)]  # BF_WAIT_AGG_IDLE off, BUSY_START_ABORT_EN off (each alone, one queue, in gapscan)
WB = [(AGG+0x44, 1 << 16, 1 << 16)]                        # SN_WB_MODE
S1, S2 = 3, 4                                              # stations; S2 is a clone of S1 with another peer address
Q1 = [(8, S1, 0), (8, S1, 3)]                             # (queue, station, TID): the TID changes from a queue's PPDU to its next, so none runs into the other
Q2 = [(8, S1, 0), (9, S1, 1), (8, S1, 3), (9, S1, 2)]
S2Q1, S2Q2 = [(8, S1, 0), (8, S2, 0), (8, S1, 3), (8, S2, 3)], [(8, S1, 0), (9, S2, 0), (8, S1, 3), (9, S2, 3)]
def case(plan=Q1, dw3=OPEN1, qos=0, pokes=(), lw=None, sn0=1, np_=None): return dict(plan=plan, dw3=dw3, qos=qos, pokes=list(pokes), lw=lw or {}, sn0=sn0, np_=np_)
CASES = {
 'base':        case(),
 'sn0':         case(sn0=0),                               # control: known to cost ~1.6 us a frame more
 'noack':       case(dw3=OPEN1 | NOACK),                   # TXD NO_ACK with the PLE's AGG_EN forced: ackpol.py changed only the header
 'noack_hdr':   case(dw3=OPEN1 | NOACK, qos=0x20),
 'timeouts':    case(pokes=TOUT),
 'txop':        case(pokes=TXOP),
 'txop_r2t':    case(pokes=TXOP+R2T+TOUT),
 'noack_txop':  case(dw3=OPEN1 | NOACK, qos=0x20, pokes=TXOP+TOUT),
 'noack_rifs':  case(dw3=OPEN1 | NOACK, qos=0x20, pokes=TXOP+TOUT+RIFS),
 'retry':       case(plan=[(8, S1, 0)], dw3=REM31, np_=1), # one PPDU, retried for ever, numbers from 1 (old retry captures began at 0)
 'retry_txop':  case(plan=[(8, S1, 0)], dw3=REM31, np_=1, pokes=TXOP+R2T+TOUT),
 'retry_tout':  case(plan=[(8, S1, 0)], dw3=REM31, np_=1, pokes=TOUT),
 'rty1_tout':   case(pokes=TOUT+R2T),
 'baack_hdr':   case(qos=0x60, pokes=TOUT),
 'noackhdr_only': case(qos=0x20, pokes=TOUT),
 'txopmode':    case(pokes=TXOP[1:2]+TOUT),
 'restart':     case(pokes=TXOP[2:]+TOUT),
 'txoplim':     case(pokes=TXOP[:1]+TOUT),
 'wb':          case(pokes=WB),
 'q2':          case(plan=Q2),
 'q2_overlap':  case(plan=Q2, pokes=OVERLAP),
 'sta2':        case(plan=S2Q1),
 'sta2q2':      case(plan=S2Q2),
 'sta2q2_overlap': case(plan=S2Q2, pokes=OVERLAP),
 'sta2q2_all':  case(plan=S2Q2, pokes=OVERLAP+TOUT+TXOP21, dw3=OPEN1 | NOACK, qos=0x20),
 'allack':      case(lw={31: (1 << 26, 1 << 26)}),         # LWTBL ALL_ACK (name only, meaning not documented)
 **{f'bamode{m}': case(lw={31: (7 << 29, m << 29)}) for m in range(8) if m != 2},
}
LWT, UWT = lambda w, d: 0x820d8000 | w << 8 | d << 2, lambda w, d: 0x820c6000 | w << 6 | d << 2
class Lab(Stream):
    extra = 0
    def wr(s, l): super().wr([(a, v | s.extra if a == T0+28 else v) for a, v in l])
    def window(s): s.wr([(A.X.WDUCR, 0), (A.X.UWDUCR, 0)])
    def save_sta(s, w): s.window(); return s.w.run([rf.r32(LWT(w, d)) for d in range(40)]), s.w.run([rf.r32(UWT(w, d)) for d in range(16)])
    def put_sta(s, w, lw, uw): s.window(); s.wr([(LWT(w, d), v) for d, v in enumerate(lw)]); s.wr([(UWT(w, d), v) for d, v in enumerate(uw)])
    def clone(s, w):
        """S1's entry (rates and all) under another peer address: 00:11:22:(10+w):02:f3"""
        lw, uw = list(s.lw), list(s.uw); lw[1] = uw[1] = 0x00221100 | 0x10+w << 24; s.put_sta(w, lw, uw)
    def drain(s, q, w):
        r = s.w.run([rf.w32(P+0x3e0, 0x80220000 | q << 24 | w), rf.delay(5), rf.r32(P+0x3e8), rf.r32(P+0x3ec)])
        if r[3] & 0x1fff: s.w.run([rf.w32(P+0x334, (r[2] >> 16 & 0x1fff) << 16 | r[2] & 0x1fff), rf.w32(P+0x338, 0x7f00c000), rf.w32(P+0x340, 0x1fff), rf.w32(P+0x330, 0x8093a000 | q << 24 | w), rf.delay(200)])
        return r[3] & 0x1fff
    def load(s, plan, lens, dw3, sn0):
        """plan: a (queue, station, TID) for each PPDU; every PPDU is the same frames, numbers sn0.., two frames (one symbol) fewer in any but the first
        queue and station: the PSDU length then tells whose PPDU went out"""
        J = [(q, w, tid, sn0+k, k, n) for q, w, tid in plan for k, n in enumerate(lens if (q, w) == plan[0][:2] else lens[:-2])]
        for i in range(0, len(J), 8):
            part = J[i:i+8]; ops = []
            for q, w, tid, sn, k, n in part: ops += [rf.w32(P+0x358, 0x80000000 | n+4), rf.w32(P+0x350, 0xa0000010 | tid << 24), rf.w32(P+0x354, 0x80000000), rf.delay(3), rf.r32(P+0x354)]
            f = s.w.run(ops)[4::5]
            if any(x >> 31 or x & 0x1fff == 0x1fff for x in f): raise RuntimeError(f'no PLE page at frame {i}')
            for x, (q, w, tid, sn, k, n) in zip(f, part):
                x &= 0x1fff; t = [q << 25 | n+32, 0x040da000 | w | tid << 21, 0x28, dw3 | sn << 16, 1, 0, 0x1c, 0x1fff0000, 0xff01, 0, s.dma[0]+k*PITCH, n | 0x8000]
                s.wr([(0xa0000000 | x << 15 | 4*m, v) for m, v in enumerate(t)]+[(P+0x324, x << 16 | x), (P+0x320, 0x8001a000 | q << 24 | w)])
    def times(s, n):
        """open TX; (TXV, TXD_END, PSDU length) of the next n PPDUs, us"""
        soft = lambda mask, v: (rf._op(rf.POLL, 12000, rf.SOFT >> 8), CNT, mask, v)
        c = s.rd(CNT); tx, en = c >> 16, c & 0xffff; ops = []
        for k in range(1, n+1): ops += [soft(0xffff0000, (tx+k & 0xffff) << 16), rf.r32(CLK), rf.r32(0x8328a858), soft(0xffff, en+k & 0xffff), rf.r32(CLK)]
        assert len(ops) < 126; v = s.w.run([rf.rmw32(ARB, 256, 0)]+ops+[rf.rmw32(ARB, 256, 256)], timeout=5)[1:-1]; r = []
        for k in range(n):
            a = v[5*k:5*k+5]
            if a[0] >> 16 != (tx+k+1 & 0xffff) or a[3] & 0xffff != (en+k+1 & 0xffff): break     # a poll that ran out: no such PPDU
            r.append((a[1], a[4], a[2] & 0x3fffff))
        return r
def run(name, c):
    L, F = lens_for(NS); per = len(F); np_ = c['np_'] or NP; plan = [c['plan'][i % len(c['plan'])] for i in range(np_)]; qw = sorted({p[:2] for p in plan}); keep2 = None
    if per*np_ > 1800: raise SystemExit('NS*NP: too many frames for the PLE')
    with Lab() as t:
        hdr = lambda k: (lambda h: bytes(h[:24])+bytes([h[24] & ~0x60 | c['qos']])+bytes(h[25:]))(A.X.frame_bytes(n=26, seq=c['sn0']+k))
        regs = [a for a, _, _ in c['pokes']]; old = {}
        try:
            t.off(); t.flush(); t.edca(); t.no_report(); t.no_fill(); t.limits(per)
            for d, (m, v) in c['lw'].items(): t.lw[d] = t.lw[d] & ~m | v
            t.rate(0x3cd); t.wr([(TMAC+4, t.rd(TMAC+4) & ~(1 << 16))])
            if any(p[1] == S2 for p in plan): keep2 = t.save_sta(S2); t.clone(S2)
            old = dict(zip(regs, t.w.run([rf.r32(a) for a in regs]))) if regs else {}
            for a, m, v in c['pokes']: t.w.run([rf.rmw32(a, m, v)])
            t.put_host([hdr(k)+os.urandom(n-26) for k, n in enumerate(F)]); t.load(plan, F, c['dw3'], c['sn0'])
            e = t.times(NP); err = [hex(x) for x in t.err()]
            gaps = [(e[i+1][0]-e[i][1]) & 0xffffffff for i in range(len(e)-1)]; gaps = [g-(1 << 32) if g >> 31 else g for g in gaps]
            r = dict(frames=per, ns=NS, ppdus=len(e), pause=gaps, median=float(np.median(gaps)) if gaps else None, on=[(b-a) & 0xffffffff for a, b, _ in e][:4], lens=sorted({x[2] for x in e}), order=''.join('A' if x[2] == L else 'B' if 0 < x[2] < L else '?' for x in e), wanted=L, err=err, left=[int(t.drain(q, w)) for q, w in qw], free=t.rd(P+0x3a0) & 0xfff)
        finally:
            t.off(); [t.drain(q, w) for q, w in qw]
            for a, v in old.items(): t.wr([(a, v)])
            if keep2: t.put_sta(S2, *keep2)
            t.wr([(P+0x304, 0xffffffff)]) if os.environ.get('CLR') else None
    print(f'{name:15}', 'pause', r['median'], 'us', r['pause'], 'on', r['on'], f'{r["ppdus"]} PPDUs, {per} frames, PSDU', r['lens'], 'wanted', L, 'order', r['order'], 'left', r['left'], 'err', err, flush=True); return r
def sm():
    """which debug selector shows a busy PROSTS/PDUPRE machine: one machine a user, a queue, or only one?"""
    from collections import Counter
    with Lab() as t:
        setup(t, 100, secs=120); alive(t); o = t.rd(AGG+0x2e8)
        try:
            for b in range(0, 64, 4):
                t.wr([(AGG+0x2e8, b | b+1 << 8 | b+2 << 16 | b+3 << 24)]); H = [Counter() for _ in range(4)]
                for _ in range(8):
                    v = t.w.run(([rf.delay(37)]+[rf.r32(AGG+0x2f0+4*i) for i in range(4)])*24)
                    for k in range(24):
                        for i in range(4): H[i][v[5*k+1+i] & 0x337777] += 1
                for i in range(4): print('selector', b+i, [(f'SRCH {s & 15:x} PS {s >> 4 & 7} PP {s >> 8 & 7} AGG {s >> 12 & 7} FT {s >> 16 & 3}/{s >> 20 & 3}', n) for s, n in H[i].most_common(4)], flush=True)
        finally: t.wr([(AGG+0x2e8, o)]); t.stop()
def live(secs, extra=0, ns=380):
    with Lab() as t:
        t.extra = extra; keep2 = t.save_sta(S2)
        try:
            t.rate(0x3cd); t.clone(S2); [t.w.run([rf.rmw32(a, m, v)]) for a, m, v in OVERLAP] if os.environ.get('OVERLAP') else None
            setup(t, ns, secs=secs+2); alive(t); a = t.w.run([rf.r32(CLK), rf.r32(CNT)]); time.sleep(min(secs, 20)); b = t.w.run([rf.r32(CLK), rf.r32(CNT)])
            n = (b[1]-a[1]) & 0xffff; T = ((b[0]-a[0]) & 0xffffffff)/max(1, n); print(f'period {T:.1f} us, pause {T-ns*13.6-51.2:.1f} us, on air {ns*13.6/T:.1%} (own symbols)', t.status(), [hex(x) for x in t.err()])
        finally:
            t.stop(); [t.drain(q, w) for q in (8, 9) for w in (S1, S2)]; t.put_sta(S2, *keep2)
            if os.environ.get('OVERLAP'): t.w.run([rf.rmw32(ARBR+4, 1 << 2, 1 << 2), rf.rmw32(AGG+0x44, 1 << 20, 1 << 20)])
if __name__ == '__main__':
    if not ARGV or ARGV[0] == 'list': print('\n'.join(CASES))
    elif ARGV[0] == 'sm': sm()
    elif ARGV[0] == 'live': live(float(ARGV[1]), int(ARGV[2], 16) if len(ARGV) > 2 else 0)
    else:
        res = json.load(open(OUT)) if os.path.exists(OUT) else {}
        for n in (CASES if ARGV[0] == 'all' else ARGV):
            try: res.setdefault(n, []).append(run(n, CASES[n]))
            except Exception as e:                             # do not go on over a dead load
                print(n, 'FAILED', repr(e)[:300]); res.setdefault(n, []).append({'failed': repr(e)[:300]}); json.dump(res, open(OUT, 'w')); sys.exit(2)
            json.dump(res, open(OUT, 'w'))
            if res[n][-1]['ppdus'] < 2: print('fewer than 2 PPDUs: reload with acload.sh and repeat this case before believing it'); sys.exit(3)
