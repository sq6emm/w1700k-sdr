#!/bin/bash
# colrun.sh: capture all columns of ../dumps/col/col_seq.txt, reloading and resuming when the load dies
cd "$(dirname "$(readlink -f "$0")")"
mapfile -t B < <(grep -o "col_[0-9]*\.bin" ../dumps/col/col_seq.txt | sed 's#^#../dumps/col/#')
R=03ca
start=${START:-0}
for attempt in 1 2 3 4 5 6; do
  [ $start -ge ${#B[@]} ] && break
  ./goodload.sh 20 >/dev/null || continue
  python3 /tmp/claude-1000/s/893765047286/scratchpad/api.py '{"op":"configure","band":1,"sample_rate":320000000,"lo_hz":5760000000,"lna":0}' '{"op":"start"}' >/dev/null
  L=$(IFS=,; echo "${B[*]:$start}")
  OFFSET=$start CTTXP=1 PKTFT=0 FBUF=0xe0100000 EVICT=0x40000 LWOVR="4=78000000,5=00400d1f,10=${R}${R},11=${R}${R},12=${R}${R},13=${R}${R}" DW3=0xc000f800 NGRAB=2 \
    timeout 1200 python3 capseq.py col "$L" --seed 0x5d >/dev/null 2>&1
  python3 /tmp/claude-1000/s/893765047286/scratchpad/api.py '{"op":"stop"}' >/dev/null
  start=$(python3 -c "
import numpy as np
for k in range($start, ${#B[@]}):
    x = np.abs(np.load(f'../dumps/vec_col_{k:02d}.npz')['iq'][:1048320])**2
    e = x.reshape(-1, 320).mean(1)
    if e.max() / np.median(e) < 40: print(k); break
else: print(${#B[@]})")
  echo "attempt $attempt: good up to column $start"
done
