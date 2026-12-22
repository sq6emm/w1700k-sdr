"""gapscan.py GROUP...: one register bit at a time while the endless stream runs: which one shortens the time between PPDUs? TRANSMITS (dummy loads).
Results in $GAPJSON (default gapscan.json, resumed). Groups: agg arb tmac ple."""
import sys; _A = sys.argv[1:]; sys.argv = sys.argv[:1]
from timeline import *
import subprocess
NS = int(os.environ.get('NS', 100)); OUT = os.environ.get('GAPJSON', 'gapscan.json')
AG, AR, TM, PL = 0x830e2000, 0x830e3000, 0x830e4000, 0x820c0000
GROUPS = {'agg': [AG+o for o in (0x28, 0x2c, 0x30, 0x34, 0x38, 0x3c, 0x40, 0x44, 0x48, 0x4c, 0x50, 0x54, 0x58, 0x5c, 0x60, 0x64, 0x68, 0x6c, 0x70, 0x74, 0x78, 0x7c, 0x80, 0x84, 0x88, 0x8c, 0x10c, 0x110, 0x114, 0x118, 0x11c, 0x120, 0x124, 0x150, 0x154, 0x158)],
 'arb': [AR+o for o in (0x04, 0x08, 0x0c, 0x10, 0x14, 0x18, 0x1c, 0x20, 0x150, 0x154, 0x158, 0x15c, 0x180, 0x184, 0x1e0, 0x1e4, 0x1e8, 0x2a0, 0x2a4, 0x2a8, 0x2ac)],
 'tmac': [TM+o for o in (0x0, 0x4, 0x8, 0xc, 0x10, 0x14, 0x18, 0x1c, 0x20, 0x24, 0x90, 0x94, 0x98, 0x9c, 0xa0, 0xa4, 0xa8, 0xe0, 0xe4, 0xe8, 0xec, 0x100, 0x104, 0x108, 0x10c, 0x110, 0x114, 0x118, 0x11c, 0x120, 0x124, 0x128)],
 'ple': [PL+o for o in (0x60, 0x64, 0x68, 0x90, 0x94, 0x98, 0xb8)]}
def period(t, ms=50):
    v = t.w.run([rf.r32(0x81060068), rf.r32(0x8328c084), rf.delay(ms*500), rf.delay(ms*500), rf.r32(0x81060068), rf.r32(0x8328c084)]); n = (v[5]-v[1]) & 0xffff; return round((v[4]-v[0])/n) if n else 0
def main():
    done = json.load(open(OUT)) if os.path.exists(OUT) else {}; jobs = [(a, b) for g in _A for a in GROUPS[g] for b in range(32) if f'{a:x}.{b}' not in done]; print(len(jobs), 'bits', flush=True); L, F = lens_for(NS)
    while jobs:
        try:
            with Stream() as t:
                setup(t, NS, secs=600); time.sleep(.1); base = period(t); print('base', base, flush=True)
                while base and jobs:
                    a, b = jobs.pop(0); o = t.rd(a); t.wr([(a, o ^ 1 << b)]); r = t.rd(a); p = period(t); t.wr([(a, o)]); stuck = (r ^ o) >> b & 1
                    done[f'{a:x}.{b}'] = (hex(o), stuck, p); json.dump(done, open(OUT, 'w'))
                    if stuck and abs(p-base) > .05*base: q = period(t); print(f'{a:x} bit {b} (was {o:08x}): {p} us, after restoring {q}', flush=True); base = q or 0
                t.stop()
        except Exception as e: print('lost:', repr(e)[:150], flush=True)
        if jobs: print(subprocess.run(['./acload.sh'], capture_output=True, text=True).stdout.strip()[:60], flush=True)
if __name__ == '__main__': main()
