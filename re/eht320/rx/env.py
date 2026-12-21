import numpy as np, sys
d=np.load(sys.argv[1]); iq=d["iq"]; N=524288
snaps=[int(s) for s in sys.argv[2].split(",")]
for s in snaps:
    x=iq[s*N:(s+1)*N]
    p=np.abs(x)**2
    w=320  # 1us
    pm=p[:len(p)//w*w].reshape(-1,w).mean(1)
    thr=float(sys.argv[3]) if len(sys.argv)>3 else pm.max()*0.05
    on=pm>thr
    edges=np.flatnonzero(np.diff(on.astype(int)))
    print("snap",s,"max pwr %.3g median %.3g"%(pm.max(),np.median(pm)))
    segs=[]
    st=None
    for i,v in enumerate(on):
        if v and st is None: st=i
        if not v and st is not None:
            segs.append((st,i,pm[st:i].mean())); st=None
    for a,b,m in segs:
        if b-a>3: print("  burst start %6d us len %5d us pwr %.3g"%(a,b-a,m))
