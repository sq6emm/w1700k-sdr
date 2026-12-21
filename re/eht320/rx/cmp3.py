import numpy as np
a=np.load('vec/vec_mcs0gi08_996_s5d.npz')['psdu_wo_fcs']; b=np.load('vec/vec_mcs0_996_s5d.npz')['psdu_wo_fcs']
print(np.flatnonzero(a!=b), bytes(a[:40]).hex(), bytes(b[:40]).hex(), bytes(a[-20:]).hex())
for f in ['vec/vec_mcs13_4890_s5d.npz','vec/vec_mcs13_9790_s5d.npz']:
    c=np.load(f)['psdu_wo_fcs']; print(f, bytes(c[:30]).hex(), bytes(c[-12:]).hex())
