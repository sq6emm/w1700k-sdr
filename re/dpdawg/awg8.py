from awg import *
P=64; rng=np.random.default_rng(7)
def word_(g):                      # complex gain -> LUT word; amp = 512(|g|-1), phase guess: 2048 = 360 deg
    A=int(np.clip(round(512*(abs(g)-1)),-256,255)); p=int(round(np.angle(g)/(2*np.pi)*2048))
    p=int(np.clip(p,-1024,1023)); return ((p&0x7ff)<<16)|(A&0x1ff)
def fold(x):
    k=len(x)//P; y=x[:k*P].reshape(k,P); m=y.mean(0); return m, np.linalg.norm(m)**2*k/np.linalg.norm(y)**2
data=[]
with Awg(0x82230100) as a:
    a.reg(ch(0xaf04),0xe3000000); a.reg(ch(0xaf08),0xaa000000); a.reg(bn(0xfd34),0x80008000); a.reg(bn(0xff44),7)
    # phase scale: upper entries turned by p, rms change versus p should be 2 sin(phi/2)
    for p in (0,64,128,256,512,768,1023):
        a.lut([0x120]*32 if p==0 else [(p<<16)|0x120]*32); m,co=fold(a.cap(8)); print('global phase word',p,'angle of capture (mod shift)',[round(float(np.degrees(np.angle(np.fft.fft(m)[1]*np.fft.fft(m)[-1])/2)),1)],'coh',round(float(co),4),flush=True)
    a.lut([0x120]*32); data.append((np.full(16,0.5625+0j),fold(a.cap(16))[0]))
    for t in range(110):
        g=0.55*np.exp(2j*np.pi*rng.random(16)) if t%2 else (0.5+0.4*rng.random(16))*np.exp(1j*np.cumsum(rng.normal(0,0.9,16)))
        w=[word_(v) for v in g]; a.lut(w+w[-1:]*16); data.append((g,fold(a.cap(8))[0]))
    a.lut([0x120]*32); data.append((np.full(16,0.5625+0j),fold(a.cap(16))[0]))
np.savez('awg8.npz',G=np.array([d[0] for d in data]),Y=np.array([d[1] for d in data]))
