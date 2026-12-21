#!/bin/sh
# goodload.sh [tries]: reload band 2 (320 MS/s, 5760 MHz) until five broadcast frames give
# exactly five clean EHT-320 PPDUs, twice in a row. Exit 0 when found.
D=$(dirname "$(readlink -f "$0")")
A=/tmp/claude-1000/s/893765047286/scratchpad/api.py
for t in $(seq 1 ${1:-10}); do
  python3 $A '{"op":"stop"}' '{"op":"load","band":2}' "{\"op\":\"configure\",\"band\":2,\"sample_rate\":320000000,\"lo_hz\":${LO:-5760000000}}" '{"op":"start"}' '{"op":"stop"}' '{"op":"gain","agc":false,"lna":0,"lpf":0}' >/dev/null
  ok=1
  for k in 1 2; do
    r=$(cd $D && FRAMELEN=64 PHYSUB=0-0 timeout 300 python3 ehttx.py --broadcast 5 | grep "^PPDUs")
    [ "$r" = "PPDUs 5 PHY aborts 0 MAC aborts 0" ] || { ok=0; break; }
  done
  echo "load $t: $r"
  [ $ok = 1 ] && exit 0
done
exit 1
