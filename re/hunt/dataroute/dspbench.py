"""DSP core 0 bus bench (firmware/dsp/occ.c OCC_FLAG_BENCH). Nothing is keyed: the TXLO words are only
read, or written with the value they already hold. Usage: dspbench.py STEP (see main)."""
import os, sys, time, json
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '../../..'))+'/host')
from w1700k import config as config_mod, rf
from w1700k.unit import Unit
from w1700k.wm import Wm

DTCM = 0x86200000                       # core 0, MCU view
REQ, FLAGS, DONE, CYC = 0x40, 0x44, 0x60, 0x64
B_ADDR, B_ADDR2, B_COUNT, B_MODE, B_V, B_V2, B_LAST, B_US, B_BAD = 0x70, 0x74, 0x78, 0x7c, 0x80, 0x84, 0x88, 0x8c, 0x90
OCC_MAGIC = 0x3143434f
READ, WRITE, CHECK = 0, 1, 2


def rfintf(band, chain, off):
    return 0x83000000 + (band << 20) + (chain << 16) + 0x7000 + off


def safe(w):
    v = w.run([rf.r32(a) for a in (0x81020010, 0x81020014, 0x86c00014, DTCM + 0x0, DTCM + 0x4, 0x0090b000)])
    ok = (v[0] & 1) and not (v[1] & 1) and v[2] == OCC_MAGIC and v[3] == OCC_MAGIC and v[4] == 1 and v[5] == 0
    return ok, [hex(x) for x in v]


def bench(w, addr, n, mode, value=0, addr2=0, value2=0, timeout=5.0):
    req = (w.run([rf.r32(DTCM + DONE)])[0] + 1) & 0xFFFFFFFF
    w.run([rf.w32(DTCM + B_ADDR, addr), rf.w32(DTCM + B_ADDR2, addr2), rf.w32(DTCM + B_COUNT, n),
           rf.w32(DTCM + B_MODE, mode), rf.w32(DTCM + B_V, value), rf.w32(DTCM + B_V2, value2),
           rf.w32(DTCM + FLAGS, 2), rf.w32(DTCM + REQ, req)])
    t0 = time.time()
    while True:
        done, state = w.run([rf.r32(DTCM + DONE), rf.r32(DTCM + 0x4)])
        if done == req:
            break
        if state != 1:
            raise RuntimeError(f'DSP core 0 left its loop: state {state}, cause/epc/tval '
                               f'{[hex(x) for x in w.run([rf.r32(DTCM + o) for o in (8, 12, 16)])]}')
        if time.time() - t0 > timeout:
            raise RuntimeError('no answer from DSP core 0')
        time.sleep(0.01)
    cyc, us, last, bad = w.run([rf.r32(DTCM + o) for o in (CYC, B_US, B_LAST, B_BAD)])
    w.run([rf.w32(DTCM + FLAGS, 0)])
    return dict(addr=hex(addr), addr2=hex(addr2), n=n, mode=mode, cycles=cyc, us=us,
                ns_per_access=round(cyc / n / 0.64, 2), maccess_s=round(n / (cyc / 640e6) / 1e6, 2),
                clock_mhz=round(cyc / us, 1) if us else None, last=hex(last), mismatch=bad)


def main():
    step = sys.argv[1]
    unit = Unit(config_mod.load().unit)
    with Wm(unit) as w:
        ok, vals = safe(w)
        print('core0 check', ok, vals, flush=True)
        if not ok:
            raise SystemExit('DSP core 0 is not running the occupancy program idle: nothing touched')
        if step == 'dtcm':          # own memory, the snapshot area (overwritten by every snapshot anyway)
            for mode in (READ, WRITE, CHECK):
                print(json.dumps(bench(w, 0x0020d000, 100000, mode, 0x12345678, 0x0020d004, 0x9abcdef0)), flush=True)
        elif step == 'phyread':     # reads only: the DSP's view of PHY words against the WM's
            for band in (0, 1, 2):
                a = rfintf(band, 1, 0x660)
                wm_v = w.run([rf.r32(a)])[0]
                r1 = bench(w, a, 2, READ, addr2=0x0020d000)
                print(json.dumps({'band': band, 'wm': hex(wm_v), 'dsp_xor_dtcm': r1['last'],
                                  'dtcm': hex(w.run([rf.r32(DTCM + 0xd000)])[0])}), flush=True)
        elif step == 'phyrate':     # read rate, then writes of the values they hold, I and Q in turn
            band = int(sys.argv[2]) if len(sys.argv) > 2 else 0
            a, b = rfintf(band, 1, 0x660), rfintf(band, 1, 0x680)
            va, vb = w.run([rf.r32(a), rf.r32(b)])
            print('TXLO now', hex(va), hex(vb), flush=True)
            print(json.dumps(bench(w, a, 100000, READ, addr2=b)), flush=True)
            print(json.dumps(bench(w, a, 100000, WRITE, va, b, vb)), flush=True)
            print(json.dumps(bench(w, a, 20000, CHECK, va, b, vb)), flush=True)
            print('TXLO after', [hex(x) for x in w.run([rf.r32(a), rf.r32(b)])], flush=True)
        elif step == 'wm':          # the WM's own rate for comparison: programs of 128 writes, its cycle count
            band = int(sys.argv[2]) if len(sys.argv) > 2 else 0
            a, b = rfintf(band, 1, 0x660), rfintf(band, 1, 0x680)
            va, vb = w.run([rf.r32(a), rf.r32(b)])
            ops = [rf.w32(a, va) if i % 2 == 0 else rf.w32(b, vb) for i in range(128)]
            w.run(ops)
            cyc = w.run([rf.r32(0x0090f000 + 0)])  # placeholder read to flush
            print('WM program of 128 writes done; see CTL_CYCLES', flush=True)
        ok, vals = safe(w)
        print('core0 after', ok, vals, flush=True)


if __name__ == '__main__':
    main()
