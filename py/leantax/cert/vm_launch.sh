#!/usr/bin/env bash
# Start certificate builders on the Boat VM in the background (logs in ~/cache/<scenario>.log).
#   vm_launch.sh <scenario> [extra multicert args...]
set -euo pipefail
sc=$1; shift
cd ~/lean-tax
mkdir -p ~/cache .work/certs
CUT_WORKERS=${CUT_WORKERS:-5} PYTHONHASHSEED=0 nohup ~/venvs/search/bin/python py/leantax/cert/multicert.py \
  .work/search/$sc/case.export.json .work/search/$sc/best_plan.json -o .work/certs/$sc.cut.json "$@" \
  > ~/cache/$sc.log 2>&1 < /dev/null &
echo "$sc started pid $!"
