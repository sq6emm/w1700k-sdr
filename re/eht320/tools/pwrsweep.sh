#!/bin/sh
# pwrsweep.sh VAR V1 V2 ...: TRANSMITS (band 2, dummy loads). The known 996 B MCS0 GI 0.8 frame at each value of
# VAR (PWRTAB or GAINMAN), captured on band 1 -> ../dumps/vec_VAR_V.npz. Needs a good load (goodload.sh).
D=$(dirname "$(readlink -f "$0")"); cd $D; VAR=$1; shift
python3 api.py '{"op":"configure","band":1,"sample_rate":320000000,"lo_hz":5760000000}' "{\"op\":\"gain\",\"agc\":false,\"lna\":${LNA:-0},\"lpf\":${LPF:-5}}" '{"op":"start"}' >/dev/null
for v in "$@"; do
  echo "== $VAR=$v"
  env $VAR=$v FRAMELEN=996 CTTXP=1 PKTFT=0 FBUF=0xe0100000 EVICT=0x40000 DW3=0xc000f800 NGRAB=2 \
    LWOVR="4=78000000,5=00400d1f" timeout 100 python3 capvec.py ${VAR}_$v --seconds 1.5 | grep -E "^PPDUs|^TXV|rms|err" | cut -c1-130
done
