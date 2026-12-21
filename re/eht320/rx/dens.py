import numpy as np, sys
sys.path.insert(0, '/work/ehtmodel')
import eht_sel as E
for f in sys.argv[1:]:
    scr = np.load(f)
    ks = E.lfsr(E.state_from_keystream(scr[:11], 'eht11'), 'eht11', len(scr))
    raw = scr ^ ks
    print(f, 'ones density raw %.3f  scr %.3f' % (raw.mean(), scr.mean()), ' per 1000:', [round(raw[i:i+1000].mean(), 3) for i in range(0, len(raw), 1000)])
    # bit position within byte density
    r = raw[16:16 + (len(raw) - 16) // 8 * 8].reshape(-1, 8)
    print('   density by bit index in byte:', np.round(r.mean(0), 3))
