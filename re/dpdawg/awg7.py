from awg import *
from awg2 import fold
def mapidx(a, idx, r0):
    res=[]
    for i in idx:
        v=[0]*32; v[i]=0x80<<16; a.lut(v); m,_=fold(iq.grab(8)[2], r0); res.append(int(round(float(20*np.log10(np.linalg.norm(m-r0)/np.linalg.norm(r0))))))
    a.lut([0]*32); return res
def show(a, tag, idx=range(0,32)):
    a.lut([0]*32); r0,_=fold(a.cap(16)); F=abs(np.fft.fft(r0))/len(r0)
    print(f'{tag:26s} rms {np.sqrt((abs(r0)**2).mean()):.3f} H1 {20*np.log10(F[1]):.1f} H3 {20*np.log10(F[3]/F[1]):.0f} H5 {20*np.log10(F[5]/F[1]):.0f}', mapidx(a, idx, r0), flush=True)
    return r0
if __name__=='__main__':
  with Awg(0x82200100) as a:
    a.reg(ch(0xaf04), 0xe3000000); a.reg(ch(0xaf08), 0xaa000000); a.reg(bn(0xfd34), 0x80008000)
    show(a,'base')
    s=a.reg(bn(0xff44))
    for v in (1,2,4,7,0x3ff,M): a.reg(bn(0xff44), v); show(a, f'ff44={v:#x}', range(0,32,2))
    a.reg(bn(0xff44), 7); s0=a.reg(bn(0xff00))
    for v in (0x400,0x600,0x401,0x01100400,0x01100600): a.reg(bn(0xff00), v); show(a, f'ff44=7 ff00={v:#x}', range(0,32,2))
    a.reg(bn(0xff00), s0); a.reg(bn(0xff44), s)
    s=a.reg(bn(0xfd38))
    for v in (0x1300,0x1200,0x1380,0x1000,0x1080): a.reg(bn(0xfd38), v); show(a, f'fd38={v:#x}', range(0,10))
    a.reg(bn(0xfd38), s)
    rfa=cw.rfintf(0,1,0x250); s=a.reg(rfa)
    for v in (0x8,0x18,0x28,0x38): a.reg(rfa, (s & ~0x07f00000) | v<<20); show(a, f'rf250 code {v:#x}', range(0,10))
    a.reg(rfa, s)
