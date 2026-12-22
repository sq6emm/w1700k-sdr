"""txiq.py IN.cs16 [NSYM]: TRANSMITS a 320 MS/s complex int16 file on band 2 (only into a dummy load, or as your licence allows).

The file is encoded on the compute host (rx/iqenc.py) into EHT-320 transmissions of NSYM symbols (default 380: 5.17 ms) and sent once, back to
back, ~53 us apart, out of the unit's own memory. Needs a load that ./acload.sh found good. At most ~10.5 ms a run (1024 frames)."""
import sys; ARGS = sys.argv[1:]
from ampdu import *
import numpy as np
H, RX = 'claude@192.168.12.12', '~/work/w1700k-re/ehtrx'; ns = ARGS[1] if len(ARGS) > 1 else '380'
def sh(*a, **k): return subprocess.run(a, check=True, **k)
sh('scp', '-q', ARGS[0], f'{H}:{RX}/out/txiq.cs16', stderr=subprocess.DEVNULL); print(subprocess.run([os.path.join(os.path.dirname(os.path.abspath(__file__)), '../rx/remote.sh'), 'iqenc.py', 'out/txiq.cs16', 'out/txiq.npz', ns], capture_output=True, text=True).stdout.strip())
sh('scp', '-q', f'{H}:{RX}/out/txiq.npz', '/tmp/claude-1000/s/893765047286/scratchpad/txiq.npz', stderr=subprocess.DEVNULL)
d = np.load('/tmp/claude-1000/s/893765047286/scratchpad/txiq.npz'); o = np.concatenate([[0], np.cumsum(d['lens'])]); fr = [d['bytes'][a:b].tobytes() for a, b in zip(o, o[1:])]; c = int(d['count'])
with Tx() as t:
    t.edca(); t.no_report(); t.no_fill(); t.limits(int(d['per'])); t.rate(0x3cd); t.put_host(fr); t.queue(lead=29); c0 = t.rd(0x8328c084) & 0xffff
    t.w.run([rf.rmw32(ARB, 256, 0)]); time.sleep(.02+c*int(d['ns'])*13.6e-6*1.2); t.off(); n = (t.rd(0x8328c084)-c0) & 0xffff; e = t.err()
    print(f'sent {n} transmissions (1 lead-in + {c} wanted), errors {e[1]:#x}: {"ok" if n == c+1 and not e[1] else "NOT as planned"}')
