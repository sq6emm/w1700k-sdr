#!/bin/sh
# trial.sh NAME RATEHEX BODY [ENV=..]: long-frame trial without a capture; reloads first when the previous trial killed the load
D=$(dirname "$(readlink -f "$0")"); cd $D; N=$1 r=$2 B=$3; shift 3; F=/tmp/claude-1000/s/893765047286/scratchpad/load_ok
[ -f $F ] || { sh goodload.sh 20 | tail -1; }
o=$(env PHYSUB=0-0 PWRTAB=-22 CTTXP=1 PKTFT=0 FBUF=0xe0100000 EVICT=0x40000 DW3=${XDW3:-0xc000f800} LWOVR="4=${LW4:-78000000},5=${LW5:-00400d1f},10=03${r}03${r},11=03${r}03${r},12=03${r}03${r},13=03${r}03${r}${LWX}" BODYFILE=${B#none} POSTRD=820c8034,820c8038,820c00b0,820c8100,820c8150,820c8154,820c8158,820c815c,820c8160,820c816c,820c8180 "$@" timeout 100 python3 ehttx.py ${ARGS:---seconds 0.7} 2>&1)
echo "$N: $(echo "$o" | grep -E '^PPDUs|^TXV|^POST|^AC0|^SNAP|^flushed|Error' | tr '\n' ' ') $(echo "$o" | grep -o 'err .*')"
n=$(echo "$o" | sed -n 's/^PPDUs \([0-9]*\).*/\1/p'); [ "${n:-0}" -ge ${MINOK:-100} ] && touch $F || rm -f $F
