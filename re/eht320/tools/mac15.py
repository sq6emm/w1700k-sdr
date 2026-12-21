"""TRANSMITS (band 2, dummy loads): ONE QoS-data frame through the MAC with the stock firmware's TXD and its LWTBL/UWTBL
entry for wcid 3 (copied from the stock test mode), via the PLE CPU port. env APPLY=groups (stock values first), NOACK=1,
N=frames. Prints PHY counters, captured TXV and MIB."""
import sys, time, struct, json, os, subprocess
sys.path.insert(0, '/home/dawszy/git/my/w1700k-sdr/host'); sys.path.insert(0, '/tmp/claude-1000/s/893765047286/scratchpad')
from w1700k import config as c, rf
from w1700k.unit import Unit
from w1700k.wm import Wm
import coda
st = json.load(open('/tmp/claude-1000/s/893765047286/scratchpad/' + os.environ.get('LWSRC', 'stock_ple.json')))
st = st.get('tx', st)
g = lambda a: st['%08x' % a]
W = 3
LW = [g(0x820d8000 | W << 8 | d << 2) for d in range(40)]
UW = [g(0x820c6000 | W << 6 | d << 2) for d in range(16)]
WDUCR, UWDUCR, MIB, ARB, P = 0x820d4370, 0x820c4104, 0x830ed000, 0x830e3000, 0x820c0000
if os.environ.get('APPLY'):
    print(subprocess.run(['python3', 'applystock.py', os.environ['APPLY']], capture_output=True, text=True).stdout.splitlines()[0])
hdr = struct.pack('<HH6s6s6sHH', 0x0088, 0, bytes.fromhex('f30201221100')[::-1] if False else bytes([0x00, 0x11, 0x22, 0x01, 0x02, 0xf3]),
                  bytes([0x02, 0, 0, 0, 0, 0x01]), bytes([0x02, 0, 0, 0, 0, 0x01]), 0, 0)
frame = hdr + bytes([0x55]) * int(os.environ.get('BODY', '200'))
noack = int(os.environ.get('NOACK', '1'))
txd = [len(frame) + 32 | 1 << 23 | 9 << 25, int(os.environ.get('DW1', '0x040da003'), 0), 0x28, int(os.environ.get('DW3', hex(0xc000ffc0 | noack)), 0), 1, 0, int(os.environ.get('DW6', '0x1c'), 0), 0x1fff0000]
def mib(w):
    v = []
    for k in range(0, 0x800, 0x100): v += w.run([rf.r32(MIB + k + 4 * j) for j in range(64)])
    return v
with Wm(Unit(c.load().unit)) as w:
    r = lambda a: w.run([rf.r32(a)])[0]
    w.unlock_tx()
    w.run([rf.w32(WDUCR, 0)] + [rf.w32(0x820d8000 | W << 8 | d << 2, v) for d, v in enumerate(LW)])
    w.run([rf.w32(UWDUCR, 0)] + [rf.w32(0x820c6000 | W << 6 | d << 2, v) for d, v in enumerate(UW)])
    print('LWTBL back', ' '.join('%08x' % x for x in w.run([rf.r32(0x820d8000 | W << 8 | d << 2) for d in range(14)])))
    arb = r(ARB)
    w.run([rf.rmw32(ARB, 1 << 8, 0)])
    c070 = r(0x8328c070)
    w.run([rf.w32(0x8328c070, c070 | 2), rf.w32(0x8328c070, 1)])
    mib(w); pre = mib(w)
    for n in range(int(os.environ.get('N', '1'))):
        nw = (32 + len(frame) + 3) // 4
        w.run([rf.w32(P + 0x358, 3 << 24), rf.w32(P + 0x350, 0x80000000 | nw)])
        for _ in range(100):
            if not r(P + 0x350) >> 31: break
        w.run([rf.w32(P + 0x354, 0x80000000)])
        for _ in range(100):
            a1 = r(P + 0x354)
            if not a1 >> 31: break
        fid = a1 & 0x1fff
        body = frame + b'\0' * (-len(frame) % 4)
        words = txd + list(struct.unpack(f'<{len(body)//4}I', body))
        base = 0xa0000000 | fid << 15
        for i in range(0, len(words), 32):
            w.run([rf.w32(base + 4 * (i + j), v) for j, v in enumerate(words[i:i + 32])])
        w.run([rf.w32(P + 0x324, (fid << 16 | fid) if os.environ.get('LISTFIX') else 0x1fff0000 | fid), rf.w32(P + 0x320, 0x9c01afff)])
        time.sleep(0.05)
    if os.environ.get('PAINT'):
        import hellfont
        dt = float(os.environ.get('DT', '0.3'))
        for pos in hellfont.rows(os.environ['PAINT']):
            t_end = time.time() + dt
            if not pos:
                w.run([rf.rmw32(ARB, 1 << 8, 1 << 8)]); time.sleep(dt); continue
            w.run([rf.rmw32(ARB, 1 << 8, 0)])
            while time.time() < t_end:
                for pri in pos:
                    w.run([rf.w32(0x83281000, 0xa4000000 | pri << 20), rf.w32(0x830e40e8, 0x1280ffe0 | pri << 16)])
        w.run([rf.rmw32(ARB, 1 << 8, 1 << 8)])
    if os.environ.get('PATTERN'):
        dt = float(os.environ.get('DT', '0.5'))
        for pri in [int(v) for v in os.environ['PATTERN'].split(',')]:
            if pri < 0:
                w.run([rf.rmw32(ARB, 1 << 8, 1 << 8)])
            else:
                w.run([rf.w32(0x83281000, 0xa4000000 | pri << 20), rf.w32(0x830e40e8, 0x1280ffe0 | pri << 16), rf.rmw32(ARB, 1 << 8, 0)])
            print('pat', pri, round(time.time(), 3), flush=True)
            time.sleep(dt)
    for _ in range(3):
        ad = w.read_rf([(0x20, i) for i in (0x080, 0x081, 0x082, 0x083, 0x085, 0x086)])
        mm = w.run([rf.r32(a) for a in (0x83207370, 0x83207388, 0x83207398, 0x8320f024, 0x8320f034, 0x8328c084, 0x8328a808, 0x8328a814)])
        print('during: adie0', ' '.join('%08x' % x for x in ad), '| 7370/7388/7398/f024/f034/c084/a808/a814', ' '.join('%08x' % x for x in mm))
    time.sleep(0.2)
    post = mib(w)
    print('fid', hex(fid))
    print('PHY dbg c070/84/88', ' '.join('%x' % x for x in w.run([rf.r32(a) for a in (0x8328c070, 0x8328c084, 0x8328c088)])))
    print('PHY TXV', ' '.join('%08x' % x for x in w.run([rf.r32(a) for a in range(0x8328a830, 0x8328a860, 4)])))
    print('TMAC TXV', ' '.join('%08x' % x for x in w.run([rf.r32(a) for a in range(0x830e4478, 0x830e44c0, 4)])))
    print('MIB', ' '.join(f'{coda.name(MIB + 4 * i).replace("BN0_WF_MIB_TOP_", "")}:{b:#x}' for i, (a, b) in enumerate(zip(pre, post)) if b != a and b != 0xdeadbeef))
    w.run([rf.w32(0x8328c070, c070), rf.rmw32(ARB, 1 << 8, arb & 1 << 8)])
