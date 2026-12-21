import numpy as np
a = np.load('out/eq_mcs0gi08_996_scr.npy'); b = np.load('out/eq_mcs0_996_scr.npy')
x = a ^ b
w = 128
print(' '.join(str(int(v)) for v in np.add.reduceat(x, np.arange(0, len(x), w))))
