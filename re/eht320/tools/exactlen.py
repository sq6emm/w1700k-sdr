"""exactlen.py NSYM...: does the MAC plan the PSDU the encoder expects (eht_stream.layout, MCS13)? Random bodies. TRANSMITS (dummy loads)."""
import sys, os; ARGS = sys.argv[1:]
from ampdu import *
with Tx() as t:
    t.edca(); t.no_report(); t.no_fill(); t.rate(0x3cd)
    for ns in map(int, ARGS):
        L = (ns*39200-16)//8; left = L//128; F = []
        while left: f = min(31, left); F.append(f*128-8); left -= f
        fr = [A.X.frame_bytes(n=26, seq=k)+os.urandom(f-26) for k, f in enumerate(F)]; t.limits(len(fr)); t.put_host(fr); t.queue(copies=3, lead=int(os.environ.get('LEADN', '29'))); c0 = t.rd(0x8328c084) & 0xffff; ops = [rf.rmw32(ARB, 256, 0)]; us = int((ns*13.6*3+6500)/36)+5
        for _ in range(36): ops += [rf.delay(us), rf.r32(0x8328c084), rf.r32(0x8328a858)]
        v = t.w.run(ops)[1:]; time.sleep(.03); t.off(); s = [((v[3*i+1]-c0) & 0xffff, v[3*i+2] & 0x3fffff) for i in range(36)]
        ch = [(3*0+us*i, *s[i]) for i in range(36) if i == 0 or s[i] != s[i-1]]
        print(f'{ns} symbols ({ns*13.6/1000:.2f} ms) {len(fr)} frames: wanted {L}, seen', {l: sum(x[1] == l for x in s) for l in dict.fromkeys(x[1] for x in s)}, 'timeline', ch, 'PPDUs', (t.rd(0x8328c084)-c0) & 0xffff, 'err', hex(t.err()[1]), flush=True)
