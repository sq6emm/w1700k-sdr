"""Stock TM setup on band 2 (EEPROM buffer, ATE, radio on, RF test, 5760 MHz, frame TX params). setup(m)."""
import sys
sys.path.insert(0,'/tmp/claude-1000/s/893765047286/scratchpad'); sys.path.insert(0,'/tmp/claude-1000/s/893765047286/scratchpad/agent_macJ')
import stockrun as R, stock_tm as S
FRAME = (('MAC_HEADER', 0x88), ('SEQ_CTRL', 0), ('TX_COUNT', 0), ('TX_MODE', 1), ('TX_RATE', 0), ('POWER', 4), ('TX_LEN', 1024),
         ('TX_TIME', 0), ('TX_PATH', 1), ('RX_PATH', 1 << 16), ('STBC', 0), ('ENCODE_MODE', 0), ('IBF_ENABLE', 0), ('EBF_ENABLE', 0),
         ('IPG', 50), ('GI', 0), ('NSS', 1), ('AID_OFFSET', 0), ('PUNCTURE', 0), ('MAX_PE', 2), ('HW_TX_MODE', 0))
def setup(m, freq=5760000, band=1, frame=FRAME, cbw=0):
    u = R.unit()
    ee = bytearray(R.eeprom_image(R.unit_eeprom(u))); ee[S.EE_TESTMODE_EN] = 1
    for p in S.eeprom_pages(bytes(ee), 1):
        m.seq = p[0x27]; m.raw(p, 20000)
    for b, a in ((S.txpower_ctrl, (6, 1)), (S.txpower_ctrl, (0, 0)), (S.txpower_ctrl, (3, 0)), (S.radio_enable, (2, 1))):
        m.send(b, *a, quiet=True)
    m.send(S.tm_switch, S.RF_OPER_RF_TEST, timeout_ms=20000, quiet=True)
    for n, v in (('BAND_IDX', 2), ('CBW', cbw), ('DBW', cbw), ('PRIMARY_CH', 0), ('BAND', band)):
        m.send(S.tm_set, n, v, quiet=not __import__('os').environ.get('V'))
    m.send(S.tm_set, 'CHAN_FREQ', freq, timeout_ms=20000, quiet=not __import__('os').environ.get('V'))
    for n, v in frame:
        m.send(S.tm_set, n, v, quiet=not __import__('os').environ.get('V'))
