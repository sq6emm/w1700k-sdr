#!/bin/sh
# longtry.sh TAG BODY RATEHEX [ENV=...]: one try of a long frame in a fresh good load (TRANSMITS, dummy loads)
D=$(dirname "$(readlink -f "$0")"); cd $D; T=$1 B=$2 r=$3; shift 3
[ -n "$NOLOAD" ] || sh goodload.sh 16 | tail -1
python3 api.py '{"op":"configure","band":1,"sample_rate":320000000,"lo_hz":5760000000}' '{"op":"gain","agc":false,"lna":3,"lpf":5}' '{"op":"start"}' >/dev/null
env PWRTAB=-22 CTTXP=1 PKTFT=0 FBUF=0xe0100000 EVICT=0x40000 DW3=0xc000f800 NGRAB=${NGRAB:-2} LWOVR="4=78000000,5=00400d1f,10=03${r}03${r},11=03${r}03${r},12=03${r}03${r},13=03${r}03${r}" BODYFILE=$B "$@" timeout 120 python3 capvec.py $T --seconds 1.5 | grep -E "^PPDUs|err|rms|LIMIT|Trace|Error" | cut -c1-140
