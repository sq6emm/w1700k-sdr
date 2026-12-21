"""MAC PSDU length rule check: PSDU = largest L with the same (nsym, a) as the needed length?"""
import eht_tx_fixed as E
def key(L, p):
    pl = E.plan(L, p); return pl['nsym'], pl['a']
def mac_len(need, p):
    k = key(need, p); L = need
    while key(L + 1, p) == k: L += 1
    return L
p0 = E.EHTParams(mcs=0, gi_us=0.8)
for mpdu, txv in [(64, 121), (120, 182), (300, 366), (600, 611), (996, 1039), (1500, 1529)]:
    need = mpdu + 4 + 4
    print('MCS0', mpdu, 'need', need, 'model max same (nsym,a):', mac_len(need, p0), key(need, p0), 'TXV', txv, 'TXV (nsym,a)', key(txv, p0))
p13 = E.EHTParams(mcs=13, gi_us=0.8)
print('MCS13 4890 frame: need', 4898, key(4898, p13), 'max', mac_len(4898, p13), 'psdu_len_for(1)', __import__('eht_paint').psdu_len_for(1, p13))
