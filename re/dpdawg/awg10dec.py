import numpy as np
z=np.load('awg10.npz')
for per in (64,48):
    s=z[f's{per}']; x=z[f'x{per}'].astype(complex); H=per//2; L=256; tp=64
    # each codeword: H samples; tone phase at its start = (start mod 64)
    best=None
    for sh in range(0,L*H):
        pass_=None
        if sh%4: continue
        y=np.roll(x[:L*H*4],-sh).reshape(4*L,H); cw=np.tile(s,4); ph=(np.arange(4*L)*H%tp)//(np.gcd(H,tp))
        key=cw*64+ph; tot=0
        o=np.argsort(key,kind='stable'); ks=key[o]; b=np.r_[0,np.flatnonzero(np.diff(ks))+1]; cnt=np.diff(np.r_[b,len(ks)])
        sm=np.add.reduceat(y[o],b,axis=0); tot=(abs(sm)**2/cnt[:,None]).sum()/np.linalg.norm(y)**2
        if best is None or tot>best[0]: best=(tot,sh)
    sh=best[1]; y=np.roll(x[:L*H*4],-sh).reshape(4*L,H)[:L]; ph=(np.arange(L)*H%tp)//np.gcd(H,tp); tr=np.arange(L)<L*2//3; te=~tr
    ok=n=0; e=0;p=0
    Tm={(c,q):y[tr&(s==c)&(ph==q)].mean(0) for c in range(8) for q in np.unique(ph) if (tr&(s==c)&(ph==q)).any()}
    for i in np.flatnonzero(te):
        c=[(np.linalg.norm(y[i]-Tm[(k,ph[i])]),k) for k in range(8) if (k,ph[i]) in Tm]; d,g=min(c); n+=1; ok+=g==s[i]
        if (s[i],ph[i]) in Tm: e+=np.linalg.norm(y[i]-Tm[(s[i],ph[i])])**2; p+=np.linalg.norm(y[i])**2
    print(f'PER {per}: align {best[0]:.3f} shift {sh}; codewords not used for templates: {ok}/{n} recognised, waveform vs template {10*np.log10(e/p):.1f} dB')
