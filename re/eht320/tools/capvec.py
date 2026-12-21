"""capvec.py TAG [ehttx args]: capture band-1 IQ of band-2 PPDUs with a known PSDU -> ../dumps/vec_TAG.npz"""
import os, subprocess, sys, time, numpy as np
import iq, ehttx
tag, extra = sys.argv[1], sys.argv[2:]
env = dict(os.environ)
env['SAMESEQ'] = '1'
p = subprocess.Popen([sys.executable, 'ehttx.py'] + extra, env=env, stdout=subprocess.PIPE, text=True)
lines = []
for l in p.stdout:
    lines.append(l)
    if l.startswith('SENDING'):
        break
time.sleep(0.05)
caps = [iq.grab(256) for _ in range(int(os.environ.get("NGRAB", "2")))]
out = ''.join(lines) + p.communicate()[0]
print(out.strip())
n = int(env.get('FRAMELEN', 996))
psdu = ehttx.frame_bytes(n=n, unicast='--broadcast' not in extra, seq=0)
np.savez(f'../dumps/vec_{tag}.npz', iq=np.concatenate([c[2] for c in caps]).astype(np.complex64), fs=caps[0][1],
         centre=caps[0][0], psdu_wo_fcs=np.frombuffer(psdu, np.uint8), seed=int(env.get('SEED', '0x5d'), 0), txinfo=out)
x = caps[0][2] - caps[0][2].mean(); a = np.abs(x); print(tag, 'rms', a.std(), 'max', a.max())
