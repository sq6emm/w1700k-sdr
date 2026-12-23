"""amlib.py: pages of any TXD/TXP, queued with TX closed, then one shot. TRANSMITS (dummy loads)."""
import sys; ARGS=sys.argv[1:]; sys.argv=sys.argv[:1]
from gaplab import *
ARGS=sys.modules['gaplab'].ARGV if 0 else ARGS
PK=[P+0x10e0+4*i for i in range(8)]
PEER=bytes([0,0x11,0x22,1,2,0xf3]); OWN=b'\x02SQ6EM'
def txp(bufs, last=0x8000, ids=(0xff01,), each=0):
    """bufs: (address, length) up to 4"""
    b=list(bufs); ln=[n | (last if i==len(b)-1 else each) for i,(_,n) in enumerate(b)]+[0]*4; a=[x for x,_ in b]+[0]*4; i=list(ids)+[0]*4
    return [i[0]|i[1]<<16, i[2]|i[3]<<16, a[0], ln[0]|ln[1]<<16, a[1], a[2], ln[2]|ln[3]<<16, a[3]]
def txd(n, sn, tid=0, q=8, dw3=0xc0000800, hf=2, hdr=13, dw6=0x1c, dw2=0x28, dw7=0x1fff0000, dw5=0, w=3):
    return [q<<25|n+32&0xffff, 0x04002000|hf<<14|hdr<<16|w|tid<<21, dw2, dw3|(sn&0xfff)<<16, 1, dw5, dw6, dw7]
class Am(Lab):
    def base(t, per=512, rate=0x3cd, uw8=None, lw={}):
        t.off(); t.flush(); t.drain(8,3); t.edca(); t.no_report(); t.no_fill(); t.limits(per)
        for d,(m,v) in lw.items(): t.lw[d]=t.lw[d]&~m|v
        if uw8 is not None: t.uw[8]=t.uw[8]&~0xfff|uw8
        t.rate(rate); t.wr([(TMAC+4, t.rd(TMAC+4)&~(1<<16)),(P+0x304,0xffffffff),(P+0x308,0xffffffff)])
    def enq(t, J, w=3, words=16, a2=0x80000000, a0=0xa0000000, eq=0x8001a000):
        """J: (page words, bytes to plan with, tid[, queue])"""
        out=[]
        for i in range(0,len(J),4):
            part=[(j+(8,))[:4] for j in J[i:i+4]]; ops=[]
            for pg,nb,tid,q in part: ops+=[rf.w32(P+0x358,a2|nb),rf.w32(P+0x350,a0|words|tid<<24),rf.w32(P+0x354,0x80000000),rf.delay(3),rf.r32(P+0x354)]
            f=t.w.run(ops)[4::5]
            if any(x>>31 or x&0x1fff==0x1fff for x in f): raise RuntimeError(f'no PLE page at {i}')
            for x,(pg,nb,tid,q) in zip(f,part):
                x&=0x1fff; out.append(x); t.wr([(0xa0000000|x<<15|4*m,v) for m,v in enumerate(pg)]+[(P+0x324,x<<16|x),(P+0x320,eq|q<<24|w)]); t.w.run([rf.delay(5)])
        return out
    def page(t, x, n=16): return t.w.run([rf.r32(0xa0000000|x<<15|4*m) for m in range(n)])
    def stat(t): return dict(pack=t.w.run([rf.r32(a) for a in PK]), am_err=hex(t.rd(P+0x1010)), err=[hex(x) for x in t.err()], free=t.rd(P+0x3a0)&0xfff)
    def fire(t, steps=20, us=200):
        c0=t.rd(0x8328c084)&0xffff; r=t.go(steps,us); time.sleep(.01); t.off(); return brief(r), (t.rd(0x8328c084)-c0)&0xffff
def hx(v): return ' '.join(f'{x:08x}' for x in v)
G_UNIT=A.UNIT if hasattr(A,'UNIT') else UNIT
def sane(t):
    fr=[A.X.frame_bytes(n=26,seq=1+k)+os.urandom(3960-26) for k in range(8)]; t.put_host(fr); d=t.dma[0]; t.base(8)
    t.enq([(txd(3960,1+k)+txp([(d+k*PITCH,3960)]),3964,0) for k in range(8)]); r=t.fire(8,200); s=t.stat(); return r[1]==1 and s['err'][1]=='0x0' and s['free']>=2040
RETRY=int(os.environ.get('RETRY',1)); cnt_={}
def good(fn, tries=6):
    """fn(t) on a load that passes a sanity shot; reloads (acload.sh) until one does. fn may be a generator of cases: list of (name, f)"""
    import subprocess
    if callable(fn): fn=[('',fn)]
    todo=list(fn); n=0
    while todo and n<tries:
        try:
            with Am() as t:
                if not sane(t): raise Dead('not sane')
                while todo:
                    name,f=todo.pop(0)
                    try: f(t)
                    except Exception as e: print(name,'EXC',repr(e)[:200],flush=True); cnt_[name]=cnt_.get(name,0)+1; (cnt_[name]<RETRY and todo.insert(0,(name,f))); raise Dead(name)
                    if todo and not sane(t): raise Dead('after '+name)
        except Dead as e: n+=1; print('DEAD',e,'-> reload',flush=True); subprocess.run([TOOLS+'/acload.sh'],capture_output=True)
        except Exception as e: n+=1; print('EXC',repr(e)[:200],flush=True); print(subprocess.run(['ssh','-o','BatchMode=yes',G_UNIT,'dmesg | tail -5'],capture_output=True,text=True).stdout[-700:]); subprocess.run([TOOLS+'/acload.sh'],capture_output=True)
    if todo: print('NOT DONE',[a for a,_ in todo])
