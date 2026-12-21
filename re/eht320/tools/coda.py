import re, sys, glob
D = 'src/air6/package/mtk/mt7990-wifi/src/wifi/mt_wifi/include/chip/mt7990_coda/'
BLK = {0x830e2000: 'bn0_wf_agg_top.h', 0x830e3000: 'bn0_wf_arb_top.h', 0x830e4000: 'bn0_wf_tmac_top.h', 0x830e5000: 'bn0_wf_rmac_top.h', 0x830ed000: 'bn0_wf_mib_top.h', 0x830e1000: 'bn0_wf_dma_top.h', 0x830e0000: 'bn0_wf_lpon_top.h'}
names = {}
for base, f in BLK.items():
    for line in open(D + f):
        m = re.match(r'#define (BN0_WF_\w+?)_ADDR\s+\(BN0_WF_\w+_BASE \+ 0x([0-9A-Fa-f]+)\)', line)
        if m: names[base + int(m.group(2), 16)] = m.group(1)
def name(a): return names.get(a, '?')
if __name__ == '__main__':
    for a in sys.argv[1:]: print(a, name(int(a, 16)))
