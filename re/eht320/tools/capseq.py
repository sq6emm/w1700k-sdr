"""capseq.py TAG BODY1,BODY2,... [ehttx args]: one continuous unicast stream per body, NGRAB grabs each
-> ../dumps/vec_TAG_KK.npz"""
import os, subprocess, sys, time, numpy as np
import iq
tag, bodies, extra = sys.argv[1], sys.argv[2], sys.argv[3:]
env = dict(os.environ, SAMESEQ='1', BODYSEQ=bodies)
p = subprocess.Popen([sys.executable, 'ehttx.py'] + extra, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
out = []
for l in p.stdout:
    out.append(l)
    if l.startswith('SENDING'):
        k = int(l.split()[1])
        time.sleep(0.1)
        caps = [iq.grab(256) for _ in range(int(os.environ.get('NGRAB', '2')))]
        np.savez(f'../dumps/vec_{tag}_{k + int(os.environ.get("OFFSET", "0")):02d}.npz', iq=np.concatenate([c[2] for c in caps]).astype(np.complex64),
                 fs=caps[0][1], centre=caps[0][0], body=bodies.split(',')[k])
        print('col', k, 'rms', np.abs(caps[0][2]).std(), flush=True)
        p.stdin.write('\n'); p.stdin.flush()
p.wait()
print(''.join(out[-4:]))
