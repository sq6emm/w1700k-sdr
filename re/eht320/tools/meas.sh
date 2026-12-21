#!/bin/sh
# meas.sh TAG [GROUPS]
cd /tmp/claude-1000/s/893765047286/scratchpad
SRC=stock_e_c4_5760000_b1.json OURS=our_wide_320.json ONLY=830e3160-830e3164,830e4140-830e4340 python3 applystock.py mac >/dev/null
[ -n "$2" ] && SRC=stock_e_c4_5760000_b1.json OURS=our_wide_320.json python3 applystock.py $2 | head -1
python3 w32.py 830ee008=00000090 83281000=a4000000 >/dev/null
LWSRC=stock_e_c4_5760000_b1.json timeout 400 python3 txwatch2.py python3 mac15.py 2>&1 | grep -E "PHY TXV" | cut -c1-30
python3 psdmeas.py $1
