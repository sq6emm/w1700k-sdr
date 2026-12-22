from awg import *
D=0x86200000;
def seq(w, table, period, loc, count=0):
    for i in range(0,len(table),64): w.run([rf.w32(D+0xd000+4*(i+j),v) for j,v in enumerate(table[i:i+64])])
    req=(w.run([rf.r32(D+0x60)])[0]+1)&M
    w.run([rf.w32(D+0xa8,0),rf.w32(D+0x70,loc),rf.w32(D+0x74,loc),rf.w32(D+0x78,count),rf.w32(D+0x7c,6),rf.w32(D+0x80,len(table)),rf.w32(D+0x84,period),rf.w32(D+0x44,2),rf.w32(D+0x40,req)]); return req
def stop(w, req):
    w.run([rf.w32(D+0xa8,1)])
    for _ in range(100):
        if w.run([rf.r32(D+0x60)])[0]==req: break
        time.sleep(0.01)
    late=w.run([rf.r32(D+0x90)])[0]; w.run([rf.w32(D+0x44,0),rf.w32(D+0xa8,0)]); return late
if __name__=='__main__':
  blut=[(n,i) for n in range(10) for i in range(32)]
  with Awg(0x82040100, extra=[('m',ch(0xa000+(n<<8)+4*i),M,0) for n,i in blut if n]+[('m',bn(0xff44),M,7),('m',bn(0xff00),0x40f,0x400)]) as a:
    a.reg(ch(0xaf04),0xe3000000); a.reg(ch(0xaf08),0xaa000000); a.reg(bn(0xfd34),0x80008000)
    base0=a.reg(bn(0xff00))&~0xf; print('ff00',hex(base0))
    for k in range(0,320,64): a.w.run([rf.w32(ch(0xa000+(n<<8)+4*i), 0x120|((n*256)&0x7ff)<<16) for n,i in blut[k:k+64]])   # bank n: n*45 deg
    for n in range(10):
        a.reg(bn(0xff00),base0|n); x=a.cap(8); X=np.fft.fft(x[:32000])/32000; print('bank',n,'tone level',round(20*np.log10(abs(X[1000])),1),flush=True)
    a.reg(bn(0xff00),base0)
    for per in (160,80,64,40,39):
        r=seq(a.w,[base0|0,base0|4]*8,per,0x8308ff00); lines(a.cap(),f'bank 0/4 PER {per} ({320/per:.2f} MHz)',n=9); print('   late',stop(a.w,r),flush=True)
    r=seq(a.w,[base0|n for n in range(8)]*2,40,0x8308ff00); lines(a.cap(),'banks 0..7 staircase PER 40 (+2 MHz shift?)',n=9); print('   late',stop(a.w,r))
    # direct LUT entry writes instead of bank selects, single tone hits entries near one index
