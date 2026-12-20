#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""TRANSMITS. Probe the band test-signal generator's configuration words (phy_cal.h "DPD TX power
sweep") one at a time on a keyed chain, and score each spectrum: the in-band level and how far its
strongest line stands above the in-band median (a tone stands far above; the DPD signal is wide).

    siggen_probe.py [--band 0] [--chain 1] [--pa 0x20] [--word OFF ...] [--values V ...]

Needs the unit's web page streaming the same band from chain 0 (tools/txbench/cw.py's measurement).
"""
import argparse
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, '/tmp/claude-1000/s/893765047286/scratchpad')
import cw      # noqa: E402
import spec    # noqa: E402


def score(m, rate, skip_dc=6):
    n = len(m); step = rate / n
    lo, hi = int(n / 2 - 9e6 / step), int(n / 2 + 9e6 / step)
    band = [v for i, v in enumerate(m[lo:hi], lo) if abs(i - n // 2) > skip_dc]
    med = statistics.median(band)
    i = max((i for i in range(lo, hi) if abs(i - n // 2) > skip_dc), key=lambda i: m[i])
    return med, m[i] - med, (i - n / 2) * step


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--band', type=int, default=0)
    p.add_argument('--chain', type=int, default=1)
    p.add_argument('--pa', type=lambda x: int(x, 0), default=0x20)
    p.add_argument('--word', type=lambda x: int(x, 0), action='append')
    p.add_argument('--values', type=lambda x: int(x, 0), nargs='*')
    p.add_argument('--frames', type=int, default=5)
    a = p.parse_args()
    cfg = cw.config_mod.load()
    unit, session = cw.session_open(cfg)
    base = cw.groups_7976(a.band, a.chain, a.pa, 0x3d0)
    words = a.word or list(range(0, 0x50, 4))
    try:
        def run(label, writes):
            saved = cw.apply(session, writes)
            try:
                c, r, m = spec.grab(frames=a.frames)
            finally:
                cw.restore(session, writes, saved)
            med, rise, at = score(m, r)
            print(f'{label:28} median {med:6.1f}  top +{rise:5.1f} dB at {at/1e3:+9.1f} kHz', flush=True)
        run('base', base['chain'] + base['gain'] + base['siggen'])
        for off in words:
            addr = cw.bn(a.band, 0xa008 + off)
            idx = next(i for i, w in enumerate(base['siggen']) if w[1] == addr)
            orig = base['siggen'][idx][3]
            values = a.values if a.values is not None else [0, orig ^ 1, orig ^ 0x10, orig ^ 0x100, orig ^ 0x1000,
                                                             orig ^ 0x10000, orig ^ 0x100000]
            for v in values:
                sg = list(base['siggen'])
                sg[idx] = ('m', addr, 0xFFFFFFFF, v & 0xFFFFFFFF)
                run(f'+{0xa008 + off:#06x} {orig:#010x}->{v & 0xFFFFFFFF:#010x}', base['chain'] + base['gain'] + sg)
    finally:
        session.close()


if __name__ == '__main__':
    main()
