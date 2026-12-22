"""ackpol.py: gap between PPDUs against the QoS ack policy in our frames and the frame's rate-table/TXD bits. TRANSMITS (dummy loads)."""
import sys; _A = sys.argv[1:]; sys.argv = sys.argv[:1]
from timeline import *
def per_us(t):
    a = t.w.run([rf.r32(0x81060068), rf.r32(0x8328c084)]); time.sleep(.6); b = t.w.run([rf.r32(0x81060068), rf.r32(0x8328c084)]); return round((b[0]-a[0])/max(1, (b[1]-a[1]) & 0xffff), 1)
def go():
    L, F = lens_for(100); per = len(F)
    with Stream() as t:
        for nm, fc, q in (('normal', None, 0), ('no ack', None, 0x20), ('no explicit', None, 0x40), ('block ack', None, 0x60), ('broadcast', 'bc', 0), ('not QoS: data', 0x08, 0)):
            fr = []
            for k in range(per):
                h = bytearray(A.X.frame_bytes(n=26, seq=29+k)); h[24] = h[24] & ~0x60 | q
                if fc == 'bc': h[4:10] = b'\xff'*6
                elif fc: h[0] = fc
                fr.append(bytes(h)+os.urandom(F[k]-26))
            t.memory(fr); t.start(per, per, F[0], F[-1], 60, 1720); time.sleep(.1)
            try: alive(t)
            except Dead: print(nm, 'no PPDUs'); t.stop(); continue
            print(nm, per_us(t), 'us, PSDU', t.rd(0x8328a858) & 0x3fffff, flush=True); t.stop()
persist(go)
