#!/bin/sh
# paintcap.sh TAG NSYM PATTERN [EHTParams k=v ...]: generate a painted body on the remote, send it as a
# retried unicast EHT-320 MCS13 GI 0.8 frame, capture on band 1, print per-symbol powers.
D=$(dirname "$(readlink -f "$0")"); cd $D
TAG=$1 NS=$2 PAT=$3; shift 3
ssh claude@192.168.12.12 "cd ~/work/w1700k-re/ehtmodel && docker run --rm --label owner=claude --user \$(id -u):\$(id -g) -e HOME=/tmp -v w1700k-re-pip:/pip -e PYTHONUSERBASE=/pip/u -v ~/work/w1700k-re/ehtmodel:/work -w /work python:3.12 python gen.py /work/b_$TAG.bin $NS $PAT $*" 2>&1 | grep -v sign_
scp -q claude@192.168.12.12:~/work/w1700k-re/ehtmodel/b_$TAG.bin ../dumps/ 2>&1 | grep -v sign_
python3 /tmp/claude-1000/s/893765047286/scratchpad/api.py '{"op":"configure","band":1,"sample_rate":320000000,"lo_hz":5760000000}' '{"op":"gain","agc":false,"lna":3,"lpf":5}' '{"op":"start"}' >/dev/null
PWRTAB=${PWRTAB:--22} CTTXP=1 PKTFT=0 FBUF=0xe0100000 EVICT=0x40000 LWOVR="4=78000000,5=00400d1f,10=03cd03cd,11=03cd03cd,12=03cd03cd,13=03cd03cd" BODYFILE=../dumps/b_$TAG.bin DW3=0xc000f800 NGRAB=3 \
  python3 capvec.py p_$TAG --seconds 1.5 | grep -E "^PPDUs|^TXV|P_CCA" | cut -c1-120
python3 symp.py ../dumps/vec_p_$TAG.npz | head -12
