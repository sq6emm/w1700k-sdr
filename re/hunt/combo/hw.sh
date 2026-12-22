#!/bin/sh
# hw.sh OUTDIR FILES (absolute paths): reload to a good state, then hw.py
H=$(dirname "$(readlink -f "$0")"); R=$H/../../..; export PYTHONPATH=$R/host
[ -n "$NOLOAD" ] || sh $R/re/eht320/tools/acload.sh; exec timeout 420 python3 $H/hw.py "$@"
