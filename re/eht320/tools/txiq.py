"""txiq.py IN.cs16 SECONDS [NSYM]: TRANSMITS a 320 MS/s complex int16 file on band 2, round and round for SECONDS (only into a dummy load, or as your
licence allows).

The file is encoded on the compute host (rx/iqenc.py) into EHT-320 transmissions of NSYM symbols (default 380: 5.17 ms), at most 8 of them (41 ms),
and the unit repeats them out of its own memory. Between two transmissions the MAC pauses (~1 ms). Needs a load that ./acload.sh found good."""
import sys; _A = sys.argv[1:]; sys.argv = sys.argv[:1]
from timeline import *
H, RX, TMP = 'claude@192.168.12.12', '~/work/w1700k-re/ehtrx', '/tmp/claude-1000/s/893765047286/scratchpad/txiq.npz'
def encode(path, ns, out=TMP):
    sh = lambda *a: subprocess.run(a, check=True, stderr=subprocess.DEVNULL)
    sh('scp', '-q', path, f'{H}:{RX}/out/txiq.cs16'); r = subprocess.run([os.path.join(os.path.dirname(os.path.abspath(__file__)), '../rx/remote.sh'), 'iqenc.py', 'out/txiq.cs16', 'out/txiq.npz', str(ns)], capture_output=True, text=True); print(r.stdout.strip())
    if r.returncode: sys.exit(r.stderr[-800:])
    sh('scp', '-q', f'{H}:{RX}/out/txiq.npz', out)
def frames(npz=TMP):
    d = np.load(npz); o = np.concatenate([[0], np.cumsum(d['lens'])]); return [d['bytes'][a:b].tobytes() for a, b in zip(o, o[1:])], int(d['per']), int(d['ns'])
def play(t, fr, per, ns, secs): t.memory(fr); r = t.start(per, len(fr), len(fr[0]), len(fr[per-1]), secs, ns*13.6+60+2.05*per); alive(t); return r
if __name__ == '__main__':
    ns = int(_A[2]) if len(_A) > 2 else 380; secs = float(_A[1]); encode(_A[0], ns); fr, per, ns = frames()
    def go():
        with Stream() as t:
            play(t, fr, per, ns, secs); t0 = time.time()
            while t.status()['state'] == 1 and time.time()-t0 < secs*1.5+2: time.sleep(.2)
            time.sleep(.05); s = t.status(); e = t.err(); t.stop(); print(f'sent {s["ppdus"]} transmissions of {ns*13.6/1000:.2f} ms in {time.time()-t0:.1f} s, errors {e[1]:#x}')
    persist(go)
