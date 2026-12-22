#!/bin/sh
# acload.sh: reload band 2 until single frames AND an A-MPDU from the station's queue go out clean
cd "$(dirname "$(readlink -f "$0")")"
for i in 1 2 3 4 5 6; do
  sh goodload.sh 25 >/dev/null || continue
  r=$(HOST=1 timeout 60 python3 agg2.py 13,4,300 13,8,4060 2>&1 | grep MCS13 | tail -1)
  echo "$r" | grep -q "(1, 32[0-9]*)" && { echo "ready ($i): $r" | cut -c1-150; exit 0; }
done
echo "no usable load"; exit 1
