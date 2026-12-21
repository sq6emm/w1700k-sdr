#!/bin/sh
# loadstat.sh N LO_HZ: N fresh loads at LO, one broadcast-5 test each
D=$(dirname "$(readlink -f "$0")"); A=/tmp/claude-1000/s/893765047286/scratchpad/api.py
for t in $(seq 1 $1); do
  python3 $A '{"op":"stop"}' '{"op":"load","band":2}' "{\"op\":\"configure\",\"band\":2,\"sample_rate\":320000000,\"lo_hz\":$2}" '{"op":"start"}' '{"op":"stop"}' ${GAIN:+"$GAIN"} >/dev/null
  echo "$2 load $t: $(cd $D && FRAMELEN=64 timeout 300 python3 ehttx.py --broadcast 5 | grep "^PPDUs")"
done
