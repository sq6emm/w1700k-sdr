#!/bin/bash
# W1700K_HOST: the unit; W: directory with dsp_wide.bin, the DSP image built with ../dataroute/wide_store.patch. Nothing is transmitted.
set -o pipefail; : "${W1700K_HOST:?}" "${W:?}"; R=$(readlink -f "$(dirname "$0")/../../.."); S=$R/re/eht320/tools; D=$R/re/hunt/dataroute; export PYTHONPATH=$R/host
put(){ scp -q $1 root@$W1700K_HOST:/usr/share/w1700k/firmware/w1700k_dsp.bin; ssh root@$W1700K_HOST 'cd /usr/share/w1700k/firmware && awk '"'"'$1=="image"{ cmd="sha256sum " $3; cmd | getline l; close(cmd); split(l,a," "); $4=a[1] } {print}'"'"' manifest > /tmp/m && mv /tmp/m manifest'; }
load(){ python3 $S/api.py '{"op":"stop"}' "{\"op\":\"load\",\"band\":$1}" | tail -c 300; }
fin(){ put $R/firmware/build/w1700k_dsp.bin; load 2; ssh root@$W1700K_HOST 'sha256sum /usr/share/w1700k/firmware/w1700k_dsp.bin'; }
trap fin EXIT
put $W/dsp_wide.bin; ssh root@$W1700K_HOST 'sha256sum /usr/share/w1700k/firmware/w1700k_dsp.bin' | grep -q "^$(sha256sum < $W/dsp_wide.bin | cut -c1-64)" || { echo WRONG IMAGE; exit 1; }; load 0; echo
echo "== wide"; timeout 90 python3 $D/wide_run.py || exit 1
for s in dtcm one rate; do echo "== dma $s"; timeout 60 python3 $D/dma_phy.py $s || exit 1; done
