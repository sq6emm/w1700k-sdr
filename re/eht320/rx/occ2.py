import numpy as np, sys
from ppdu import *
fn = sys.argv[1]
r = extract(fn)
P = 10*np.log10(np.mean(np.abs(r['Y_data'])**2, axis=(0,1)))
PL = 10*np.log10(np.mean(np.abs(r['Y_ltf'])**2, axis=0))
H = 10*np.log10(np.abs(r['H_L'][0])**2+1e-9)
def show(a,b):
    print('tone', a, '..', b)
    print(' data', ' '.join('%3.0f'%v for v in P[a+2048:b+2048]))
    print(' ltf ', ' '.join('%3.0f'%v for v in PL[a+2048:b+2048]))
for a,b in [(-2048,-2020),(-1550,-1522),(-1040,-1008),(-525,-500),(-20,20),(30,45),(2010,2048)]:
    show(a,b)
print('H_L dB per 20 MHz subchannel centre:', ' '.join('%.0f'%np.mean(H[512-480+64*i-20+0:512-480+64*i+20]) for i in range(16)))
