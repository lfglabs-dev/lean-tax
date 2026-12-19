#!/usr/bin/env bash
# Solve step of run_all.sh, run on the solver machine (a Boat VM, or locally with --local).
#   remote_solve.sh <.work/search dir> <scenario>...      env: PY (python with highspy+pyscipopt), SOPLEX, THREADS
# Scenarios run in parallel; per scenario: MILP (HiGHS + SCIP + exact SoPlex polish), then the two greedy baselines.
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
PYROOT=$(cd "$HERE/../.." && pwd)
RUNS=$(cd "$1" && pwd); shift
PY=${PY:-python3}
SOPLEX=${SOPLEX:-$HOME/opt/soplex/bin/soplex}
THREADS=${THREADS:-2}
cd "$PYROOT"
for sc in "$@"; do
  (
    d=$RUNS/$sc
    rm -rf "$d/work"
    /usr/bin/time -f "%e s wall, %M KB max RSS" -o "$d/milp.time" \
      "$PY" -u -m leantax.search.milp "$d/case.export.json" --out "$d" --soplex "$SOPLEX" --threads "$THREADS" \
      > "$d/milp.log" 2>&1
    echo "milp exit $?" >> "$d/milp.log"
    "$PY" -u -m leantax.search.greedy "$d/case.export.json" --out "$d" --soplex "$SOPLEX" --threads "$THREADS" \
      > "$d/greedy.log" 2>&1
    echo "greedy exit $?" >> "$d/greedy.log"
    plans=(); for p in best_plan greedy_rule greedy_myopic; do [ -f "$d/$p.json" ] && plans+=("$d/$p.json"); done
    "$PY" -u -m leantax.search.validate "$d/case.export.json" "${plans[@]}" --out "$d/bounds_check.json" \
      > "$d/validate.log" 2>&1
  ) &
done
wait
echo REMOTE_SOLVE_DONE
