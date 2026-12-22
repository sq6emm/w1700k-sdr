from awg9 import *
rng=np.random.default_rng(3); NB=8; L=256
W=lambda p:((int(p)&0x7ff)<<16)|0x120
save={}
with Awg(0x82230100, extra=[('m',ch(0xa000+(n<<8)+4*i),M,0) for n in range(1,10) for i in range(32)]+[('m',bn(0xff44),M,7),('m',bn(0xff00),0x40f,0x400)]) as a:
    a.reg(ch(0xaf04),0xe3000000); a.reg(ch(0xaf08),0xaa000000); a.reg(bn(0xfd34),0x80008000); base0=a.reg(bn(0xff00))&~0xf
    for n in range(NB):
        ph=rng.integers(0,2048,16); v=[W(p) for p in ph]+[W(ph[-1])]*16; a.w.run([rf.w32(ch(0xa000+(n<<8)+4*i),x) for i,x in enumerate(v)])
    for per in (64,56,48,44,42,40):
        s=rng.integers(0,NB,L); r=seq(a.w,[base0|int(n) for n in s],per,0x8308ff00); x=a.cap(32); late=stop(a.w,r); save[f's{per}']=s; save[f'x{per}']=x
        T=L*per//2                                   # samples of one sequence at 320 MS/s
        k=len(x)//T; y=x[:k*T].reshape(k,T); m=y.mean(0); co=np.linalg.norm(m)**2*k/np.linalg.norm(y)**2
        X=np.fft.fft(x[:65536]*np.hanning(65536)); P_=abs(X)**2; f=abs(np.fft.fftfreq(65536,1/320)); o=np.argsort(f); c_=np.cumsum(P_[o])/P_.sum(); on=(abs(x)>0.1*np.sqrt((abs(x)**2).mean())).mean()
        print(f'PER {per}: {640/per:.2f} M codewords/s late {late} periodic coherence {co:.4f}  99% power in +-{f[o][np.searchsorted(c_,.99)]:.0f} MHz, 90% in +-{f[o][np.searchsorted(c_,.9)]:.0f}; samples above 10% of rms {on:.4f}',flush=True)
np.savez('awg10.npz',**save)
