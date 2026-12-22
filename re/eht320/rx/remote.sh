#!/bin/sh
# remote.sh SCRIPT ARGS...: copy the script to the compute host and run it there in the container
cd "$(dirname "$(readlink -f "$0")")"; rsync -a "$1" claude@192.168.12.12:~/work/w1700k-re/ehtrx/ 2>/dev/null
ssh claude@192.168.12.12 "cd ~/work/w1700k-re/ehtrx && timeout 580 sh run.sh $* 2>&1" 2>/dev/null
