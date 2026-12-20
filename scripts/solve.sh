#!/usr/bin/env bash
# The whole pipeline for scenarios, on this machine: compile and export, search (MILP, greedy baselines),
# certificate, then publish into scenarios/<sc>/ and lean/Proofs/<Name>/. See docs/REPRODUCING.md.
#   scripts/solve.sh stay_ca [free_1_move ...]      (or: make solve SC="stay_ca free_1_move")
# Then check the proof: scripts/prove_one.sh StayCa
# Env: PY, SOPLEX, THREADS (search), and the certificate builder's CUT_WORKERS, BC_PROCS, CUT_DEADLINE,
#      CUT_LP_TIME_LIMIT (py/leantax/cert/build.py).
set -euo pipefail
cd "$(dirname "$0")/.."
. scripts/env.sh
[ $# -gt 0 ] || { echo "usage: scripts/solve.sh <scenario>...   (a folder name in scenarios/)" >&2; exit 2; }
for sc in "$@"; do [ -f "scenarios/$sc/scenario.json" ] || { echo "no scenarios/$sc/scenario.json" >&2; exit 2; }; done
[ -x lean/.lake/build/bin/lean-tax ] || { echo "build the model first: make model" >&2; exit 2; }
bash py/leantax/search/run_all.sh "$@"
mkdir -p .work/certs
for sc in "$@"; do
  s=.work/search/$sc
  "$PY" -u py/leantax/cert/build.py "$s/case.export.json" "$s/best_plan.json" \
    -o ".work/certs/$sc.cut.json" --plan-out ".work/certs/$sc.plan.json"
done
bash py/leantax/search/run_all.sh --report-only "$@"    # the builder may have improved a plan
python3 py/leantax/publish.py "$@"
