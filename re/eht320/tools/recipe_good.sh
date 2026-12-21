#!/bin/sh
# recipe_good.sh: repeat fresh load + recipe (mac,tpc + EHT-320 + seed, band-1 RX stream) until a 0.3 s
# unicast burst gives >500 PPDUs with no MAC aborts; at most 8 tries
cd /tmp/claude-1000/s/893765047286/scratchpad
for t in 1 2 3 4 5 6 7 8; do
  GROUPS=mac,tpc ./recipe2.sh >/dev/null
  r=$(cd /home/dawszy/git/my/w1700k-sdr/re/eht320/tools && python3 ehttx.py --seconds 0.3 | head -1)
  n=$(echo $r | awk '{print $2}'); m=$(echo $r | awk '{print $8}')
  echo "try $t: $r"
  if [ "$n" -gt 500 ] && [ "$m" -eq 0 ]; then echo GOOD; exit 0; fi
done
exit 1
