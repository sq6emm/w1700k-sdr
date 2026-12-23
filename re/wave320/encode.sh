#!/bin/sh
# encode.sh IN.cs16 OUTDIR [encode.py's options]: encode on the host W1700K_COMPUTE (user@host, in a container of its Docker), or here without it.
# CPUs: W1700K_PROCS (8). A transmission of 334 symbols takes about 45 s of one CPU.
set -eu
H=$(dirname "$(readlink -f "$0")"); IN=$(readlink -f "$1"); mkdir -p "$2"; OUT=$(readlink -f "$2"); shift 2; J=${W1700K_PROCS:-8}
SRC="$H/gf2.c $H/frame2.py $H/encode.py $H/Dockerfile $H/../eht320/rx/model/eht_tx_fixed.py $H/../eht320/rx/model/ldpc_matrices.py"
if [ -z "${W1700K_COMPUTE:-}" ]; then
	T=$(mktemp -d); trap 'rm -rf "$T"' EXIT; cp $SRC "$T"; cc -O3 -shared -fPIC -o "$T/gf2.so" "$T/gf2.c"
	OPENBLAS_NUM_THREADS=1 python3 -u "$T/encode.py" "$IN" "$OUT" --procs "$J" "$@"; exit
fi
W=work/w1700k-wave320/job$$; C=$W1700K_COMPUTE
ssh "$C" "mkdir -p $W/out"; trap 'ssh "$C" "rm -rf $W"' EXIT
scp -q $SRC "$C:$W/"; scp -q "$IN" "$C:$W/in.cs16"
ssh "$C" "cd $W && docker build -q -t w1700k-wave320 - < Dockerfile >/dev/null && docker run --rm --memory ${W1700K_MEMORY:-32g} --memory-swap ${W1700K_MEMORY:-32g} --name w1700k-wave320-$$ --user \$(id -u):\$(id -g) -e OPENBLAS_NUM_THREADS=1 -v \$PWD:/work -w /work w1700k-wave320 sh -c 'cc -O3 -shared -fPIC -o gf2.so gf2.c && exec python3 -u encode.py in.cs16 out --procs $J $*'"
scp -q "$C:$W/out/*" "$OUT/"
