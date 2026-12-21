"""Stock MediaTek firmware (patch 2024-07-26, TESTMODE WM, DSP, WA) with our driver; test-mode TX on
band 2 and register dumps through the stock WM (REG_ACCESS query only). Dummy loads on band 2.

stockrun.py load                 stage + driver reload + 4 downloads, then FW_STATE
stockrun.py state                FW_STATE word
stockrun.py drain MS
stockrun.py ping                 REG_ACCESS of a few PHY words
stockrun.py run [opts]           eeprom, ATE, radio on, RF test, channel, dumps idle/TX, stop
   env FREQ (kHz, 5955000), CHB (2=6g,1=5g), MODE (frames|cont), POWER (4), OUT (prefix)
stockrun.py dump FILE            one dump now
stockrun.py cmd NAME VALUE       one TESTMODE SET
"""
import json, os, struct, sys, time, hashlib
from pathlib import Path
sys.path.insert(0, '/home/dawszy/git/my/w1700k-sdr/host')
sys.path.insert(0, '/tmp/claude-1000/s/893765047286/scratchpad/agent_macJ')
sys.path.insert(0, '/tmp/claude-1000/s/893765047286/scratchpad')
import stock_tm as S
from snap2 import addrs as snap_addrs
from w1700k import config as C, firmware, wm
from w1700k.unit import Unit
from w1700k.radio import Radio, unit_eeprom, eeprom_image

FW = Path('/tmp/claude-1000/s/893765047286/scratchpad/stockfw')
DEV = '/dev/w1700k-sdr'
EXTRA = [0x8328e424, 0x8328e75c, 0x8328ff68] + [0x8320c2f8 + (c << 16) for c in range(4)]
EXTRA += [0x830e2038, 0x830e3000]
for c in range(4):
    b = 0x8320c000 + (c << 16)
    EXTRA += [b + o for o in range(0, 0x400, 4)] + [0x8320d3c4 + (c << 16)]
EXTRA += list(range(0x8328e400, 0x8328e800, 4)) + list(range(0x8328fe00, 0x8328ff80, 4))
EXTRA += list(range(0x830e4400, 0x830e4500, 4)) + [0x832a3008]


def manifest(tm=True):
    ours = json.load(open('/home/dawszy/git/my/w1700k-sdr/firmware/build/firmware.json'))
    files = [('patch', 'WIFI_MT7990_PATCH_MCU_1_1_hdr.bin', []),
             ('wm', 'WIFI_RAM_CODE_MT7990_1_1_TESTMODE.bin' if tm else 'WIFI_RAM_CODE_MT7990_1_1.bin', []),
             ('dsp', 'WIFI_MT7990_PHY_RAM_CODE_1_1.bin', ['--dsp']),
             ('wa', 'WIFI_MT7990_WACPU_RAM_CODE_1_1.bin', ['--wa'])]
    cont = []
    for role, name, flags in files:
        d = (FW / name).read_bytes()
        cont.append({'role': role, 'file': name, 'size': len(d), 'sha256': hashlib.sha256(d).hexdigest(), 'flags': flags})
    (FW / 'firmware.json').write_text(json.dumps({'schema': 4, 'rom': ours['rom'], 'containers': cont}, indent=1))
    return firmware.load(FW)


def unit():
    return Unit(C.load().unit)


def fw_state(u):
    out = u.run(f'{u.tool("mt7996-probe")} {DEV} 0x000e00f0 4').stdout.decode()
    return out.strip()


class Mcu:
    def __init__(self, u):
        self.u, self.seq = u, 0
        self.p = u.popen(f'{u.tool("w1700k-mcu")} {DEV} --serve')

    def close(self):
        self.p.stdin.close(); self.p.wait(10)

    def raw(self, pkt, timeout_ms=3000):
        self.p.stdin.write(f'{pkt.hex()} {timeout_ms}\n'); self.p.stdin.flush()
        line = self.p.stdout.readline()
        if not line:
            raise RuntimeError('mcu session ended')
        r = json.loads(line)
        r['rings'] = [int(e.split(':')[0]) for e in r['events']]
        r['events'] = [bytes.fromhex(e.split(':')[1]) for e in r['events']]
        return r

    def send(self, build, *args, timeout_ms=3000, quiet=False):
        self.seq = self.seq % 15 + 1
        pkt = build(self.seq, *args)
        r = self.raw(pkt, timeout_ms)
        match = [e for e in r['events'] if len(e) > 0x25 and e[0x25] == self.seq]
        other = [e for e in r['events'] if e not in match]
        if not quiet or not match:
            desc = build.__name__ + ' ' + ' '.join(str(a) if not isinstance(a, (list, bytes)) else f'[{len(a)}]' for a in args)
            info = ''
            if match:
                eid = match[0][0x24]
                if eid == S.EVT_RESULT:
                    info = 'RESULT cid %#x status %#x' % S.uni_result(match[0])
                elif eid == S.EVT_TESTMODE:
                    info = 'TM func %d value %#x' % S.tm_value(match[0])
                else:
                    info = f'eid {eid:#x} len {len(match[0])}'
            print(f'  {desc}: ok={r["ok"]} {r["errno"]} matched={r["matched"]} {info} (+{len(other)} other)', flush=True)
            for e in other[:3]:
                print(f'    other eid {e[0x24]:#x} seq {e[0x25]} len {len(e)} {e[0x20:0x40].hex()}')
        return r, (match[0] if match else None)

    def regs(self, addrs):
        out = {}
        for k in range(0, len(addrs), S.REG_BATCH):
            part = addrs[k:k + S.REG_BATCH]
            _, ev = self.send(S.reg_read, part, quiet=True)
            if ev is None or ev[0x24] != S.EVT_ACCESS_REG:
                print('  reg batch failed at', hex(part[0])); continue
            out.update({f'{a:08x}': v for a, v in S.reg_reply(ev, part).items()})
        return out

    def tm(self, name, value, timeout_ms=3000):
        return self.send(S.tm_set, name, value, timeout_ms=timeout_ms)


def dump_addrs():
    return snap_addrs() + EXTRA


def do_load():
    u = unit()
    fw = manifest(tm=os.environ.get('WM', 'tm') == 'tm')
    print('staging + loading', [c.path.name for c in fw.containers], flush=True)
    wm.load(Radio(u), fw, C.load().unit.module)
    for i in range(20):
        s = fw_state(u); print('FW_STATE', s)
        if '"word0":"0x00000007"' in s:
            break
        time.sleep(0.2)


def do_run():
    u = unit()
    freq = int(os.environ.get('FREQ', '5955000')); chb = int(os.environ.get('CHB', '2'))
    mode = os.environ.get('MODE', 'frames'); power = int(os.environ.get('POWER', '4'))
    out = os.environ.get('OUT', 'stock')
    ee = bytearray(eeprom_image(unit_eeprom(u)))
    ee[S.EE_TESTMODE_EN] = 1
    if 'EE191' in os.environ:
        ee[0x191] = (ee[0x191] & ~7) | int(os.environ['EE191'])
    m = Mcu(u)
    try:
        for p in S.eeprom_pages(bytes(ee), 1):
            m.seq = p[0x27]
            r = m.raw(p, 20000)
            ev = [e for e in r['events'] if len(e) > 0x25 and e[0x25] == p[0x27]]
            print('  eeprom page seq', p[0x27], 'matched', r['matched'], ('RESULT cid %#x status %#x' % S.uni_result(ev[0])) if ev and ev[0][0x24] == 1 else [e[0x20:0x30].hex() for e in r['events']])
        m.send(S.txpower_ctrl, 6, 1)
        m.send(S.txpower_ctrl, 0, 0)
        m.send(S.txpower_ctrl, 3, 0)
        m.send(S.radio_enable, 2, 1)
        m.send(S.tm_switch, S.RF_OPER_RF_TEST, timeout_ms=20000)
        m.tm('BAND_IDX', 2)
        for n, v in (('CBW', 0), ('DBW', 0), ('PRIMARY_CH', 0), ('BAND', chb)):
            m.tm(n, v)
        m.tm('CHAN_FREQ', freq, 20000)
        m.tm('POWER', power)
        m.send(S.tm_get, 'GET_TX_POWER')
        json.dump(m.regs(dump_addrs()), open(f'{out}_idle.json', 'w'), indent=0)
        print('idle dump saved', flush=True)
        if mode == 'frames':
            for n, v in (('MAC_HEADER', 0x88), ('SEQ_CTRL', 0), ('TX_COUNT', 0), ('TX_MODE', S.PHY_OFDM),
                         ('TX_RATE', 0), ('POWER', power), ('TX_LEN', 1024), ('TX_TIME', 0), ('TX_PATH', 1),
                         ('RX_PATH', 1 << 16), ('STBC', 0), ('ENCODE_MODE', 0), ('IBF_ENABLE', 0), ('EBF_ENABLE', 0),
                         ('IPG', 50), ('GI', 0), ('NSS', 1), ('AID_OFFSET', 0), ('PUNCTURE', 0), ('MAX_PE', 2),
                         ('HW_TX_MODE', 0)):
                m.tm(n, v)
            m.tm('COMMAND', S.CMD_START_TX, 20000)
        else:
            m.tm('TX_MODE', S.PHY_OFDM); m.tm('TX_RATE', 0); m.tm('CONT_WAVE_MODE', 3); m.tm('ANT_MASK', 1)
            m.tm('COMMAND', S.CMD_CONT_WAVE, 20000)
        time.sleep(1)
        m.send(S.tm_get, 'TXED_COUNT')
        mib = [0x830ed000 + o for o in range(0, 0x100, 4)] + [0x8328c070, 0x8328c084, 0x8328c088]
        print('  dbg', {k: hex(v) for k, v in m.regs(mib[-3:]).items() if v is not None})
        json.dump(m.regs(dump_addrs()), open(f'{out}_tx.json', 'w'), indent=0)
        print('tx dump saved', flush=True)
        m.send(S.tm_get, 'TXED_COUNT')
        print('  dbg', {k: hex(v) for k, v in m.regs(mib[-3:]).items() if v is not None})
        json.dump(m.regs(dump_addrs()), open(f'{out}_tx2.json', 'w'), indent=0)
        m.tm('COMMAND', S.CMD_STOP, 20000)
        m.send(S.tm_get, 'TXED_COUNT')
    finally:
        m.close()


if __name__ == '__main__':
    a = sys.argv[1]
    if a == 'load':
        do_load()
    elif a == 'state':
        print(fw_state(unit()))
    elif a == 'drain':
        u = unit(); print(u.run(f'{u.tool("w1700k-mcu")} {DEV} --drain {sys.argv[2]}').stdout.decode()[:4000])
    elif a == 'ping':
        m = Mcu(unit())
        print({k: (hex(v) if v is not None else None) for k, v in m.regs([0x8328b000, 0x83280018, 0x832a3000, 0x830e3000]).items()})
        m.close()
    elif a == 'run':
        do_run()
    elif a == 'dump':
        m = Mcu(unit()); json.dump(m.regs(dump_addrs()), open(sys.argv[2], 'w'), indent=0); m.close()
    elif a == 'cmd':
        m = Mcu(unit()); m.tm(sys.argv[2], int(sys.argv[3], 0), 20000); m.close()
    elif a == 'leave':
        m = Mcu(unit())
        m.tm('COMMAND', 0, 20000)
        m.send(S.tm_switch, S.RF_OPER_NORMAL, timeout_ms=20000)
        m.send(S.txpower_ctrl, 6, 0)
        m.close()
