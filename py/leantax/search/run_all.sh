#!/usr/bin/env bash
# The search, on this machine. Rerun it whenever inputs/ or the Lean model change.
#
#   py/leantax/search/run_all.sh                       # all four scenarios
#   py/leantax/search/run_all.sh stay_ca high_gain_shock
#   py/leantax/search/run_all.sh --report-only         # only re-evaluate with lean-tax and rewrite the report
#
# 1. compile + export each scenario    -> .work/search/<sc>/case.json, case.export.json
# 2. MILP (HiGHS, SCIP cross-check, exact SoPlex polish), the two greedy baselines and a bounds check;
#    scenarios run in parallel
# 3. lean-tax eval of best_plan.json and greedy_*.json -> eval.json, greedy_*.eval.json
# 4. report.py -> .work/search/<sc>/summary.json and .work/search/README.md
# `make solve SC=<scenario>` runs this, then the certificate builder, then publish.py.
# Env: PY (Python with highspy, pyscipopt, numpy), SOPLEX (SoPlex binary), THREADS per scenario (default 4),
#      ALLOW_MISSING=1 passes --allow-missing to the case compiler (missing state files = no-tax placeholders).
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../../.." && pwd)
cd "$ROOT"
. scripts/env.sh
REPORT_ONLY=0; SCEN=()
for a in "$@"; do
  case $a in
    --report-only) REPORT_ONLY=1 ;;
    -*) echo "unknown option $a" >&2; exit 2 ;;
    *) SCEN+=("$a") ;;
  esac
done
[ ${#SCEN[@]} -eq 0 ] && SCEN=(stay_ca free_1_move multi_move_col high_gain_shock)
OUT=.work/search
LEAN=lean/.lake/build/bin/lean-tax
THREADS=${THREADS:-4}
mkdir -p "$OUT"
STATES_SHA=$(cat inputs/law/2026/states/*.json | sha256sum | cut -d' ' -f1)

solve_one() {   # MILP, greedy baselines, bounds check for one scenario
  local d=$ROOT/$OUT/$1 plans=() p rc
  rm -rf "$d/work"
  rc=0
  ( cd py && /usr/bin/time -f "%e s wall, %M KB max RSS" -o "$d/milp.time" \
      "$PY" -u -m leantax.search.milp "$d/case.export.json" --out "$d" --soplex "$SOPLEX" --threads "$THREADS" \
      > "$d/milp.log" 2>&1 ) || rc=$?
  echo "milp exit $rc" >> "$d/milp.log"
  rc=0
  ( cd py && "$PY" -u -m leantax.search.greedy "$d/case.export.json" --out "$d" --soplex "$SOPLEX" --threads "$THREADS" \
      > "$d/greedy.log" 2>&1 ) || rc=$?
  echo "greedy exit $rc" >> "$d/greedy.log"
  for p in best_plan greedy_rule greedy_myopic; do [ -f "$d/$p.json" ] && plans+=("$d/$p.json"); done
  ( cd py && "$PY" -u -m leantax.search.validate "$d/case.export.json" "${plans[@]}" --out "$d/bounds_check.json" \
      > "$d/validate.log" 2>&1 ) || true
}

if [ $REPORT_ONLY = 0 ]; then
  for sc in "${SCEN[@]}"; do
    d=$OUT/$sc
    mkdir -p "$d"
    rm -f "$d"/{best_plan,eval,summary,milp}.json "$d"/greedy_*.json
    flags=(); [ "${ALLOW_MISSING:-0}" = 1 ] && flags=(--allow-missing)
    python3 -I py/leantax/compile_case.py "scenarios/$sc/scenario.json" -o "$d/case.json" "${flags[@]}" > "$d/compile.log" 2>&1 || { cat "$d/compile.log" >&2; exit 1; }
    "$LEAN" export "$d/case.json" > "$d/case.export.json"
    echo "$STATES_SHA" > "$d/states.sha256"
    sha256sum "$LEAN" | cut -d' ' -f1 > "$d/lean-tax.sha256"
    echo "[$sc] exported ($(wc -c < "$d/case.export.json") bytes)"
  done
  for sc in "${SCEN[@]}"; do solve_one "$sc" & done
  wait
fi

for sc in "${SCEN[@]}"; do
  d=$OUT/$sc
  for p in best_plan greedy_rule greedy_myopic; do
    [ -f "$d/$p.json" ] || { echo "[$sc] missing $p.json" >&2; continue; }
    e=$d/$([ $p = best_plan ] && echo eval || echo $p.eval).json
    "$LEAN" eval "$d/case.json" "$d/$p.json" > "$e"
    python3 -c "import json,sys; j=json.load(open('$e')); print('[$sc] $p: legal', j['legal'], 'TW', j['terminal_wealth_usd'])"
  done
done

python3 -I py/leantax/search/report.py "$OUT" "${SCEN[@]}"
