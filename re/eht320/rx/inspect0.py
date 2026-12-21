import numpy as np, glob
for f in sorted(glob.glob("vec/*.npz")):
    d=np.load(f)
    print(f, {k:(d[k].shape,d[k].dtype) for k in d.files})
    print(" fs",d["fs"],"centre",d["centre"],"seed",d["seed"],"len psdu",len(d["psdu_wo_fcs"]))
    print(" txinfo:",str(d["txinfo"])[:600])
    print(" psdu head", bytes(d["psdu_wo_fcs"][:32]).hex())
