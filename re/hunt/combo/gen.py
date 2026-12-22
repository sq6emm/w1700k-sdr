"""gen.py NS CASE:WAVE...: frames and expected signal -> w_CASE_WAVE.npz"""
import sys, time, os; from enc2 import *
CASES = {'old': (13, 1, 256, .995, 1), 'one4': (13, 1, 128, .94, 0), 'two7': (7, 2, 128, .97, 0), 'two8': (8, 2, 128, .985, 0), 'two9': (9, 2, 128, .98, 0), 'two13': (13, 2, 128, .985, 0), 'two7g8': (7, 2, 256, .98, 0)}
if __name__ == '__main__':
    h = bytes(np.load('hdr.npy')); ns = int(sys.argv[1]); D = int(os.environ.get('DELAY', 0))
    for a in sys.argv[2:]:
        c, w = a.split(':'); HFREE[0] = 'h' in c; SC[0] = .75 if 's' in c else 1.; mcs, nss, gi, q, old = CASES[c.rstrip('hs')]; t = time.time(); r = make(w, ns, mcs, nss, gi, q, old, h, D if nss == 2 else 0); fr = r['frames']
        np.savez(f'w_{c}_{w}.npz', lens=[len(f) for f in fr], bytes=np.frombuffer(b''.join(fr), np.uint8), x=r['x'].astype(np.complex64), s=r['s'].astype(np.complex64), pts=r['points'].astype(np.complex64), mcs=mcs, nss=nss, gi=gi, ns=ns, L=len(r['psdu']), delay=D if nss == 2 else 0)
        print(f"{c} {w}: {len(fr)} frames, wanted points {r['nmse']:.1f} dB, whole signal {r['total']:.1f} dB (ideal points {r['ideal']:.1f}), level {r['level']:.1f}, {time.time()-t:.0f} s", flush=True)
