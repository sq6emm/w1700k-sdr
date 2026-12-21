import numpy as np, sys, zlib
import eht_sel as E
from delim import crc8, bits_lsb
stale = open('out/onair_session2.bin', 'rb').read()
for t, L in [(a.split(':')[0], int(a.split(':')[1], 0)) for a in sys.argv[1:]] or [('len64', 0x79), ('len120', 0xb6), ('len300', 0x16e)]:
    scr = np.load(f'out/eq_{t}_scr.npy')
    st = E.state_from_keystream(scr[:11], 'eht11')
    raw = scr ^ E.lfsr(st, 'eht11', len(scr))
    by = E.bits_to_bytes(raw[16:16 + 8 * L])
    host = bytes(np.load(f'vec/vec_mcs0gi08_{t}.npz' if t.startswith('len') else f'vec/vec_{t}.npz')['psdu_wo_fcs'])
    want = host + zlib.crc32(host).to_bytes(4, 'little')
    v = int.from_bytes(by[:2], 'little')
    ok = crc8(bits_lsb(by[:2]), 0xff, 0xff, True) == by[2] and by[3] == 0x4e
    m = by[4:4 + len(want)]
    neq = [i for i in range(len(want)) if m[i] != want[i]]
    print(f'== {t}: state 0x{st:03x} PSDU {L} host MPDU {len(host)}+4  delim {by[:4].hex()} crc_ok {ok} EOF {v&1} len14 {v>>2} lenHT {v>>4}')
    print('   on air :', by[4:40].hex(' '))
    print('   host   :', want[:36].hex(' '))
    print(f'   mismatching bytes {len(neq)}/{len(want)}; first {neq[:8]}; FCS on air {m[-4:].hex()} want {want[-4:].hex()}')
    rest = by[4 + len(want):]
    print('   after MPDU:', rest[:24].hex(' '), '... len', len(rest))
    sb = sum(a == b for a, b in zip(by, stale))
    print(f'   bytes equal to session-2 stale buffer at same offset: {sb}/{L}')
