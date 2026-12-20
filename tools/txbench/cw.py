#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Transmitter bench: bring a chain's transmitter up and put a CW carrier on it, by raw programs
through the control mailbox (host/w1700k/rf.py), for working out what the firmware's own
transmit commands will do.

    cw.py dump  [--band B] [--chain C]      read the TX path's registers (nothing written)
    cw.py unlock                            lift the guard's transmit refusals until the next load

Every register here is from include/hw (phy.h, phy_cal.h, rfmodes.h, mt7976.h, mt7977.h); the
roles marked [guess] there are guesses here too.

TRANSMITS (the commands that key the chain): only into a load, by an owner whose licence allows
it. Every keyed run ends with the chain's state restored, also on an error or Ctrl-C.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'host'))

from w1700k import config as config_mod          # noqa: E402
from w1700k import rf, wm                       # noqa: E402
from w1700k.unit import Unit                    # noqa: E402

TOP = rf.TOP


def chain_reg(band, chain, off):
    return 0x83000000 + (band << 20) + (chain << 16) + off


def rfintf(band, chain, off):
    return chain_reg(band, chain, 0x7000 + off)


def bn(band, off):
    return 0x83000000 + (band << 20) + 0x80000 + off


def wfcomm(band, off):
    return 0x83000000 + (band << 20) + 0xa0000 + off


# A-die registers of a chain bank (rfmodes.h, rfchan.h, mt7976.h, mt7977.h)
CHAIN_EN, CHAIN_OVR, CHAIN_MODE, CHAIN_CTL = 0x010, 0x011, 0x000, 0x001
A_TXPA_7976, A_TXMODE_7977, A_TXGAIN_7977, A_4A0 = 0x200, 0x240, 0x241, 0x4a0
TOP_FEM_7976 = 0x744

def regs(band, chain):
    """(name, kind, address) of what the TX path is made of."""
    out = [(f'a.k{chain}.{n}', 'a', rf.reg(band, chain, i)) for n, i in
           (('CHAIN_EN', CHAIN_EN), ('CHAIN_OVR', CHAIN_OVR), ('CHAIN_MODE', CHAIN_MODE), ('CHAIN_CTL', CHAIN_CTL),
            ('0x200', 0x200), ('0x201', 0x201), ('0x202', 0x202), ('0x240', 0x240), ('0x241', 0x241),
            ('0x4a0', 0x4a0), ('0x477', 0x477), ('0x5c4', 0x5c4))]
    out += [(f'a.top.{i:#05x}', 'a', rf.reg(band, TOP, i)) for i in (0x744, 0x490, 0x494, 0x498, 0x49c, 0x4a0, 0x4a4)]
    out += [('TX_GAIN_MAN', 'm', rfintf(band, chain, 0x250))]
    out += [(f'TXLO_I[{n}]', 'm', rfintf(band, chain, 0x660 + 4 * n)) for n in range(4)]
    out += [(f'TXLO_Q[{n}]', 'm', rfintf(band, chain, 0x680 + 4 * n)) for n in range(4)]
    out += [('TONEGEN', 'm', bn(band, 0xfc00)), ('FC04', 'm', bn(band, 0xfc04)), ('FC08', 'm', bn(band, 0xfc08)),
            ('TONEGEN_CTL', 'm', bn(band, 0xfc0c)), ('FD34', 'm', bn(band, 0xfd34)), ('FD38', 'm', bn(band, 0xfd38)),
            ('SIGGEN_START', 'm', bn(band, 0xa004))]
    out += [(f'chain+{o:#06x}', 'm', chain_reg(band, chain, o)) for o in (0xd000, 0xd004, 0xd008, 0xd010, 0xd030)]
    return out


def read_all(session, items):
    ops = [rf.ar(a) if kind == 'a' else rf.r32(a) for _, kind, a in items]
    return session.run(ops)


def session_open(cfg):
    unit = Unit(cfg.unit)
    return unit, rf.CtlSession(unit, own_wm=True)


def cmd_dump(session, args):
    items = regs(args.band, args.chain)
    for (name, kind, addr), value in zip(items, read_all(session, items)):
        print(f'{name:18} {addr:#010x}  {value:#010x}')


def cmd_unlock(session, args):
    session.ctl([(wm.UNLOCK, wm.UNLOCK_TX_MAGIC)])
    values, _ = session.ctl(read=(wm.UNLOCK, 1))
    print('transmit guard lifted' if values[0] == wm.UNLOCK_TX_MAGIC else f'unlock word reads {values[0]:#x}')


# --- keyed runs -------------------------------------------------------------------------------

def recipe_7976_dc(band, chain, pa, fem):
    """MT7976 chain to its transmit state, nothing on the DAC: what comes out is the TX LO leakage
    (a carrier on the LO). Writes as (kind, address, mask, value), in order; restored in reverse.
    pa: A-die PA gain index 0x200 [6:0] and the D-die manual TX gain [26:20]."""
    pins = (0, 2, 7, 9)
    fem_val = 0
    for c, j in enumerate(pins):
        fem_val |= (3 if c == chain else 2) << (2 * j)
    fem_mask = sum(3 << (2 * j) for j in pins)
    w = [('a', rf.reg(band, chain, CHAIN_OVR), 0xFFFFFFFF, 0x80000000),
         ('a', rf.reg(band, chain, CHAIN_EN), 0xFFFFFFFF, 0x01F823C5),
         ('a', rf.reg(band, chain, A_TXPA_7976), 0x7F, pa & 0x7F),
         ('m', rfintf(band, chain, 0x250), 0x0FF00000, 1 << 27 | (pa & 0x7F) << 20)]
    if fem:
        w.append(('a', rf.reg(band, TOP, TOP_FEM_7976), fem_mask, fem_val))
    return w


SIGGEN_CHAIN_WORD = (0, 1, 3, 9)                 # phy_cal.h: word 0xe0069438[chain]


def groups_7976(band, chain, pa, fd38, sgstart=0xc1000000, muted=False):
    """Named groups of writes (kind, address, mask, value) for the MT7976 transmitter, from the DPD
    TX power sweep (phy_cal.h "DPD TX power sweep", "Other words a step writes")."""
    pins = (0, 2, 7, 9)
    fem_val = sum((3 if c == chain else 2) << (2 * j) for c, j in enumerate(pins))
    fem_mask = sum(3 << (2 * j) for j in pins)
    g = {}
    en = rf.reg(band, chain, CHAIN_EN)
    g['chain'] = [('a', rf.reg(band, chain, CHAIN_OVR), 0xFFFFFFFF, 0x80000000),
                  ('a', en, 0xFFFFFFFF, 0x000023C1), ('d', 50, 0, 0),         # standby
                  ('a', en, 0xFFFFFFFF, 0x01FA23C5), ('d', 50, 0, 0),         # TX | bit 17 (T2{6}'s transient)
                  ('a', en, 0xFFFFFFFF, 0x01F823C5), ('d', 50, 0, 0)]         # TX
    g['gain'] = [('a', rf.reg(band, chain, A_TXPA_7976), 1 << 16 | 0x7F, 1 << 16 | (pa & 0x7F)),
                 ('m', rfintf(band, chain, 0x250), 0x0FF00000, 1 << 27 | (pa & 0x7F) << 20),
                 ('m', bn(band, 0xfd38), 0x13FF, 0x1000 | (fd38 & 0x3FF))]
    g['fem'] = [('a', rf.reg(band, TOP, TOP_FEM_7976), fem_mask, fem_val)]
    cfg = {0x00: 0x012c4000 + SIGGEN_CHAIN_WORD[chain], 0x04: 0x7f, 0x08: 0, 0x0c: 0x401, 0x10: 0x0020006c,
           0x14: 0x00020f00, 0x38: 7, 0x40: 0x40d, 0x44: 2}
    if muted:   # +0xa018 [8]: output muted, datapath active (siggen_probe.py), before the start
        cfg[0x10] |= 1 << 8
    g['siggen'] = [('m', bn(band, 0xa008 + o), 0xFFFFFFFF, cfg.get(o, 0)) for o in range(0, 0x50, 4)]
    g['siggen'] += [('m', bn(band, 0xb000), 0xcc000000, 0xcc000000),
                    ('m', bn(band, 0x1000), 0xF0000000, 0x80000000),
                    ('m', bn(band, 0xa004), 0xFFFFFFFF, sgstart)]
    c = lambda off: chain_reg(band, chain, off)
    g['dpdpath'] = [('m', c(0xd000), 1 << 22 | 7 << 8, 1 << 22 | 7 << 8),
                    ('m', c(0xd004), 1 << 25 | 7 << 4, 1 << 25 | 3 << 4),
                    ('m', c(0xd010), 1 << 27 | 1 << 21, 1 << 27),
                    ('m', c(0xd008), 1 << 12, 0),
                    ('m', rfintf(band, chain, 0x290), 3 << 8, 1 << 9),
                    ('m', bn(band, 0xf11c), 7 << 4, 4 << 4),
                    ('m', bn(band, 0xb024), 7 << 4, 1 << 4),
                    ('m', bn(band, 0xb010), 0xF0000000, 0x10000000)]
    g['tonegen'] = [('m', bn(band, 0xfc0c), 0xFFFFFFFF, 0x3420),
                    ('m', bn(band, 0xfc00), 0xFFFFFFFF, 1 << 31 | 1 << 30 | 1 << 25 | 3 << 16 | 1 << 8),
                    ('m', bn(band, 0xfc0c), 1, 1)]
    g['txlo'] = [('m', rfintf(band, chain, 0x660 + 4 * n), 0xFFFFFFFF, 0x7f7f7f7f) for n in range(8)]
    g['txlo'] += [('m', rfintf(band, chain, 0x680 + 4 * n), 0xFFFFFFFF, 0x00000000) for n in range(8)]
    g['meas'] = [('m', wfcomm(band, 0xd9c0), 0xF0000008, (1 << chain) << 28 | 8)]
    return g


def apply(session, writes):
    """Save every word the writes touch, then write them in order. ('d', us, 0, 0) is a delay. The
    saved words, for restore()."""
    words = [w for w in writes if w[0] != 'd']
    saved = session.run([rf.ar(a) if k == 'a' else rf.r32(a) for k, a, _, _ in words])
    old = {}
    for (k, a, _, _), v in zip(words, saved):
        old.setdefault((k, a), v)
    cur = dict(old)
    ops = []
    for k, a, mask, v in writes:
        if k == 'd':
            ops.append(rf.delay(a))
            continue
        new = (cur[(k, a)] & ~mask) | (v & mask)
        cur[(k, a)] = new
        ops.append(rf.aw(a, new) if k == 'a' else rf.w32(a, new))
    session.run(ops)
    return old


def restore(session, writes, saved):
    """Every touched word back to what it was, in the reverse order of first touch."""
    order = []
    for k, a, _, _ in writes:
        if k != 'd' and (k, a) not in order:
            order.append((k, a))
    session.run([rf.aw(a, saved[(k, a)]) if k == 'a' else rf.w32(a, saved[(k, a)]) for k, a in reversed(order)])


def detector(session, band, chain, n=5):
    """The A-die TX power detector (rfmodes.h ADIE_TXDET_PWR): strobe 0x477 [15], read 0x5c4."""
    r477 = rf.reg(band, chain, 0x477)
    out = []
    for _ in range(n):
        res = session.run([rf.armw(r477, 1 << 15, 1 << 15), rf.delay(20), rf.armw(r477, 1 << 15, 0),
                           rf.ar(rf.reg(band, chain, 0x5c4))])
        out.append(res[-1] & 0xFFFF)
    return out


def occupancy_near(centre_hz, span_hz=2.5e6):
    sys.path.insert(0, '/tmp/claude-1000/s/893765047286/scratchpad')
    import api
    r = api.cmd({'op': 'occupancy', 'seconds': 1})['occupancy']
    near = [b for b in r['bins'] if abs(b['hz'] - centre_hz) <= span_hz]
    return r['peak_dbfs'], [(round((b['hz'] - centre_hz) / 1e3), b['mean_dbfs'], b['max_dbfs']) for b in near]


def cmd_key(session, args):
    import time
    if args.groups:
        g = groups_7976(args.band, args.chain, args.pa, args.fd38, args.sgstart)
        writes = [w for name in args.groups.split(',') for w in g[name]]
    else:
        writes = recipe_7976_dc(args.band, args.chain, args.pa, not args.no_fem)
    saved = apply(session, writes)
    t0 = time.monotonic()
    try:
        det = detector(session, args.band, args.chain)
        print('detector', [hex(x) for x in det])
        if args.lo:
            sys.path.insert(0, '/tmp/claude-1000/s/893765047286/scratchpad')
            import obs
            import spec
            c, r, m = spec.grab(frames=args.frames)
            if args.save:
                import json
                json.dump({'centre': c, 'rate': r, 'mean': m}, open(args.save, 'w'))
            floor, pk = spec.peaks(c, r, m)
            print(f'lo {c:.0f} floor {floor:.1f}  peaks: ' + '  '.join(f'{o/1e3:+.1f}k {v:.1f}' for o, v in pk))
            if args.at:
                step = r / len(m)
                for hz in args.at:
                    i = int(round((hz - c) / step + len(m) / 2))
                    print(f'  at {hz/1e6:.4f} MHz: {max(m[max(0, i - 2):i + 3]):.1f} dBFS')
        while time.monotonic() - t0 < args.seconds:
            if args.watch:
                ws = [w for w in writes if w[0] != 'd']
                now = session.run([rf.ar(a) if k == 'a' else rf.r32(a) for k, a, _, _ in ws])
                bad = [(hex(a), hex(v)) for (k, a, m, val), v in zip(ws, now) if (v & m) != (val & m)]
                print(f'{time.monotonic() - t0:5.2f} s  changed: {bad}')
                time.sleep(0.3)
            else:
                time.sleep(0.05)
    finally:
        restore(session, writes, saved)
        print(f'unkeyed after {time.monotonic() - t0:.2f} s')


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest='cmd', required=True)
    d = sub.add_parser('dump')
    d.add_argument('--band', type=int, default=0)
    d.add_argument('--chain', type=int, default=0)
    sub.add_parser('unlock')
    k = sub.add_parser('key', help='TRANSMITS: chain to TX, measure, restore')
    k.add_argument('--band', type=int, default=0)
    k.add_argument('--chain', type=int, default=0)
    k.add_argument('--pa', type=lambda x: int(x, 0), default=0x10)
    k.add_argument('--no-fem', action='store_true')
    k.add_argument('--groups', help='comma list of groups_7976 names (chain,gain,fem,siggen,dpdpath,tonegen,meas)')
    k.add_argument('--frames', type=int, default=10)
    k.add_argument('--at', type=float, action='append', help='print the level at this absolute Hz')
    k.add_argument('--watch', action='store_true', help='read the written words back while keyed')
    k.add_argument('--save', help='write the spectrum as JSON')
    k.add_argument('--sgstart', type=lambda x: int(x, 0), default=0xc1000000)
    k.add_argument('--fd38', type=lambda x: int(x, 0), default=0x3d0)
    k.add_argument('--seconds', type=float, default=0.0)
    k.add_argument('--lo', type=float, default=0.0, help='measure occupancy around this Hz (the web page streams)')
    sub.add_parser('detector')
    args = p.parse_args()
    cfg = config_mod.load()
    unit, session = session_open(cfg)
    try:
        if args.cmd == 'detector':
            print([hex(x) for x in detector(session, 0, 0)])
        else:
            {'dump': cmd_dump, 'unlock': cmd_unlock, 'key': cmd_key}[args.cmd](session, args)
    finally:
        session.close()


if __name__ == '__main__':
    main()
