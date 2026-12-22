"""ehttx.py: transmit from our firmware on band 2 with the recipe in ../recipe.json.

Run `api load band 2` and `configure` (320 MS/s) first. Uses the TXUN unlock only.

    python3 ehttx.py [--mode eht320|ofdm20] [--seconds S] [--seed N] [--pattern P,P,...] [--dt S]

--mode eht320: an EHT 320 MHz PPDU (MCS0, LDPC, 1024 B).
--mode ofdm20: a 6 Mb/s OFDM frame. It goes out on 20 MHz at the primary subchannel; with
--pattern, the subchannel steps through the list, holding each value for --dt seconds
(-1 is a gap).
The frame repeats until TX is turned off (ARB_SCR bit 8), which is the hardware's behaviour
here.
"""
import argparse, json, os, struct, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', '..', '..', 'host'))
from w1700k import config as c, rf
from w1700k.unit import Unit
from w1700k.wm import Wm

R = json.load(open(os.path.join(HERE, '..', 'recipe.json')))
WDUCR, UWDUCR, ARB, P, W = 0x820d4370, 0x820c4104, 0x830e3000, 0x820c0000, 3
BN_MODE, TFCR0, BWCR, TXFD7 = 0x83281000, 0x830e40e8, 0x830ee008, 0x8328b010


PEER = bytes([0x00, 0x11, 0x22, 0x01, 0x02, 0xf3])   # the address in the stock wcid-3 entry


def frame_bytes(n=int(os.environ.get('FRAMELEN', 996)), unicast=True, seq=0):
    # QoS data header (FC 0x88). Unicast to the wcid-3 peer: never ACKed, so the MAC retries
    # without end (a continuous stream). Broadcast: one PPDU per frame.
    hdr = struct.pack('<HH6s6s6sHH', 0x0088, 0, PEER if unicast else b'\xff' * 6, b'\x02SQ6EM', b'\x02SQ6EM', seq << 4, 0)
    if os.environ.get('BODYFILE'):
        return hdr + open(os.environ['BODYFILE'], 'rb').read()
    return hdr + bytes(i & 0xff for i in range(n - len(hdr)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--mode', default='eht320', choices=('eht320', 'ofdm20'))
    ap.add_argument('--seconds', type=float, default=2.0)
    ap.add_argument('--seed', type=lambda s: int(s, 0), default=0x5d)
    ap.add_argument('--pattern', default='')
    ap.add_argument('--dt', type=float, default=0.5)
    ap.add_argument('--broadcast', type=int, default=0, metavar='N', help='send N broadcast frames (one PPDU each) instead')
    a = ap.parse_args()
    eht = a.mode == 'eht320'
    lw = [int(v, 16) for v in R['lwtbl_wcid3_eht320' if eht else 'lwtbl_wcid3_ofdm6m']]
    uw = [int(v, 16) for v in R['uwtbl_wcid3_eht320' if eht else 'uwtbl_wcid3_ofdm6m']]
    regs = dict(R['regs_common']); regs.update(R['regs_eht320'])
    for kv in filter(None, os.environ.get('LWOVR', '').split(',')):   # LWTBL overrides: DW=hex
        lw[int(kv.split('=')[0])] = int(kv.split('=')[1], 16)
    if os.environ.get('PHYSUB'):
        allp = list(R['regs_eht320'].items())[2:]
        keep = [allp[i] for part in os.environ['PHYSUB'].split(',') if part
                for i in range(int(part.split('-')[0]), int(part.split('-')[1]))]
        regs = dict(R['regs_common']); regs.update({'830ee008': '00000090', '83281000': 'a4000000'}); regs.update(dict(keep))
    if os.environ.get('PHYALL'):
        regs.update(R['regs_phy320_optional'])
    if os.environ.get('PWRTAB'):                     # shift the TMAC per-rate power table (signed bytes, 0x7f = no limit)
        sh = int(os.environ['PWRTAB'])
        for k in list(regs):
            if 0x830e4140 <= int(k, 16) < 0x830e42e4:
                by = [((x + 128) % 256) - 128 for x in int(regs[k], 16).to_bytes(4, 'little')]
                regs[k] = bytes((x if x == 0x7f else max(-128, min(126, x + sh))) & 0xff for x in by)[::-1].hex()
    if os.environ.get('GAINMAN'):                    # RFINTF TX_GAIN_MAN on every chain: enable | code << 20
        for ch in range(4):
            regs[f'{0x83207250 + (ch << 16):08x}'] = f'{1 << 27 | (int(os.environ["GAINMAN"], 0) & 0x7f) << 20:08x}'
    if not eht:
        regs['830ee008'] = '00000080'
    pats = [int(v) for v in a.pattern.split(',')] if a.pattern else []
    with Wm(Unit(c.load().unit)) as w:
        r = lambda x: w.run([rf.r32(x)])[0]
        w.unlock_tx()
        items = [(int(k, 16), int(v, 16)) for k, v in regs.items()]
        for i in range(0, len(items), 32):
            w.run([rf.w32(k, v) for k, v in items[i:i + 32]])
        w.run([rf.w32(TXFD7, a.seed << 12), rf.w32(TXFD7, a.seed << 12 | 1 << 20)])
        w.run([rf.w32(WDUCR, 0)] + [rf.w32(0x820d8000 | W << 8 | d << 2, v) for d, v in enumerate(lw)])
        w.run([rf.w32(UWDUCR, 0)] + [rf.w32(0x820c6000 | W << 6 | d << 2, v) for d, v in enumerate(uw)])
        if os.environ.get('MACTXLIM'):                   # PLE MACTX_LENGTH_LIMIT, 32-bit words a frame, two halves (reset 0x400 = 4096 B)
            v_ = int(os.environ['MACTXLIM'], 0); w.run([rf.w32(P + 0xbc, v_ << 16 | v_)]); print(f'MACTX_LENGTH_LIMIT {r(P + 0xbc):08x}')
        if os.environ.get('PREWR'):                      # extra register writes before the TX: ADDR=VAL,... (hex)
            pw = [tuple(int(x, 16) for x in kv.split('=')) for kv in os.environ['PREWR'].split(',')]
            w.run([rf.w32(x, v) for x, v in pw]); print('PREWR', ' '.join(f'{x:08x}:{v:08x}' for (x, _), v in zip(pw, w.run([rf.r32(x) for x, _ in pw]))))
        arb = r(ARB)
        c070 = r(0x8328c070)
        w.run([rf.w32(0x8328c070, c070 | 2), rf.w32(0x8328c070, 1)])

        NEW = os.environ.get('TXDV', 'new') == 'new'
        unicast_now = [True]
        if NEW:
            # band-2 MIB on (stock WM init): M0SCR0/1, MMCR bit 0 reset
            w.run([rf.w32(0x830ed000, 0x7fffffff), rf.w32(0x830ed004, 0x07feffff), rf.rmw32(0x830ed0f0, 1, 1)])
        if os.environ.get('CABT'):
            # TX abort counters 0..7 on abort sources CABT..CABT+7
            b = int(os.environ['CABT'], 0)
            v = [sum((0x80 | (b + 4 * h + i)) << 8 * i for i in range(4)) for h in range(2)]
            w.run([rf.w32(0x830ed090, v[0]), rf.w32(0x830ed094, v[1]), rf.r32(0x830ed0a0), rf.r32(0x830ed0a4), rf.r32(0x830ed0a8), rf.r32(0x830ed0ac)])

        QAC = os.environ.get('QSEL', 'altx').startswith('ac')     # acN: the station's own queue N (0..15) instead of band 2's ALTX
        QN = int(os.environ['QSEL'][2:]) if QAC else 0

        def load(frame, sn=0):
            """the frame into a PLE buffer with its TXD; returns the fid"""
            txd = [int(v, 16) for v in R['txd']]
            txd[0] = (txd[0] & ~0xffff) | (len(frame) + 32)
            nw = (32 + len(frame) + 3) // 4 + ((int(os.environ.get('FOFF', '64')) - 32) // 4 if os.environ.get('CTTXP') else 0)
            if os.environ.get('FBUF'):
                nw = int(os.environ.get('FBUFNW', '16'))   # stock: TXD + TXP only, one 64-B page; the frame is in CRAM
            if NEW:
                # Q_IDX 0x10 (ALTX0; band from TGID), PKT_FT 1 (SF: no host report), REM_TX_COUNT
                # 1 / TX_COUNT 0 (31 = unlimited), DW7 0; the PLE FID record to match
                FT = int(os.environ.get('PKTFT', '1'))
                txd[0] = 0x20000000 | FT << 23 | (len(frame) + 32)
                txd[3] = int(os.environ.get('DW3', '0xc0000800'), 0) | (0 if unicast_now[0] else 1)
                txd[7] = 0
                if os.environ.get('PWROFS'):
                    txd[2] = (txd[2] & 0x03ffffff) | (int(os.environ['PWROFS'], 0) & 0x3f) << 26   # TXD2 POWER_OFFSET (signed)
                w.run([rf.w32(P + 0x358, FT << 24 | (int(os.environ['ALLOC2']) if os.environ.get('ALLOC2') else len(frame) + 32)), rf.w32(P + 0x350, 0xa0000000 | nw)])
            else:
                w.run([rf.w32(P + 0x358, 3 << 24), rf.w32(P + 0x350, 0x80000000 | nw)])
            w.run([rf.w32(P + 0x354, 0x80000000)])
            for _ in range(100):
                a1 = r(P + 0x354)
                if not a1 >> 31:
                    break
            fid = a1 & 0x1fff
            body = frame + b'\0' * (-len(frame) % 4)
            base = 0xa0000000 | (fid * int(os.environ.get('PAGEMUL', '1'))) << 15
            if os.environ.get('CTTXP'):
                # stock-TM layout: CT TXD + hardware TXP whose buf0 points at the frame bytes
                txd[0] = (QN << 25 if QAC else 0x20000000) | (len(frame) + 32)
                txd[3] = (txd[3] & ~0x0fff0000) | (sn & 0xfff) << 16
                for kv in filter(None, os.environ.get('TXDOVR', '').split(',')):   # TXD word overrides: DW=hex
                    txd[int(kv.split('=')[0])] = int(kv.split('=')[1], 16)
                txd[7] = int(os.environ.get('DW7', '0x1fff0000'), 0)
                off = int(os.environ.get('FOFF', '64'))          # where the frame bytes sit in the buffer
                buf = base + off
                fw = list(struct.unpack(f'<{len(body) // 4}I', body))
                if os.environ.get('FBUF'):
                    # the frame in WM CRAM, as the stock test mode does (buf0 0xe01ba030)
                    buf = int(os.environ['FBUF'], 0) + (fid % 32) * 0x4000
                    for i in range(0, len(fw), 32):
                        w.run([rf.w32(buf + 4 * (i + j), v) for j, v in enumerate(fw[i:i + 32])])
                    fw = []
                    if os.environ.get('EVICT'):
                        # write the dirty D-cache lines back by reading another CRAM area, one word per line
                        ev = int(os.environ.get('EVBASE', '0xe0180000'), 0)
                        for k in range(0, int(os.environ['EVICT'], 0), 64 * 128):
                            w.run([rf.r32(ev + k + 64 * i) for i in range(128)])
                # hardware TXP: msdu_id[4] then {buf0, len0|len1<<16, buf1} pairs; lengths are 12 bits,
                # so a long frame goes in pieces of 4032 B, LAST|MSDU_LAST on the final one
                CH = int(os.environ.get('TXPCH', '4092'))
                segs = [(buf + o, min(CH, len(frame) - o)) for o in range(0, len(frame), CH)]
                assert len(segs) <= 4, 'frame too long for 4 TXP buffers'
                lens = [l | (0xc000 if k == len(segs) - 1 else 0) for k, (_, l) in enumerate(segs)] + [0] * 4
                bufs = [a for a, _ in segs] + [0] * 4
                ml = os.environ.get('TXPML')             # each buffer its own MSDU: 1 = bit 14 on each + bit 15 last, 2 = bit 15 on each
                if ml:
                    lens = [(l | (0x4000 if ml == '1' else 0x8000)) if l else 0 for l in lens]
                ids = [0xff01 + k if k < (len(segs) if ml else 1) else 0 for k in range(4)]
                head = [ids[0] | ids[1] << 16, ids[2] | ids[3] << 16]
                if os.environ.get('TXPFMT', 'words') == 'pairs':
                    assert len(segs) <= 3                # wrong for more than one buffer: hangs MACTX
                    txp = head + sum(([bufs[k], lens[k]] for k in range(3)), [])
                else:                                    # struct mt76_connac_hw_txp: {buf0, len0 | len1 << 16, buf1} x 2
                    txp = head + [bufs[0], lens[0] | lens[1] << 16, bufs[1], bufs[2], lens[2] | lens[3] << 16, bufs[3]]
                words = txd + txp + ([0] * ((off - 64) // 4) + fw if fw else [])
            else:
                words = txd + list(struct.unpack(f'<{len(body) // 4}I', body))
            for i in range(0, len(words), 32):
                w.run([rf.w32(base + 4 * (i + j), v) for j, v in enumerate(words[i:i + 32])])
            return fid

        def flush_ac0():
            """TX must be off: the station's AC0 list goes to the free queue"""
            r_ = w.run([rf.w32(P + 0x3e0, 0x80220000 | QN << 24 | W), rf.delay(5), rf.r32(P + 0x3e8), rf.r32(P + 0x3ec)])
            n_ = r_[3] & 0x1fff
            if n_:
                h_, t_ = r_[2] & 0x1fff, r_[2] >> 16 & 0x1fff
                w.run([rf.w32(P + 0x334, t_ << 16 | h_), rf.w32(P + 0x338, 0x7f00c000), rf.w32(P + 0x340, 0x1fff),
                       rf.w32(P + 0x330, 0x8093a000 | QN << 24 | W), rf.delay(200)])
                print(f'flushed {n_} AC0 frames, empty map now {r(P + 0x600):08x}')

        def enqueue(fid):
            kick = [rf.w32(0x830e3160, 0), rf.w32(0x830e3160, int(os.environ['KICK'], 0))] if os.environ.get('KICK') else []
            end = fid if os.environ.get('ENQ1', 'single') == 'single' else 0x1fff
            return [rf.w32(P + 0x324, end << 16 | fid), rf.w32(P + 0x320, 0x8001a000 | QN << 24 | W if QAC else 0x9c01afff)] + kick

        def place(p):
            return [rf.w32(BN_MODE, 0xa4000000 | p << 20), rf.w32(TFCR0, 0x1280ffe0 | p << 16)]

        if os.environ.get('PHYRST'):
            m_ = int(os.environ['PHYRST'], 0)
            w.run([rf.w32(0x83280014, m_), rf.delay(10), rf.w32(0x83280014, 0), rf.delay(100)])
        PRIM = int(os.environ.get('PRIM', '0'))
        w.run(place(PRIM))
        w.run([rf.r32(0x830eda70)]); time.sleep(0.2)
        print(f'P_CCA busy before TX {w.run([rf.r32(0x830eda70)])[0] / 2000:.0f}% (primary {PRIM})')
        try:
            if a.broadcast:
                unicast_now[0] = False
                fids = [load(frame_bytes(unicast=False, seq=0 if os.environ.get('SAMESEQ') else k)) for k in range(a.broadcast)]
                print('SENDING', flush=True)
                w.run([rf.rmw32(ARB, 1 << 8, 0)])
                if os.environ.get('ONCHIP'):
                    # one WM batch per G frames: place, enqueue, wait DELAY_US on the chip
                    G, us = int(os.environ.get('G', '5')), int(os.environ.get('DELAY_US', '300'))
                    t0 = time.time()
                    for i in range(0, len(fids), G):
                        ops = []
                        for k in range(i, min(i + G, len(fids))):
                            p = pats[k % len(pats)] if pats else 0
                            ops += (place(p) + enqueue(fids[k]) if p >= 0 else []) + [rf.delay(us)]
                        w.run(ops)
                    print(f'on-chip: {len(fids)} frames in {time.time() - t0:.2f}s')
                    fids = []
                for k, fid in enumerate(fids):
                    p = pats[k % len(pats)] if pats else None
                    w.run((place(p) if p is not None and p >= 0 else []) + ([] if p is not None and p < 0 else enqueue(fid)))
                    time.sleep(a.dt if pats else 0)
                time.sleep(0.05)
            elif os.environ.get('AMPDU'):
                w.run([rf.rmw32(ARB, 1 << 8, 1 << 8), rf.delay(300)]); flush_ac0()
                # several MPDUs, consecutive sequence numbers, queued with TX off so the MAC finds them together.
                # AMPDU=N copies of the default frame, or AMPDU=body1,body2,...
                v_ = os.environ['AMPDU']; bl = [None] * int(v_) if v_.isdigit() else v_.split(',')
                fids = []
                for k, bf in enumerate(bl):
                    if bf: os.environ['BODYFILE'] = bf
                    fids.append(load(frame_bytes(seq=k), k))
                for fid in fids:
                    w.run(enqueue(fid) + [rf.delay(20)])
                if os.environ.get('SNAP_US'):            # TXV after each short step of the first transmissions
                    ops = [rf.rmw32(ARB, 1 << 8, 0)]; n_ = int(os.environ.get('SNAPN', '16'))
                    for _ in range(n_):
                        ops += [rf.delay(int(os.environ['SNAP_US'])), rf.r32(0x8328c084), rf.r32(0x8328a858), rf.r32(0x8328a830)]
                    v_ = w.run(ops)[1:]
                    print('SNAP', ' '.join(f'{v_[4*k+1] & 0xffff}:{v_[4*k+2] & 0xfffff}' for k in range(n_)))
                w.run([rf.rmw32(ARB, 1 << 8, 0)])
                print('SENDING', flush=True)
                time.sleep(a.seconds)
                print('AC0 empty', f'{r(P + 0x600):08x}', 'PLE qempty', f'{r(P + 0x360):08x}')
            elif os.environ.get('BODYSEQ'):
                # one continuous unicast stream per body, in order; the parent grabs after each
                # 'SENDING k' and answers with a line on stdin, then the queue is flushed for the next
                for k, bf in enumerate(os.environ['BODYSEQ'].split(',')):
                    os.environ['BODYFILE'] = bf
                    fid = load(frame_bytes())
                    w.run([rf.rmw32(ARB, 1 << 8, 0)] + enqueue(fid))
                    print(f'SENDING {k}', flush=True)
                    sys.stdin.readline()
                    w.run([rf.rmw32(ARB, 1 << 8, 1 << 8), rf.delay(200)])
                    r_ = w.run([rf.w32(P + 0x3e0, 0x9c220fff), rf.delay(5), rf.r32(P + 0x3e8), rf.r32(P + 0x3ec)])
                    if r_[3] & 0x1fff:
                        h_, t_ = r_[2] & 0x1fff, r_[2] >> 16 & 0x1fff
                        w.run([rf.w32(P + 0x334, t_ << 16 | h_), rf.w32(P + 0x338, 0x7f00c000), rf.w32(P + 0x340, 0x1fff),
                               rf.w32(P + 0x330, 0x9c93a000 | 0xfff), rf.delay(200)])
            else:
                fid = load(frame_bytes())
                w.run([rf.rmw32(ARB, 1 << 8, 0)] + enqueue(fid))
                print('SENDING', flush=True)
                for p in pats:
                    w.run([rf.rmw32(ARB, 1 << 8, 1 << 8)] if p < 0 else place(p) + [rf.rmw32(ARB, 1 << 8, 0)])
                    time.sleep(a.dt)
                if not pats:
                    time.sleep(a.seconds)
        finally:
            w.run([rf.rmw32(ARB, 1 << 8, 1 << 8)])
            cnt = w.run([rf.r32(a) for a in (0x8328c084, 0x8328c088)])
            txv = w.run([rf.r32(a) for a in range(0x8328a830, 0x8328a860, 4)])
            # leave nothing behind: TX stays off, the ALTX list goes to the free queue
            w.run(place(PRIM) + [rf.w32(0x8328c070, c070)])
            if QAC:
                w.run([rf.delay(3000)]); flush_ac0()
            r_ = w.run([rf.w32(P + 0x3e0, 0x9c220fff), rf.delay(5), rf.r32(P + 0x3e8), rf.r32(P + 0x3ec)])
            if r_[3] & 0x1fff:
                h_, t_ = r_[2] & 0x1fff, r_[2] >> 16 & 0x1fff
                w.run([rf.w32(P + 0x334, t_ << 16 | h_), rf.w32(P + 0x338, 0x7f00c000), rf.w32(P + 0x340, 0x1fff),
                       rf.w32(P + 0x330, 0x9c93a000 | 0xfff), rf.delay(200)])
                print(f'flushed {r_[3] & 0x1fff} queued frames')
        if os.environ.get('POSTRD'):                     # registers to print afterwards (hex, comma separated)
            pa = [int(x, 16) for x in os.environ['POSTRD'].split(',')]
            print('POST', ' '.join(f'{x & 0xfffff:05x}:{v:08x}' for x, v in zip(pa, w.run([rf.r32(x) for x in pa]))))
        q = w.run([rf.r32(a) for a in (0x820c0360, 0x820c03a0, 0x830ed020, 0x820c0304, 0x820c0308)])
        if os.environ.get('CABT'):
            t = w.run([rf.r32(a) for a in (0x830ed0a0, 0x830ed0a4, 0x830ed0a8, 0x830ed0ac)])
            b = int(os.environ['CABT'], 0)
            print('ABORTSRC', ' '.join(f'{b + k}:{t[k // 2] >> 16 * (k % 2) & 0xffff}' for k in range(8)))
        print(f'PPDUs {cnt[0] & 0xffff} PHY aborts {cnt[1] >> 16} MAC aborts {cnt[1] & 0xffff}')
        print(f'PLE qempty {q[0]:08x} (ALTX2 empty {q[0] >> 12 & 1}) freepg {q[1]:08x} MIB M0SDR6 {q[2]:08x} err {q[3]:08x} {q[4]:08x}')
        print('TXV', ' '.join(f'{v:08x}' for v in txv))


if __name__ == '__main__':
    main()
