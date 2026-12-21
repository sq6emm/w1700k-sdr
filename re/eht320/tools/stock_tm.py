# SPDX-License-Identifier: MIT
"""macJ: stock MediaTek firmware + test-mode TX on band 2, then a register dump through the stock WM.

OUTLINE / PLAN SCRIPT. The packet builders and parsers below are complete and self-tested
(`python3 -I stock_tm.py --selftest`). The unit-side half needs the driver ioctl MCU_MSG and the
client `mt7996-mcu` described in report.md section 6; until they exist, `Mcu` cannot run.

Flow (report.md section 7):
  0. stage the stock files + firmware.json (schema 4) in a directory, reload the driver
  1. download patch, TM WM, DSP, WA with the existing mt7996-download (host/w1700k radio.download)
  2. poll FW_STATE (0x000e00f0 [2:0]) until 7
  3. EFUSE_CTRL buffer mode: the unit's own EEPROM, byte 0x1af = 1 (testmode), never tag 1
  4. TXPOWER: ATE mode on, SKU / backoff limits off (band 2)
  5. BAND_CONFIG radio enable band 2
  6. TESTMODE_CTRL switch to RF test; BAND_IDX 2; channel; power; frame TX or continuous TX
  7. REG_ACCESS dump while it transmits; TXED_COUNT; stop; normal mode; POWER_CTRL off; RESET_MT
"""
import struct
import sys
import time

# ---- ids (include/hw/mt7996/mcu_cmd.h, mt76 mt76_connac_mcu.h / mt7996/mcu.h / testmode.h) ----
UNI_BAND_CONFIG, UNI_REG_ACCESS, UNI_POWER_CTRL = 0x08, 0x0d, 0x0f
UNI_TXPOWER, UNI_EFUSE_CTRL, UNI_TESTMODE_CTRL, UNI_WSYS_CONFIG = 0x2b, 0x2d, 0x46, 0x0b
EVT_RESULT, EVT_ACCESS_REG, EVT_TESTMODE = 0x01, 0x06, 0x46
OPT_SET_ACK, OPT_QUERY_ACK, OPT_SET_NOACK = 0x07, 0x03, 0x06
S2D_H2N, S2D_H2C, S2D_H2CN = 0, 2, 3

# TESTMODE_CTRL actions / ids / commands
RF_ACTION_SWITCH, RF_ACTION_SET, RF_ACTION_GET = 0, 3, 4
RF_OPER_NORMAL, RF_OPER_RF_TEST = 0, 1
ID = dict(COMMAND=1, POWER=2, TX_RATE=3, TX_MODE=4, TX_LEN=6, TX_COUNT=7, IPG=8, GI=16, STBC=17,
          CHAN_FREQ=18, TXED_COUNT=32, CONT_WAVE_MODE=65, CBW=71, DBW=72, PRIMARY_CH=73,
          ENCODE_MODE=74, BAND=90, TRX_COUNTER_RESET=91, MAC_HEADER=101, SEQ_CTRL=102,
          BAND_IDX=104, RX_PATH=106, TX_PATH=113, NSS=114, ANT_MASK=115, CAL_BITMAP=125,
          IBF_ENABLE=126, EBF_ENABLE=127, GET_TX_POWER=136, HW_TX_MODE=167, PUNCTURE=168,
          TX_TIME=190, MAX_PE=191, AID_OFFSET=204)
CMD_STOP, CMD_START_TX, CMD_CONT_WAVE = 0, 1, 10
FW_CDBW_20 = 0                       # FW_CDBW_*: 20,40,80,160,320 = 0..4
PHY_OFDM = 1                         # MT_PHY_TYPE_*: CCK 0, OFDM 1, HT 2, VHT 4, HE_SU 8 ...
CH_BAND = {'2g': 0, '5g': 1, '6g': 2}

# REG_ACCESS limits (mcu_cmd.h: 124 BASIC / 93 RF per query; 121 keeps the packet a multiple of 16)
REG_BATCH, RF_BATCH = 121, 93
EEPROM_BYTES, EE_PAGE = 7680, 0x400
EE_TESTMODE_EN = 0x1af


def txd(total):
    """32-byte hardware TXD of an MCU command: Q_IDX 0x20, PKT_FMT CMD, HDR_FORMAT CMD."""
    return struct.pack('<II', 0x41000000 | total, 0x00004000) + bytes(24)


def uni(cid, body, seq, option=OPT_SET_ACK, s2d=S2D_H2N):
    """A UNI command: TXD (32) + UNI header (16) + body. Header: le16 len (total-32), le16 cid,
    u8 0, u8 pkt_type 0xa0, u8 frag_n 0, u8 seq, le16 checksum 0, u8 s2d, u8 option, 4 x 0."""
    assert 1 <= seq <= 15 and len(body) % 4 == 0
    total = 48 + len(body)
    assert total <= 4096
    return txd(total) + struct.pack('<HHBBBBHBB4x', total - 32, cid, 0, 0xa0, 0, seq, 0, s2d, option) + body


def tlv(tag, payload):
    return struct.pack('<HH', tag, 4 + len(payload)) + payload


# ---- bodies ----
def tm_body(action, a=0, b=0):
    """TESTMODE_CTRL: rsv4 + TLV{tag 0, len 92, u8 action, u8 icap_len, 2 rsv, le32 a, le32 b,
    76 zero}. a = op_mode (SWITCH) or func_idx (SET/GET); b = func_data."""
    rf = struct.pack('<BBxxII', action, 0, a, b) + bytes(76)
    return bytes(4) + tlv(0, rf)


def tm_switch(seq, op_mode):
    return uni(UNI_TESTMODE_CTRL, tm_body(RF_ACTION_SWITCH, op_mode), seq)


def tm_set(seq, name, data):
    return uni(UNI_TESTMODE_CTRL, tm_body(RF_ACTION_SET, ID[name], data & 0xffffffff), seq)


def tm_get(seq, name, data=0):
    return uni(UNI_TESTMODE_CTRL, tm_body(RF_ACTION_GET, ID[name], data), seq, OPT_QUERY_ACK)


def txpower_ctrl(seq, ctrl_id, value, band=2):
    """TXPOWER: rsv4 + {le16 tag = ctrl_id, le16 len 8, u8 ctrl_id, u8 value, u8 band, u8 0}.
    ctrl_id 0 SKU limit, 3 backoff limit, 6 ATE mode."""
    return uni(UNI_TXPOWER, bytes(4) + tlv(ctrl_id, struct.pack('<BBBx', ctrl_id, value, band)), seq)


def radio_enable(seq, band=2, on=1):
    """BAND_CONFIG: u8 band, 3 rsv + {le16 tag 0 RADIO_ENABLE, le16 len 8, u8 enable, 3 rsv}."""
    return uni(UNI_BAND_CONFIG, struct.pack('<B3x', band) + tlv(0, struct.pack('<B3x', on)), seq)


def eeprom_pages(image, first_seq):
    """EFUSE_CTRL tag 2 BUFFER_MODE, 8 commands: rsv4 + {le16 tag 2, le16 len 8+n, u8 buffer_mode 1,
    u8 format = (7 << 5) | (page << 2) | 1, le16 n} + n data bytes (1024, last 512)."""
    assert len(image) == EEPROM_BYTES
    pages, total = [], (EEPROM_BYTES + EE_PAGE - 1) // EE_PAGE
    for i in range(total):
        data = image[i * EE_PAGE:(i + 1) * EE_PAGE]
        hdr = struct.pack('<BBH', 1, ((total - 1) << 5) | (i << 2) | 1, len(data))
        seq = (first_seq + i - 1) % 15 + 1
        pages.append(uni(UNI_EFUSE_CTRL, bytes(4) + tlv(2, hdr + data), seq))
    return pages


def reg_read(seq, addrs):
    """REG_ACCESS query: rsv4 + n x {le16 tag 0, le16 len 12, le32 addr, le32 0}. Option 0x03 ONLY
    (0x07 would write 0 to every address)."""
    assert 0 < len(addrs) <= 124
    for a in addrs:
        assert 0x70000000 <= a < 0xe0000000 and a & 3 == 0 and a != 0x7c070030, hex(a)
    body = bytes(4) + b''.join(tlv(0, struct.pack('<II', a, 0)) for a in addrs)
    return uni(UNI_REG_ACCESS, body, seq, OPT_QUERY_ACK)


def rf_read(seq, regs):
    """REG_ACCESS RF query: rsv4 + n x {le16 tag 1, le16 len 16, le16 idx=(die<<4)|k, u16 0,
    le32 index, le32 0}. k 0..4 chain bank, 15 TOP; TOP 0x200..0x2ff refused here (wedges SPI)."""
    assert 0 < len(regs) <= RF_BATCH
    out = bytes(4)
    for die, k, index in regs:
        assert die in (0, 1, 2) and (k <= 4 or k == 15) and 0 <= index <= 0xfff
        assert not (k == 15 and 0x200 <= index <= 0x2ff)
        out += tlv(1, struct.pack('<HxxII', (die << 4) | k, index, 0))
    return uni(UNI_REG_ACCESS, out, seq, OPT_QUERY_ACK)


def power_off(seq):
    """POWER_CTRL tag 0 POWER_OFF, power_mode 1: firmware back to the download state (FW_STATE 1)."""
    return uni(UNI_POWER_CTRL, bytes(4) + tlv(0, struct.pack('<B3x', 1)), seq, OPT_SET_NOACK)


# ---- events: RXD (32) + header (12) + body ----
def event_header(pkt):
    """(eid, seq, option, ext_eid, s2d, body). Header at 0x20: le16 len, le16 pkt_type_id, u8 eid,
    u8 seq, u8 option, u8 rsv, u8 ext_eid, 2 rsv, u8 s2d; body at 0x2c."""
    _, _, eid, seq, option, _, ext, _, _, s2d = struct.unpack_from('<HHBBBBBBBB', pkt, 0x20)
    return eid, seq, option, ext, s2d, pkt[0x2c:]


def uni_result(pkt):
    """EVT_RESULT body: u8 cid (le16 in the vendor header), 3 rsv, le32 status (0 = ok)."""
    eid, _, _, _, _, body = event_header(pkt)
    assert eid == EVT_RESULT
    return body[0], struct.unpack_from('<I', body, 4)[0]


def reg_reply(pkt, addrs):
    """EVT_ACCESS_REG body: rsv4 + one 12-byte slot per TLV {tag, len, addr echo, value}. An
    all-zero slot = refused. Returns {addr: value or None}."""
    eid, _, _, _, _, body = event_header(pkt)
    assert eid == EVT_ACCESS_REG
    out = {}
    for i, a in enumerate(addrs):
        tag, ln, echo, value = struct.unpack_from('<HHII', body, 4 + 12 * i)
        out[a] = value if echo == a else None
    return out


def rf_reply(pkt, regs):
    eid, _, _, _, _, body = event_header(pkt)
    assert eid == EVT_ACCESS_REG
    out = {}
    for i, r in enumerate(regs):
        tag, ln, idx, index, value = struct.unpack_from('<HHHxxII', body, 4 + 16 * i)
        out[r] = value if (tag, idx, index) == (1, (r[0] << 4) | r[1], r[2]) else None
    return out


def tm_value(pkt):
    """EVT_TESTMODE body: rsv4, le16 tag, le16 len, le32 func_idx, le32 value."""
    eid, _, _, _, _, body = event_header(pkt)
    assert eid == EVT_TESTMODE
    return struct.unpack_from('<II', body, 8)


# ---- dump list (report.md section 8) ----
def span(base, lo, hi):
    return list(range(base + lo, base + hi, 4))


def dump_list():
    BN, TW, WC = 0x83280000, 0x83290000, 0x832a0000
    a = []
    for base in (BN, TW):
        a += span(base, 0x0000, 0x0100) + [base + 0x1000] + span(base, 0xa000, 0xac00) + \
             span(base, 0xb000, 0xb100) + span(base, 0xc000, 0xc200) + span(base, 0xfc00, 0xfe00)
    a += [WC + 0x3000, WC + 0xc0fc] + span(WC, 0xd4d0, 0xd4e4)
    for chain in range(5):                       # band 2 has 5 RX chains (chain 4 = 0x8324....)
        a += span(0x83200000 + (chain << 16), 0xd000, 0xd100)
    a += span(0x830e4000, 0, 0x400) + span(0x830e2000, 0, 0x100) + span(0x830e3000, 0, 0x200)
    return a


def rf_dump_list(die=2):
    regs = [(die, k, i) for k in range(5) for i in range(0x000, 0x200)]
    regs += [(die, 15, i) for i in range(0x000, 0x200)]          # TOP, never 0x200..0x2ff
    return regs


# ---- unit side (needs mt7996-mcu, report.md section 6) ----
class Mcu:
    """One `mt7996-mcu DEVICE --serve` session: a line of hex (the whole packet) and a timeout in;
    one JSON line out: {"ok":..,"result":..,"events":["hex",...]} (every RX 0 completion until
    the one whose header seq byte matches, or the timeout)."""

    def __init__(self, unit):
        self.unit, self.seq = unit, 0
        self.proc = None      # unit.popen(f'{unit.tool("mt7996-mcu")} /dev/w1700k-sdr --serve')

    def next_seq(self):
        self.seq = self.seq % 15 + 1
        return self.seq

    def send(self, build, *args, timeout_ms=3000, want=True):
        seq = self.next_seq()
        pkt = build(seq, *args)
        raise NotImplementedError('write pkt.hex(), read the JSON line, return matching events')


def run(unit, eeprom_image, freq_khz=5_955_000, ch_band='6g', power=4, frames=True):
    m = Mcu(unit)
    img = bytearray(eeprom_image)
    img[EE_TESTMODE_EN] = 1
    # 3. EEPROM buffer mode (20 s timeouts, as mt76 / vendor)
    for i, p in enumerate(eeprom_pages(bytes(img), 1)):
        pass  # m.send_raw(p, timeout_ms=20000) -> uni_result == (0x2d, 0)
    # 4..5
    m.send(txpower_ctrl, 6, 1)        # ATE mode on
    m.send(txpower_ctrl, 0, 0)        # SKU limit off
    m.send(txpower_ctrl, 3, 0)        # backoff limit off
    m.send(radio_enable, 2, 1)
    # 6. RF test mode, band 2
    m.send(tm_switch, RF_OPER_RF_TEST, timeout_ms=20000)
    m.send(tm_set, 'BAND_IDX', 2)
    m.send(tm_set, 'CBW', FW_CDBW_20)
    m.send(tm_set, 'DBW', FW_CDBW_20)
    m.send(tm_set, 'PRIMARY_CH', 0)
    m.send(tm_set, 'BAND', CH_BAND[ch_band])
    m.send(tm_set, 'CHAN_FREQ', freq_khz, timeout_ms=20000)   # triggers the channel set + cals
    if frames:
        for name, v in (('MAC_HEADER', 0x88), ('SEQ_CTRL', 0), ('TX_COUNT', 0),   # 0 = endless
                        ('TX_MODE', PHY_OFDM), ('TX_RATE', 0), ('POWER', power), ('TX_LEN', 1024),
                        ('TX_TIME', 0), ('TX_PATH', 0x1), ('RX_PATH', 0x1 << 16), ('STBC', 0),
                        ('ENCODE_MODE', 0), ('IBF_ENABLE', 0), ('EBF_ENABLE', 0), ('IPG', 50),
                        ('GI', 0), ('NSS', 1), ('AID_OFFSET', 0), ('PUNCTURE', 0), ('MAX_PE', 2),
                        ('HW_TX_MODE', 0)):
            m.send(tm_set, name, v)
        m.send(tm_set, 'COMMAND', CMD_START_TX, timeout_ms=20000)
    else:
        m.send(tm_set, 'TX_MODE', PHY_OFDM)
        m.send(tm_set, 'TX_RATE', 0)
        m.send(tm_set, 'CONT_WAVE_MODE', 3)
        m.send(tm_set, 'ANT_MASK', 0x1)
        m.send(tm_set, 'COMMAND', CMD_CONT_WAVE, timeout_ms=20000)
    # 7. dump while transmitting, twice
    addrs = dump_list()
    for k in range(0, len(addrs), REG_BATCH):
        m.send(reg_read, addrs[k:k + REG_BATCH])
    m.send(tm_get, 'TXED_COUNT')
    m.send(tm_set, 'COMMAND', CMD_STOP)
    m.send(tm_switch, RF_OPER_NORMAL, timeout_ms=20000)
    m.send(txpower_ctrl, 6, 0)


def selftest():
    p = tm_set(1, 'CHAN_FREQ', 5_760_000)
    assert len(p) == 144 and p[0:4] == struct.pack('<I', 0x41000090) and p[0x22] == 0x46
    assert p[0x2b] == 7 and p[0x27] == 1 and struct.unpack_from('<HH', p, 0x34) == (0, 92)
    assert struct.unpack_from('<BxxxII', p, 0x38) == (3, 18, 5_760_000)
    t = txpower_ctrl(2, 6, 1)
    assert len(t) == 60 and t[0x30:0x3c] == bytes(4) + bytes([6, 0, 8, 0, 6, 1, 2, 0])
    pages = eeprom_pages(bytes(EEPROM_BYTES), 3)
    assert [len(x) for x in pages] == [48 + 12 + 1024] * 7 + [48 + 12 + 512]
    assert pages[0][0x38:0x3c] == bytes([1, 0xe1, 0, 4]) and pages[7][0x39] == 0xfd
    r = reg_read(4, list(range(0x83280000, 0x83280000 + 4 * REG_BATCH, 4)))
    assert len(r) % 16 == 0 and len(r) == 48 + 4 + 12 * REG_BATCH and r[0x2b] == 3
    d = dump_list()
    print(f'selftest ok; dump {len(d)} words = {-(-len(d) // REG_BATCH)} REG_ACCESS commands; '
          f'RF dump {len(rf_dump_list())} regs = {-(-len(rf_dump_list()) // RF_BATCH)} commands')


if __name__ == '__main__':
    if '--selftest' in sys.argv:
        selftest()
