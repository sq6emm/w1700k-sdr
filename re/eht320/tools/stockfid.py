"""Stock TM EHT TX running; scan PLE fids for the TM frame TXD. env CBW FREQ BAND NF"""
import sys, json, time, os
sys.path.insert(0,'/tmp/claude-1000/s/893765047286/scratchpad'); sys.path.insert(0,'/tmp/claude-1000/s/893765047286/scratchpad/agent_macJ')
import stockrun as R, stock_tm as S, tmsetup
freq = int(os.environ.get('FREQ', '5760000')); band = int(os.environ.get('BAND', '1')); cbw = int(os.environ.get('CBW', '4'))
frame = [(n, v) for n, v in tmsetup.FRAME if n not in ('TX_MODE', 'TX_RATE', 'TX_LEN', 'ENCODE_MODE')] + [('ENCODE_MODE', 1), ('TX_MODE', 13), ('TX_RATE', 0), ('TX_LEN', 1024)]
m = R.Mcu(R.unit())
tmsetup.setup(m, freq, band, frame, cbw)
for n, v in (('CBW', cbw), ('DBW', cbw), ('PRIMARY_CH', 0), ('BAND', band)): m.tm(n, v)
m.tm('CHAN_FREQ', freq, 20000)
m.tm('COMMAND', S.CMD_START_TX, 20000); time.sleep(0.5)
NF = int(os.environ.get('NF', '0x1000'), 0)
d = m.regs([0xa0000000 | f << 15 | 4 * i for f in range(NF) for i in (0, 1)])
hits = [f for f in range(NF) if (d['%08x' % (0xa0000000 | f << 15 | 4)] & 0xfff) == 3 or 1000 < (d['%08x' % (0xa0000000 | f << 15)] & 0xffff) < 1200]
print('hits', [hex(f) for f in hits[:40]])
d2 = m.regs([0xa0000000 | f << 15 | 4 * i for f in hits[:40] for i in range(24)])
m.send(S.tm_get, 'TXED_COUNT')
m.tm('COMMAND', S.CMD_STOP, 20000)
for f in hits[:40]:
    print(hex(f), ' '.join('%08x' % d2['%08x' % (0xa0000000 | f << 15 | 4 * i)] for i in range(24)))
json.dump(d2, open('stock_fid_eht.json', 'w'))
m.close()
