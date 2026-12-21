#!/bin/sh
# fresh band 2 at 5760/320, EHT-320 recipe, stream on band 1 RX
cd /tmp/claude-1000/s/893765047286/scratchpad
python3 api.py '{"op":"stop"}' '{"op":"load","band":2}' '{"op":"configure","band":2,"sample_rate":320000000,"lo_hz":5760000000}' '{"op":"start"}' >/dev/null
SRC=stock_e_c4_5760000_b1.json OURS=our_wide_320.json ONLY=830e3160-830e3164,830e4140-830e4340 python3 applystock.py mac >/dev/null
python3 w32.py 830ee008=00000090 83281000=a4000000 $(cat phy320.txt) >/dev/null
python3 w32.py 8328b010=0005d000 >/dev/null; python3 w32.py 8328b010=0015d000 >/dev/null
python3 api.py '{"op":"stop"}' '{"op":"configure","band":1,"sample_rate":320000000,"lo_hz":5760000000}' '{"op":"gain","lna":0,"lpf":5}' '{"op":"start"}' >/dev/null
echo recipe done
