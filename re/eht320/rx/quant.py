import numpy as np, sys
d = np.load(sys.argv[1]); x = d['iq'][:524288]
re = x.real
u = np.unique(re)
print('unique real values', len(u), 'min step', np.min(np.diff(u)) if len(u) > 1 else None, 'range', u[0], u[-1])
print('first values', u[:10])
print('rms', np.sqrt(np.mean(np.abs(x)**2)), 'peak', np.abs(x).max())
q = np.round(re / np.min(np.diff(u)))
print('levels span', q.min(), q.max())
