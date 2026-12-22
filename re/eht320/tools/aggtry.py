import sys
sys.argv = sys.argv[:1]
import ampscan as A
with A.S() as s:
    for t in ('warm', 'plain'): print(t, s.shot(steps=20))
    s.a2 = 0x80000000
    print('AGG_EN', s.shot(steps=20)); print('AGG_EN again', s.shot(steps=20))
    for n, f in (('no 0xc0 (hw SN)', (3, 0x80000000)), ('REM 2', (3, 0x1800)), ('NOACK', (3, 1))): print('AGG_EN +', n, s.shot(txd=f, steps=20))
    s.lw[4] = 0x78000007; s.tables(); print('AGG_EN win 7', s.shot(steps=20))
    s.lw[4] = 0xf8000004; s.tables(); print('AGG_EN ba_mode', s.shot(steps=20))
    s.a2 = 0; print('plain', s.shot(steps=20))
