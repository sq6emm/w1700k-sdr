#!/bin/sh
# goodsym.sh NAME MCS PSDULEN [ENV=..]: how many leading symbols of a repeated 20 x 4 KB A-MPDU carry our bytes. TRANSMITS (loads).
cd "$(dirname "$(readlink -f "$0")")"; n=$1 m=$2 l=$3; shift 3; F=/tmp/claude-1000/s/893765047286/scratchpad/load_ok
[ -f $F ] || { sh goodload.sh 25 | tail -1; touch $F; }
o=$(env HOST=1 "$@" timeout 120 python3 ampcap.py q_$n $m 3 ../dumps/rf20.npz 2>&1); echo "$n: $(echo "$o" | grep first | cut -c40-150) | $(echo "$o" | grep -o 'spacing.*')"
rsync -a ../dumps/amp_q_$n.npz claude@192.168.12.12:~/work/w1700k-re/ehtrx/vec/ 2>/dev/null
../rx/remote.sh ampchk.py q_$n $l 1 | grep "retry" | python3 -c "
import sys,re
for l in list(sys.stdin)[:4]:
    v=[float(x) for x in re.search(r'\[(.*)\]',l).group(1).split(',')]; g=next((i for i,x in enumerate(v) if x>-12),len(v)); print('    good from the start:',g,'of',len(v),' good anywhere:',sum(x<-12 for x in v))"
