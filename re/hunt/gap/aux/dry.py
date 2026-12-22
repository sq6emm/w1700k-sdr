"""dry run of gaplab.py against a fake WM: no network, no unit."""
import sys, os, subprocess, json, runpy
A=os.path.dirname(os.path.abspath(__file__)); T=os.path.abspath(A+'/../../../eht320/tools'); sys.path.insert(0,T); sys.dont_write_bytecode=True
import types, socket
def no(*a,**k): raise RuntimeError('network/process blocked in the dry run')
socket.socket.connect=no; socket.create_connection=no; subprocess.Popen=no
argv=sys.argv[1:]; sys.argv=['x']; os.chdir(T)
import ampscan
from ampscan import rf
class Fake:
    def __init__(s,*a): s.m={}; s.t=0; s.cnt=0x00100010; s.log=[]; s.fid=0
    def __enter__(s): return s
    def __exit__(s,*a): FAKES.append(s)
    def unlock_tx(s): pass
    def run(s,ops,timeout=2):
        assert len(ops)>0; r=[]
        for op in ops:
            c=op[0]&0xff; a=op[1]; s.t+=1; v=0
            if c==rf.W32: s.m[a]=op[2]; s.log.append((a,op[2]));
            elif c==rf.RMW32: s.m[a]=s.m.get(a,0)&~op[2]|op[3]; s.log.append((a,s.m[a])); v=s.m[a]
            elif c==rf.DELAY: s.t+=op[0]>>12
            elif c==rf.POLL:
                assert op[0]>>8&1
                if op[2]==0xffff0000: s.t+=250; s.cnt=(op[3]&0xffff0000)|(s.cnt&0xffff)
                else: s.t+=1140; s.cnt=(s.cnt&0xffff0000)|op[3]
                v=s.cnt
            elif c==rf.R32:
                v={0x81060068:s.t,0x8328c084:s.cnt}.get(a,s.m.get(a,0))
                if a==0x820c0354: s.fid=s.fid%1900+1; v=s.fid
                if a==0x820c03ec: v=0
                if a==0x8328c084: s.cnt=(s.cnt&0xffff0000)|((s.cnt+1)&0xffff)if s.live else s.cnt
            r.append(v&0xffffffff)
        return r
    live=False
FAKES=[]
ampscan.Wm=Fake; ampscan.Unit=lambda *a:None
real=subprocess.run
def fr(cmd,**k):
    if cmd[0]=='ssh': return types.SimpleNamespace(stdout=json.dumps({'ok':True,'dma':['0x80000000','0x80400000','0x80800000','0x80c00000']}).encode(),returncode=0)
    raise RuntimeError(cmd)
subprocess.run=fr
if argv[0] in('sm','live'): Fake.live=True
import time; time.sleep=lambda s:None
G=os.path.abspath(A+'/../gaplab.py')
sys.argv=[G]+argv
try: runpy.run_path(G,run_name='__main__')
except SystemExit as e: print('exit',e.code)
if argv[0]=='sta2q2_all':
    f=FAKES[-1]; seen={}
    for a,v in f.log:
        if a in(0x830e3004,0x830e2044,0x830e436c,0x830e40cc,0x830e2028,0x830e2038): print(hex(a),hex(v))
