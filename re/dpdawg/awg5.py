from awg import *
from awg2 import fold
out={}
with Awg(0x82200100) as a:
    a.reg(bn(0xfd34), 0x80d08000); a.reg(ch(0xaf04), 0xe3000000); a.reg(ch(0xaf08), 0xaa000000)
    r0,_=fold(a.cap()); out['flat']=r0; e=abs(r0)/abs(r0).max()
    def t(tag, sv=None):
        m,_=fold(a.cap(16), r0); d=m-r0
        if sv: out[sv]=m
        hot=np.where(abs(d)>0.5*abs(d).max())[0]
        print(f'{tag:22s} {20*np.log10(np.linalg.norm(d)/np.linalg.norm(r0)):.1f} dB hot {len(hot)} env {e[hot].min():.2f}-{e[hot].max():.2f}', flush=True)
    ph=[0 if i%2 else 0x100<<16 for i in range(32)]; a.lut(ph)
    for b in (24,25,30,31): a.reg(ch(0xaf04), 0xe3000000 & ~(1<<b)); t(f'af04 -b{b}')
    a.reg(ch(0xaf04), 0xe3000000)
    for b in (27,29,31): a.reg(ch(0xaf08), 0xaa000000 & ~(1<<b)); t(f'af08 -b{b}')
    a.reg(ch(0xaf08), 0xaa000000)
    for i in range(32):
        v=[0]*32; v[i]=0xc0; a.lut(v); t(f'amp {i}', f'amp{i}')
        v[i]=0x40<<16; a.lut(v); t(f'ph {i}', f'ph{i}')
    for p in (0x20,0x40,0x80,0x100,0x200,0x300,0x3ff,0x400,0x600,0x7c0):
        v=[0]*32; v[16:]=[p<<16]*16; a.lut(v); t(f'ph16+ {p:#x}', f'p{p:x}')
    a.lut([0]*32); t('flat again','flat2')
np.savez('awg5.npz',**out)
