import numpy as np,sys,glob,os
D=os.path.join(os.path.dirname(os.path.abspath(__file__)),'../../../eht320/dumps/')
for f in sorted(glob.glob(D+'amp_*.npz')):
    try:
        z=np.load(f); iq=z['iq']
        if iq.size==0: print(os.path.basename(f),'empty'); continue
        fs=320e6 if iq.shape[1]>300000 else 0
        out=[]
        for x in iq[:4]:
            x=x-x.mean(); n=320; p=(abs(x[:len(x)//n*n])**2).reshape(-1,n).mean(1); q=10*np.log10(np.convolve(p,np.ones(3)/3,'same')+1e-20)
            hi,lo=np.percentile(q,90),np.percentile(q,1); b=q>(hi+lo)/2; e=np.flatnonzero(np.diff(b.astype(int)))+1; seg=np.diff(np.r_[0,e,len(b)])
            out.append((round(hi-lo),[('+' if b[int(k)] else '-')+str(int(s)) for k,s in zip(np.r_[0,e],seg) if s>4][:14]))
        print(os.path.basename(f),iq.shape,'mcs',z['mcs'],'n',len(z['lens']),'len',z['lens'][:2],out)
    except Exception as ex: print(f,repr(ex)[:100])
