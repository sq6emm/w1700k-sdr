"""lwscan.py GROUP...: pause (median, us) of 80-symbol PPDUs (99 frames) with one LWTBL/UWTBL/register change at a time, ODTR short. 1 us resolution."""
import sys; GRP=sys.argv[1:]; sys.argv=sys.argv[:1]
from gaplab import *
import io, contextlib, subprocess
LW2=[4,5,6,7]
J=[]
def lw(d,m,v,n): J.append((n,case(pokes=TOUT,lw={d:(m,v)})))
def rg(a,m,v,n): J.append((n,case(pokes=TOUT+[(a,m,v)])))
if 'win' in GRP:
    for x in range(16): lw(7,0xffffffff,0x11111111*x,f'DW7 BA_WIN_SIZE={x:x}')
    for x in range(1,8): lw(31,0xffffff,int('0o'+str(x)*8,8),f'DW31 NEG_WIN={x}')
    for x in range(4): lw(31,3<<27,x<<27,f'DW31 MPDU_SIZE={x}')
    for x in range(8): lw(4,7,x,f'DW4 ANT_ID0={x}') if 0 else None
    lw(31,1<<25,1<<25,'DW31 CASCAD'); lw(31,1<<26,1<<26,'DW31 ALL_ACK')
if 'agg' in GRP:                                     # the named ones first
    for a,b in ((0x38,0),(0x38,1),(0x38,13),(0x38,7),(0x44,0),(0x44,6),(0x44,7),(0x44,16),(0x44,26),(0x44,27),(0x30,0),(0x30,1),(0x68,0),(0x68,1),(0x3c,0),(0x3c,1),(0x50,0),(0x50,1),(0x64,15),(0x14,3)): J.append((f'AGG {a:x} bit {b}',('rflip',AGG+a,b)))
    for a,b in ((0x60,2),(0x60,3),(0x60,4),(0x60,6),(0x90,6),(0x90,7),(0xe8,0),(0xb0,20)): J.append((f'PLE {a:x} bit {b}',('rflip',P+a,b)))
if 'bits' in GRP:
    B={2:[0,12,13,15,21,22,23,26,27,28,29],3:[4,5,6,7,24,25,27,28,29,31],4:[26,31],5:[0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,26,27,28,29],6:[0,1,2,3,4,5,6,12,13,14,15],8:[0,5,10,15,20,31],9:list(range(14,32)),28:list(range(0,32,3)),29:list(range(16)),30:list(range(0,32,2)),32:[0,12,13,25,26,30,31],33:[30,31]}
    for d,bs in B.items():
        for b in bs: J.append((f'DW{d} bit {b}',('flip',d,b)))
if 'aggall' in GRP:
    for a in (0x04,0x08,0x14,0x28,0x30,0x38,0x3c,0x44,0x50,0x64,0x68,0x74,0xa4,0xf8,0x140):
        for b in range(32):
            if (a,b) in ((0x28,14),(0x38,5),(0x44,20)): continue
            J.append((f'AGG {a:x} bit {b}',('rflip',AGG+a,b)))
if 'tmac' in GRP:
    for a in (0x00,0x04,0x08,0x30,0x34,0x38,0x8c,0x90,0xd4):
        for b in range(32):
            if (a,b)==(4,16): continue
            J.append((f'TMAC {a:x} bit {b}',('rflip',TMAC+a,b)))
if 'ple' in GRP:
    for a in (0x50,0x60,0x64,0x68,0x90,0xb0,0xe8,0x5c):
        for b in range(32):
            if (a,b) in ((0x60,0),(0x60,1),(0x60,8),(0x60,9)): continue
            J.append((f'PLE {a:x} bit {b}',('rflip',P+a,b)))
RES='lwscan.json'; H=os.path.dirname(os.path.abspath(__file__))+'/'; res=json.load(open(H+RES)) if os.path.exists(H+RES) else {}
def reload_(): subprocess.run([TOOLS+'/acload.sh'],capture_output=True)
class Q(Lab): pass
def one(c):
    if isinstance(c,tuple):
        if c[0]=='rflip':
            with Lab() as t: o=t.rd(c[1])
            c=case(pokes=TOUT+[(c[1],1<<c[2],(o^1<<c[2])&(1<<c[2]))])
        else:
            o=[int(v,16) for v in A.R['lwtbl_wcid3_eht320']][c[1]]; c=case(pokes=TOUT,lw={c[1]:(1<<c[2],(o^1<<c[2])&(1<<c[2]))})
    b=io.StringIO()
    with contextlib.redirect_stdout(b): r=run('x',c)
    return r
t0=time.time(); LIM=float(os.environ.get('LIM',440)); bad=0; J=[('base',case(pokes=TOUT))]+[j for j in J if j[0] not in res]; print(len(J)-1,'to do',flush=True); base=None; since=0
while J and time.time()-t0<LIM:
    n,c=J.pop(0)
    try: r=one(c)
    except Exception as e: r=dict(median=None,ppdus=0,err=repr(e)[:80])
    m,p=r['median'],r['ppdus']; ok=p>=NP
    if n=='base':
        if not ok: print('base dead, reload',flush=True); reload_(); J.insert(0,(n,c)); continue
        base=m; print('base',m,flush=True); since=0; continue
    if not ok:                                       # dead by the change, or before it? base again
        k=f'{n}#'; res[k]=res.get(k,0)+1
        try: rb=one(case(pokes=TOUT)); alive_=rb['ppdus']>=NP
        except Exception: alive_=False
        if not alive_ and res[k]<2: reload_(); J.insert(0,(n,c)); continue
        if not alive_: reload_()
        res[n]=[m,p,'fails' if alive_ else 'kills',r.get('err')]; print(n,res[n],flush=True)
    else:
        res[n]=[m,p]
        if abs(m-base)>=2 or r['lens']!=[r['wanted']]: print(f'{n}: pause {m} (base {base}) lens {r["lens"]}',flush=True)
    json.dump(res,open(H+RES,'w'))
print('left',len(J),'done',len(res))
