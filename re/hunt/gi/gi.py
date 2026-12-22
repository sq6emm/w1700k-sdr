import sys,os
T=os.path.join(os.path.dirname(os.path.abspath(__file__)),'../../eht320/tools'); os.chdir(T); sys.path.insert(0,T); sys.argv=sys.argv[:1]
from ofdmscan import *
gapcap.recv(320000000)
for gi,ltf in [(0,1),(2,1),(3,1),(3,1),(3,0),(3,2),(3,3),(0,1)]:
    try:
        with Stream() as t:
            o=t.rate
            def rate(r,mmss=0,win=7,o=o,t=t):
                o(r,mmss,win); t.lw[5]=t.lw[5]&~(15<<22)|gi<<24|ltf<<22; t.tables()
            t.rate=rate
            setup(t,100,secs=60)
            v=t.rd(0x8328a83c); n=t.rd(0x8328c084); time.sleep(.05); m=t.rd(0x8328c084)
            print('GI',gi,'LTF',ltf,'lw5',hex(t.lw[5]),'TXV3',hex(v),'GIfield',v>>26&3,'PPDUs',(m-n)&0xffff,look(),look(),[hex(x) for x in t.err()],flush=True)
            t.stop()
    except Exception as e: print('GI',gi,ltf,'FAILED',repr(e)[:200],flush=True); time.sleep(8); gapcap.recv(320000000)
