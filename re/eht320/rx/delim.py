"""A-MPDU delimiter CRC-8 (x^8+x^2+x+1, init 0xff, complemented) variants vs decoded bytes."""
import itertools
def crc8(bits, init=0xff, final=0xff, refl_out=False):
    c = init
    for b in bits:
        fb = ((c >> 7) & 1) ^ b
        c = ((c << 1) & 0xff) ^ (0x07 if fb else 0)
    c ^= final
    return int('{:08b}'.format(c)[::-1], 2) if refl_out else c
def bits_lsb(bs):
    return [(byte >> i) & 1 for byte in bs for i in range(8)]
def bits_msb(bs):
    return [(byte >> (7 - i)) & 1 for byte in bs for i in range(8)]
for name, d in (('gi08', bytes.fromhex('6042f94e')), ('bcast', bytes.fromhex('61528 84e'.replace(' ', '')))):
    for bo, f in (('lsb', bits_lsb), ('msb', bits_msb)):
        for refl in (False, True):
            for init, fin in ((0xff, 0xff), (0, 0), (0xff, 0), (0, 0xff)):
                c = crc8(f(d[:2]), init, fin, refl)
                if c == d[2]: print(name, 'MATCH', bo, 'refl', refl, hex(init), hex(fin))
    print(name, 'decoded crc byte', hex(d[2]))
# expected for EOF=1 len=1000 (gen.py style)
v = 1 | (1000 << 2)
print('gen.py style crc for len 1000:', hex(crc8([(v >> i) & 1 for i in range(16)], 0xff, 0xff, True)))
