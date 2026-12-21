import sys, json, time, os
sys.path.insert(0,'/tmp/claude-1000/s/893765047286/scratchpad'); sys.path.insert(0,'/tmp/claude-1000/s/893765047286/scratchpad/agent_macJ')
import stockrun as R, stock_tm as S, tmsetup
cbw = int(os.environ.get('CBW', '4'))
frame = [(n, v) for n, v in tmsetup.FRAME if n not in ('TX_MODE', 'TX_RATE', 'TX_LEN', 'ENCODE_MODE')] + [('ENCODE_MODE', 1), ('TX_MODE', 13 if cbw else 1), ('TX_RATE', 0), ('TX_LEN', 1024)]
m = R.Mcu(R.unit())
tmsetup.setup(m, 5760000, 1, frame, cbw)
for n, v in (('CBW', cbw), ('DBW', cbw), ('PRIMARY_CH', 0), ('BAND', 1)): m.tm(n, v)
m.tm('CHAN_FREQ', 5760000, 20000)
m.tm('COMMAND', S.CMD_START_TX, 20000); time.sleep(0.5)
A = [a for a in range(0x830e6000, 0x830f0000, 4) if not 0x830ed000 <= a < 0x830ee000]
A += list(range(0x820d4000, 0x820d4400, 4)) + list(range(0x820c4000, 0x820c4200, 4))
d = m.regs(A)
m.tm('COMMAND', S.CMD_STOP, 20000)
json.dump(d, open(os.environ.get('OUT', 'stock_lmac_eht.json'), 'w')); print(len(d))
m.close()
