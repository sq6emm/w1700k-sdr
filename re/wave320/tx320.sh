#!/bin/sh
# tx320.sh FILE.cs16 SECONDS [encode.py's options]: encode a 320 MS/s file (once: kept in ~/.cache/w1700k-wave320) and TRANSMIT it round and round. Dummy load only,
# or as your licence allows. RELOAD=1: load the unit afresh first (needed once after the unit starts; play.py does it by itself when nothing goes out).
set -eu
H=$(dirname "$(readlink -f "$0")"); [ $# -ge 2 ] || { sed -n 2,3p "$0"; exit 2; }
F=$(readlink -f "$1"); T=$2; shift 2
K=$( (sha256sum < "$F"; cat "$H/encode.py" "$H/frame2.py"; echo "$@") | sha256sum | cut -c1-20); D=${XDG_CACHE_HOME:-$HOME/.cache}/w1700k-wave320/$K
[ -f "$D/plan.json" ] || "$H/encode.sh" "$F" "$D" "$@"
export PYTHONPATH="$H/../../host"
[ -z "${RELOAD:-}" ] || sh "$H/../eht320/tools/acload.sh"
exec python3 "$H/play.py" "$D" "$T"
