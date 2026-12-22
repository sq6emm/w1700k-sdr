import sys; _A=sys.argv[1:]; sys.argv=sys.argv[:1]
from stream import *
with Stream() as t:
    for r in _A:
        a,b=[int(x,16) for x in r.split('-')]
        for i in range(a,b,32): print(hex(i),' '.join(f'{v:08x}' for v in t.w.run([rf.r32(i+4*k) for k in range(8)])))
