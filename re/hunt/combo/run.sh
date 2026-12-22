#!/bin/sh
# run.sh SCRIPT ARGS: run a script of this directory; numpy and scipy needed. The frame model is in re/eht320/rx/model.
H=$(dirname "$(readlink -f "$0")"); cd "$H"; export PYTHONPATH=$H:$H/../../eht320/rx/model OPENBLAS_NUM_THREADS=${T:-4}; exec python3 -u "$@"
