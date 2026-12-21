"""plescan.py START LEN PATTERNHEX: read LEN bytes of WM-visible memory from START in 512-B programs, report where PATTERN (>=8 B, word aligned or not) occurs."""
import sys, struct, time
sys.path.insert(0, '/home/dawszy/git/my/w1700k-sdr/host')
from w1700k import config as c, rf
from w1700k.unit import Unit
from w1700k.wm import Wm
start, ln, pat = int(sys.argv[1], 0), int(sys.argv[2], 0), bytes.fromhex(sys.argv[3])
buf = bytearray(); t = time.time()
with Wm(Unit(c.load().unit)) as w:
    for a in range(start, start + ln, 512):
        buf += struct.pack('<128I', *w.run([rf.r32(a + 4 * i) for i in range(128)]))
print(f'read {len(buf)} B in {time.time() - t:.1f}s; nonzero words {sum(1 for i in range(0, len(buf), 4) if buf[i:i+4] != bytes(4))}')
i = buf.find(pat); hits = []
while i >= 0 and len(hits) < 20:
    hits.append(i); i = buf.find(pat, i + 1)
print('hits at', [hex(start + h) for h in hits])
open(sys.argv[4] if len(sys.argv) > 4 else '/tmp/claude-1000/s/893765047286/scratchpad/plescan.bin', 'wb').write(buf)
