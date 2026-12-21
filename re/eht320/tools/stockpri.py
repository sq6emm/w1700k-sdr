"""Stock TM EHT-320 with PUNCTURE=$PUNC; dumps TXV + MAC/RATE pages. OUT"""
import sys, json, time, os
sys.path.insert(0,'/tmp/claude-1000/s/893765047286/scratchpad'); sys.path.insert(0,'/tmp/claude-1000/s/893765047286/scratchpad/agent_macJ')
import stockrun as R, stock_tm as S, tmsetup
p = int(os.environ.get('PUNC', '0'), 0)
frame = [(n, v) for n, v in tmsetup.FRAME if n not in ('TX_MODE', 'TX_RATE', 'TX_LEN', 'ENCODE_MODE', 'PUNCTURE')] + [('ENCODE_MODE', 1), ('TX_MODE', 13), ('TX_RATE', 0), ('TX_LEN', 1024), ('PUNCTURE', p)]
m = R.Mcu(R.unit())
tmsetup.setup(m, 5760000, 1, frame, 4)
for n, v in (('CBW', 4), ('DBW', int(os.environ.get('DBW','4'))), ('PRIMARY_CH', int(os.environ.get('PRI','0'))), ('BAND', 1)): m.tm(n, v)
m.tm('CHAN_FREQ', 5760000, 20000)
m.tm('COMMAND', S.CMD_START_TX, 20000); time.sleep(0.5)
m.send(S.tm_get, 'TXED_COUNT')
A = list(range(0x8328a800, 0x8328a900, 4)) + [a for a in range(0x830e0000, 0x830f0000, 4) if not 0x830ed000 <= a < 0x830ee000] + list(range(0x83280000, 0x83283000, 4)) + list(range(0x832a0000, 0x832a1000, 4))
d = m.regs(A)
m.tm('COMMAND', S.CMD_STOP, 20000)
json.dump(d, open(os.environ.get('OUT', 'stock_punc.json'), 'w'))
print('PHY TXV', ' '.join('%08x' % d['%08x' % a] for a in range(0x8328a830, 0x8328a860, 4)))
m.close()
