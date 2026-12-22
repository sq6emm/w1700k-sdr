"""fetchrate.py: how fast the MAC gets payload: frames left over after the first PPDU, by frame length and memory. TRANSMITS (loads)."""
from ampdu import *
import sys
def left(t):                                          # frames still queued after exactly one PPDU: length of the second PPDU is the cleanest sign
    pass
with Tx() as t:
    t.limits(); t.edca(); t.rate(0x3cd); t.put([A.X.frame_bytes(n=300, seq=k) for k in range(4)]); t.queue(); t.go(); t.off()
    for host in (0, 1):
        for n, fl in ((24, 4063), (48, 2031), (96, 1015), (24, 2031), (24, 1015)):
            fr = [A.X.frame_bytes(n=fl, seq=k) for k in range(n)]; (t.put_host if host else t.put)(fr); t.queue(); r = t.go(steps=60, us=60); t.off()
            # first PPDU's length, then the first length after the count has moved
            sub = (fl+4+4+3)//4*4; l1 = max([l for c, l in r if c == 0 and l != 0][-1:] or [0]); after = [l for c, l in r if c >= 1 and l != l1]; l2 = after[0] if after else 0
            n1, n2 = l1//sub, l2//sub; dur = l1/4900*13.6+45
            print(f'{"host" if host else "CRAM"} {n} x {fl}: first PPDU {n1} frames, {dur:.0f} us; second {n2} (new {max(0, n-n1)}) -> delivered {n1-(n2-max(0, n-n1))} in the first: {dur/max(1, n1-(n2-max(0, n-n1))):.1f} us/frame  {brief(r)[:6]}', flush=True)
