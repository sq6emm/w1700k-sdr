"""Stock TM: EHT_SU 320 MHz frames on band 2; dumps TXV, WTBL, PLE TXD and the wide/w2 sets. env FREQ BAND CBW MODE MCS OUT"""
import sys, json, time, os
sys.path.insert(0,'/tmp/claude-1000/s/893765047286/scratchpad'); sys.path.insert(0,'/tmp/claude-1000/s/893765047286/scratchpad/agent_macJ')
import stockrun as R, stock_tm as S, tmsetup
from stockwide import A
from widelist2 import A2
freq = int(os.environ.get('FREQ', '5760000')); band = int(os.environ.get('BAND', '1')); cbw = int(os.environ.get('CBW', '4'))
mode = int(os.environ.get('MODE', '13')); mcs = int(os.environ.get('MCS', '0')); out = os.environ.get('OUT', 'stock_eht')
frame = [(n, v) for n, v in tmsetup.FRAME if n not in ('TX_MODE', 'TX_RATE', 'TX_LEN', 'ENCODE_MODE')] + [('ENCODE_MODE', int(os.environ.get('LDPC', '1')))] + [('TX_MODE', mode), ('TX_RATE', mcs), ('TX_LEN', int(os.environ.get('LEN', '1024')))]
m = R.Mcu(R.unit())
tmsetup.setup(m, freq, band, frame, cbw)
for n, v in (('CBW', cbw), ('DBW', cbw), ('PRIMARY_CH', 0), ('BAND', band)): m.tm(n, v)
m.tm('CHAN_FREQ', freq, 20000)
m.tm('COMMAND', S.CMD_START_TX, 20000); time.sleep(0.5)
m.send(S.tm_get, 'TXED_COUNT'); time.sleep(0.5); m.send(S.tm_get, 'TXED_COUNT')
X = list(range(0x820d8000 | 3 << 8, (0x820d8000 | 3 << 8) + 160, 4)) + list(range(0x820c6000 | 3 << 6, (0x820c6000 | 3 << 6) + 64, 4))
for fid in range(0, 0x40): X += [0xa0000000 | fid << 15 | 4 * i for i in range(16)]
d = m.regs(X + A + A2)
d2 = m.regs(A)
m.tm('COMMAND', S.CMD_STOP, 20000)
json.dump({'tx': d, 'tx2': d2}, open(out + '.json', 'w'))
g = lambda a: d['%08x' % a]
print('PHY TXV', ' '.join('%08x' % g(a) for a in range(0x8328a830, 0x8328a860, 4)))
print('TMAC TXV', ' '.join('%08x' % g(a) for a in range(0x830e4478, 0x830e44c0, 4)))
print('LW3', ' '.join('%08x' % g(0x820d8000 | 3 << 8 | k << 2) for k in range(40)))
for fid in range(0x40):
    w = [g(0xa0000000 | fid << 15 | 4 * i) for i in range(8)]
    if w[0] and 900 < (w[0] & 0xffff) < 1200: print('TXD fid', hex(fid), ' '.join('%08x' % x for x in w))
m.close()
