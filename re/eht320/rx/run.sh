#!/bin/sh
# run.sh SCRIPT ARGS...: run python in the project container
docker run --rm --label owner=claude --user $(id -u):$(id -g) -e HOME=/tmp -v w1700k-re-pip:/pip -e PYTHONUSERBASE=/pip/u -v ~/work/w1700k-re:/work -w /work/ehtrx python:3.12 python "$@"
