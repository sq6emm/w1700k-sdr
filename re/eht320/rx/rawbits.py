import numpy as np, sys
sys.path.insert(0, '/work/ehtmodel')
import eht_sel as E
for f in sys.argv[1:]:
    scr = np.load(f)
    ks = E.lfsr(E.state_from_keystream(scr[:11], 'eht11'), 'eht11', len(scr))
    raw = scr ^ ks
    print(f)
    for i in range(16, 16+256, 32):
        print('  %4d' % (i-16), ' '.join(''.join(map(str, raw[j:j+8])) for j in range(i, i+32, 8)), '  ', E.bits_to_bytes(raw[i:i+32]).hex(' '))
