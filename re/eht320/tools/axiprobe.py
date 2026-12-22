from ampdu import *
with Tx() as t:
    for a in (0x7c027500, 0x7c027508, 0x7c0242b0, 0x7c0242b4, 0x7c024208):
        try: print(hex(a), hex(t.rd(a)), flush=True)
        except Exception as e: print(hex(a), repr(e)[:150], flush=True)
